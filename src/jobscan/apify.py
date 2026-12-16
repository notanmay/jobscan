"""Minimal Apify REST client: start an actor run, poll it, return dataset items.

Uses the stdlib only (urllib) so the package has no HTTP dependency. The token
is sent as a Bearer header rather than a query param so it stays out of any URL
that might be logged.
"""

from __future__ import annotations

import http.client
import json
import socket
import time
import urllib.error
import urllib.request

API = "https://api.apify.com/v2"

_TERMINAL_OK = {"SUCCEEDED"}
_TERMINAL_BAD = {"FAILED", "ABORTED", "TIMED-OUT", "TIMING-OUT"}


class ApifyError(Exception):
    pass


class _TransientError(ApifyError):
    """Worth retrying: rate limit, 5xx, or a dropped connection."""


class _NotSentError(_TransientError):
    """The request never reached Apify, so even a POST is safe to repeat."""


def _request(method: str, url: str, token: str, body: dict | None = None):
    data = None
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            payload = resp.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        if e.code == 429:  # refused outright, nothing was started
            kind = _NotSentError
        else:
            kind = _TransientError if e.code >= 500 else ApifyError
        raise kind(f"Apify {method} {url} -> HTTP {e.code}: {detail}") from e
    except (OSError, http.client.HTTPException) as e:  # URLError, timeouts, resets
        cause = getattr(e, "reason", e)
        never_sent = isinstance(cause, (socket.gaierror, ConnectionRefusedError))
        kind = _NotSentError if never_sent else _TransientError
        raise kind(f"Apify {method} {url} failed: {e}") from e
    if not payload:
        return {}
    return json.loads(payload)


def _retry(method: str, url: str, token: str, body: dict | None = None, attempts: int = 4):
    """Send a request, riding out network blips.

    A GET is retried after any transient error, so one blip doesn't throw away a run
    already paid for. A POST starts a run, so it is only retried when the first try
    certainly never arrived; otherwise we could start (and bill) two.
    """
    retryable = _TransientError if method == "GET" else _NotSentError
    for attempt in range(1, attempts + 1):
        try:
            return _request(method, url, token, body)
        except retryable:
            if attempt == attempts:
                raise
            time.sleep(2 ** attempt)


def _abort(run_id: str, token: str) -> None:
    """Best effort: stop a run we gave up on so it doesn't keep billing."""
    try:
        _request("POST", f"{API}/actor-runs/{run_id}/abort", token)
    except ApifyError:
        pass


def run_actor(
    actor: str,
    run_input: dict,
    token: str,
    *,
    timeout: int = 300,
    poll: float = 5.0,
) -> list[dict]:
    """Run an actor to completion and return its default dataset items.

    `actor` is the "user/name" slug; it is converted to the "user~name" form the
    REST API expects.
    """
    actor_path = actor.replace("/", "~")
    started = _retry("POST", f"{API}/acts/{actor_path}/runs", token, run_input)
    run = started.get("data", {})
    run_id = run.get("id")
    dataset_id = run.get("defaultDatasetId")
    if not run_id or not dataset_id:
        raise ApifyError(f"Apify did not return a run id for {actor}: {started}")

    deadline = time.time() + timeout
    status = run.get("status", "")
    while status not in _TERMINAL_OK:
        if status in _TERMINAL_BAD:
            raise ApifyError(f"Actor {actor} run {run_id} ended as {status}")
        if time.time() > deadline:
            _abort(run_id, token)
            raise ApifyError(f"Actor {actor} run {run_id} did not finish in {timeout}s")
        time.sleep(poll)
        status = _retry("GET", f"{API}/actor-runs/{run_id}", token).get("data", {}).get("status", "")

    items = _retry("GET", f"{API}/datasets/{dataset_id}/items?clean=true&format=json", token)
    if isinstance(items, dict):  # error-shaped or empty
        return []
    return items
