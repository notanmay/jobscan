"""Claude Code rewrites parts of SKILL.md before Claude reads it."""

import re
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "jobscan" / "SKILL.md"


def test_no_accidental_argument_placeholders():
    # "$1.40" would become "<the user's second word>.40"
    assert not re.search(r"\$\d", SKILL.read_text(encoding="utf-8"))
