"""The Apify client against a fake transport: retries, aborts, and no double starts."""

import socket
import urllib.error

import pytest

from jobscan import apify

RUN = {"data": {"id": "r1", "defaultDatasetId": "d1", "status": "RUNNING"}}


@pytest.fixture
def transport(monkeypatch):
    """Replays scripted responses and records each (method, path)."""
    calls, script = [], []

    def fake(method, url, token, body=None):
        calls.append((method, url.replace(apify.API, "").split("?")[0]))
        if url.endswith("/abort"):
            return {}
        step = script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    monkeypatch.setattr(apify, "_request", fake)
    monkeypatch.setattr(apify.time, "sleep", lambda s: None)
    return calls, script


def test_transient_poll_error_does_not_lose_the_run(transport):
    calls, script = transport
    script += [RUN, apify._TransientError("502"), {"data": {"status": "SUCCEEDED"}},
               apify._TransientError("reset"), [{"title": "x"}]]
    assert apify.run_actor("a/b", {}, "t") == [{"title": "x"}]
    assert [c for c in calls if c[0] == "POST"] == [("POST", "/acts/a~b/runs")]


def test_start_is_retried_when_it_never_reached_apify(transport):
    calls, script = transport
    script += [apify._NotSentError("DNS"), RUN, {"data": {"status": "SUCCEEDED"}}, [{"a": 1}]]
    assert apify.run_actor("a/b", {}, "t") == [{"a": 1}]


def test_start_is_not_retried_when_it_may_have_arrived(transport):
    calls, script = transport
    script += [apify._TransientError("502")]
    with pytest.raises(apify.ApifyError):
        apify.run_actor("a/b", {}, "t")
    assert len(calls) == 1


def test_permanent_error_is_not_retried(transport):
    calls, script = transport
    script += [RUN, apify.ApifyError("401")]
    with pytest.raises(apify.ApifyError, match="401"):
        apify.run_actor("a/b", {}, "t")
    assert len(calls) == 2


def test_timed_out_run_is_aborted(transport):
    calls, script = transport
    script += [RUN]
    with pytest.raises(apify.ApifyError, match="did not finish"):
        apify.run_actor("a/b", {}, "t", timeout=-1)
    assert calls[-1] == ("POST", "/actor-runs/r1/abort")


@pytest.mark.parametrize("reason,safe", [
    (socket.gaierror(8, "name not known"), True),
    (ConnectionRefusedError(), True),
    (ConnectionResetError(), False),  # the server may have acted on it already
])
def test_only_undelivered_requests_count_as_not_sent(monkeypatch, reason, safe):
    def fail(*a, **k):
        raise urllib.error.URLError(reason)

    monkeypatch.setattr(apify.urllib.request, "urlopen", fail)
    with pytest.raises(apify._TransientError) as e:
        apify._request("POST", apify.API, "t", {})
    assert isinstance(e.value, apify._NotSentError) is safe
