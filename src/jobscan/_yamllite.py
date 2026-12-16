"""A tiny, dependency-free reader for jobscan's own config.yaml.

This is NOT a general YAML parser. It covers the shapes the config uses (scalars,
nested mappings, lists of scalars, `[a, b]` lists, `#` comments) and raises
YamlLiteError on anything else. Failing loudly matters here: a list misread as a
string would become one paid search per character.
"""

from __future__ import annotations

import re

_INT = re.compile(r"[-+]?\d+")
_FLOAT = re.compile(r"[-+]?(\d+\.\d*|\.\d+)")


class YamlLiteError(ValueError):
    pass


def _strip_comment(line: str) -> str:
    """Drop a trailing `# comment`, ignoring `#` inside quotes or inside a word (C#)."""
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "'\"" and (i == 0 or line[i - 1] in " [,"):
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i]
    return line


def _split_flow(body: str, n: int) -> list[str]:
    parts, buf, quote = [], "", ""
    for ch in body:
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"" and not buf.strip():
            quote = ch
        elif ch in "[]{}":
            raise YamlLiteError(f"line {n}: nested inline lists are not supported")
        elif ch == ",":
            parts.append(buf)
            buf = ""
            continue
        buf += ch
    parts.append(buf)
    return [p for p in parts if p.strip()]


def _scalar(v: str, n: int):
    v = v.strip()
    if v[:1] in ("'", '"'):
        if len(v) < 2 or v[-1] != v[0]:
            raise YamlLiteError(f"line {n}: unterminated quote")
        return v[1:-1]
    if v[:1] == "[":
        if v[-1] != "]":
            raise YamlLiteError(f"line {n}: inline list must close on the same line")
        return [_scalar(p, n) for p in _split_flow(v[1:-1], n)]
    if v[:1] in ("{", "&", "*", "|", ">", "!"):
        raise YamlLiteError(
            f"line {n}: unsupported YAML syntax {v[:1]!r}; use one indented `key: value` per line"
        )
    low = v.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if low in ("null", "~", ""):
        return None
    if _INT.fullmatch(v):
        return int(v)
    if _FLOAT.fullmatch(v):
        return float(v)
    return v


def _tokens(text: str) -> list[tuple[int, str, int]]:
    out = []
    for n, raw in enumerate(text.lstrip("﻿").splitlines(), 1):
        line = _strip_comment(raw).rstrip()
        if not line or line == "---":
            continue
        content = line.lstrip(" ")
        if content.startswith("\t"):
            raise YamlLiteError(f"line {n}: indent with spaces, not tabs")
        out.append((len(line) - len(content), content, n))
    return out


def _is_item(content: str) -> bool:
    return content == "-" or content.startswith("- ")


def _parse_list(tokens, pos: int, indent: int):
    items = []
    while pos < len(tokens) and tokens[pos][0] == indent and _is_item(tokens[pos][1]):
        _, content, n = tokens[pos]
        value = content[1:].strip()
        if value[:1] not in ("'", '"') and (": " in value or value.endswith(":")):
            raise YamlLiteError(f"line {n}: lists of mappings are not supported")
        items.append(_scalar(value, n))
        pos += 1
    return items, pos


def _parse_map(tokens, pos: int, indent: int):
    out: dict = {}
    while pos < len(tokens) and tokens[pos][0] == indent:
        _, content, n = tokens[pos]
        m = re.match(r"([^:\s][^:]*):(?:\s+(.*))?$", content)
        if _is_item(content) or not m:
            raise YamlLiteError(f"line {n}: expected `key: value`, got {content!r}")
        key, rest = m.group(1).strip(), m.group(2) or ""
        pos += 1
        if rest:
            out[key] = _scalar(rest, n)
        elif pos < len(tokens) and _is_item(tokens[pos][1]) and tokens[pos][0] >= indent:
            out[key], pos = _parse_list(tokens, pos, tokens[pos][0])
        elif pos < len(tokens) and tokens[pos][0] > indent:
            out[key], pos = _parse_map(tokens, pos, tokens[pos][0])
        else:
            out[key] = None
        if pos < len(tokens) and tokens[pos][0] > indent:
            raise YamlLiteError(f"line {tokens[pos][2]}: unexpected indentation")
    return out, pos


def load(text: str) -> dict:
    tokens = _tokens(text)
    if not tokens:
        return {}
    value, pos = _parse_map(tokens, 0, tokens[0][0])
    if pos != len(tokens):
        raise YamlLiteError(f"line {tokens[pos][2]}: unexpected indentation")
    return value
