"""Parse a resume (markdown with `##` sections; oh-my-cv frontmatter is optional).

This extracts only what the deterministic pre-score needs: skills, past titles,
location and years-of-experience. The *full raw resume text* is what gets handed
to Claude for the real scoring, so this parser is allowed to be approximate and
to fail soft on the plain/unstructured resume variants.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path


@dataclass
class Profile:
    raw_text: str = ""
    name: str = ""
    location: str = ""
    skills: list[str] = field(default_factory=list)
    titles: list[str] = field(default_factory=list)
    yoe: float = 0.0


_HTML = re.compile(r"<[^>]+>")
_FRONTMATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_FM_NAME = re.compile(r"(?m)^name:\s*(.+?)\s*$")
_FM_TEXT = re.compile(r"(?m)^\s*(?:-\s*)?text:\s*(.+?)\s*$")
_DATE_RANGE = re.compile(
    r"~\s*(\d{1,2})/(\d{4})\s*-\s*(?:(\d{1,2})/(\d{4})|present|current|now)",
    re.IGNORECASE,
)
_YOE_PROSE = re.compile(r"(\d+(?:\.\d+)?)\s*\+?\s*years", re.IGNORECASE)


def load(path: str | Path) -> Profile:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    return parse(text)


def parse(text: str) -> Profile:
    prof = Profile(raw_text=text)
    body = text

    m = _FRONTMATTER.match(text)
    if m:
        block = m.group(1)
        body = text[m.end():]
        # Pull only the two fields the prescore needs, by regex. The oh-my-cv
        # frontmatter is real YAML (nested list-of-dicts, quoted HTML), but we
        # don't need to fully parse it — and this keeps the package PyYAML-free.
        name_m = _FM_NAME.search(block)
        if name_m:
            prof.name = _unquote(name_m.group(1))
        headers = [_unquote(t) for t in _FM_TEXT.findall(block)]
        prof.location = _location_from_header(headers)

    sections = _split_sections(body)
    prof.skills = _parse_skills(sections.get("skills", ""))
    prof.titles = _parse_titles(sections.get("experience", ""))
    prof.yoe = _estimate_yoe(sections.get("experience", ""), sections.get("summary", ""))
    return prof


def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] in "'\"" and v[-1] == v[0]:
        v = v[1:-1]
    return v.strip()


def _location_from_header(header) -> str:
    if not isinstance(header, list):
        return ""
    # oh-my-cv convention: the last header entry is the location.
    for item in reversed(header):
        text = ""
        if isinstance(item, dict):
            text = item.get("text", "")
        elif isinstance(item, str):
            text = item
        text = _HTML.sub("", text).strip()
        if text and "@" not in text and not text.startswith("http"):
            return text
    return ""


def _split_sections(body: str) -> dict[str, str]:
    """Map lowercased H2 heading -> that section's text."""
    sections: dict[str, str] = {}
    current = None
    buf: list[str] = []
    for line in body.splitlines():
        h2 = re.match(r"^##\s+(.*)", line)
        if h2:
            if current is not None:
                sections[current] = "\n".join(buf)
            current = h2.group(1).strip().lower()
            buf = []
        elif current is not None:
            buf.append(line)
    if current is not None:
        sections[current] = "\n".join(buf)
    return sections


def _parse_skills(section: str) -> list[str]:
    skills: list[str] = []
    for line in section.splitlines():
        # strip a leading "**Label:**" category tag if present
        line = re.sub(r"^\s*\*\*[^*]+:\*\*", "", line)
        line = _HTML.sub("", line)
        # Split on list separators, and brackets so "AWS (Lambda, ECS)" gives three
        # skills. Dotted names like Node.js stay intact.
        for token in re.split(r"[,;|()]", line):
            token = token.strip(" *-.\t()")
            if 1 < len(token) <= 40:
                skills.append(token)
    # dedupe case-insensitively, keep order
    seen, out = set(), []
    for s in skills:
        k = s.lower()
        if k not in seen:
            seen.add(k)
            out.append(s)
    return out


def _parse_titles(section: str) -> list[str]:
    titles: list[str] = []
    for line in section.splitlines():
        m = re.match(r"^\s*\*\*(.+?)\*\*\s*,", line)
        if m:
            titles.append(_HTML.sub("", m.group(1)).strip())
    return titles


def _estimate_yoe(experience: str, summary: str) -> float:
    # Prefer summing experience date ranges into a total span.
    starts, ends = [], []
    for m in _DATE_RANGE.finditer(experience):
        sm, sy = int(m.group(1)), int(m.group(2))
        starts.append(sy + (sm - 1) / 12)
        if m.group(3) and m.group(4):
            em, ey = int(m.group(3)), int(m.group(4))
            ends.append(ey + (em - 1) / 12)
        else:
            today = date.today()
            ends.append(today.year + (today.month - 1) / 12)
    if starts and ends:
        span = max(ends) - min(starts)
        if span > 0:
            return round(span, 1)
    # Fallback: "4+ years" style phrase in the summary.
    m = _YOE_PROSE.search(summary) or _YOE_PROSE.search(experience)
    if m:
        return float(m.group(1))
    return 0.0
