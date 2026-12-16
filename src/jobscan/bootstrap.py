"""Provision JobSpy (the Indeed backend) into a private venv on first use.

Indeed is a required source, but JobSpy is too heavy to force on the plugin's
runtime or the user's global Python. The first Indeed scan builds a venv and
installs JobSpy there; the scrape then runs in it as a subprocess (see
sources/_jobspy_worker.py). Later scans reuse it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

JOBSPY_SPEC = "python-jobspy>=1.5.0"
MIN_PYTHON = (3, 10)  # JobSpy's floor; jobscan itself runs on 3.9 (stock macOS)


class BootstrapError(RuntimeError):
    pass


def _data_dir() -> Path:
    """A durable dir for the venv.

    Claude Code doesn't export CLAUDE_PLUGIN_DATA to shell commands; SKILL.md passes
    it explicitly. Standalone installs use the XDG data dir.
    """
    env = os.environ.get("CLAUDE_PLUGIN_DATA")
    if env:
        return Path(env).expanduser()
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
    return base / "jobscan"


def _venv_python(venv: Path) -> Path:
    if os.name == "nt":
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def _probe(py: str, code: str) -> bool:
    """True if `py` runs `code` cleanly. -I keeps cwd and PYTHONPATH out of it."""
    try:
        return subprocess.run(
            [py, "-I", "-c", code], capture_output=True, timeout=120
        ).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _base_python() -> str:
    """An interpreter new enough for JobSpy: the running one, else one we can find."""
    if sys.version_info >= MIN_PYTHON:
        return sys.executable
    names = ["python3"] + [f"python3.{minor}" for minor in range(20, MIN_PYTHON[1] - 1, -1)]
    search = os.pathsep.join([os.environ.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin"])
    for name in names:
        found = shutil.which(name, path=search)
        if found and _probe(found, f"import sys; sys.exit(sys.version_info < {MIN_PYTHON})"):
            return found
    raise BootstrapError(
        "Indeed needs Python 3.10+ and only "
        f"{sys.version_info[0]}.{sys.version_info[1]} was found. Install a newer Python "
        "(e.g. `brew install python`) and scan again."
    )


def ensure_jobspy_python() -> str:
    """Return the path to a Python that can `import jobspy`, installing it if needed.

    Raises BootstrapError with an actionable message if provisioning fails.
    """
    venv = _data_dir() / "jobspy-venv"
    py = str(_venv_python(venv))
    if _probe(py, "import jobspy"):
        return py

    base = _base_python()
    print("  setting up Indeed (one-time JobSpy install) ...", file=sys.stderr)
    try:
        venv.parent.mkdir(parents=True, exist_ok=True)
        # --clear: an interrupted earlier attempt must not poison this one.
        subprocess.run([base, "-m", "venv", "--clear", str(venv)],
                       check=True, capture_output=True, timeout=300)
        subprocess.run([py, "-I", "-m", "pip", "install", "--quiet",
                        "--disable-pip-version-check", JOBSPY_SPEC],
                       check=True, capture_output=True, timeout=900)
    except subprocess.CalledProcessError as e:
        detail = (e.stderr or b"").decode("utf-8", "replace").strip()[-800:]
        raise BootstrapError(
            "Failed to set up the Indeed backend (JobSpy). First-run setup needs "
            f"network access and pip. Underlying error:\n{detail}"
        ) from e
    except (OSError, subprocess.SubprocessError) as e:
        raise BootstrapError(f"Could not provision the Indeed backend (JobSpy): {e}") from e

    if not _probe(py, "import jobspy"):
        raise BootstrapError(
            "Installed JobSpy but still cannot import it; the Indeed backend is unavailable."
        )
    return py
