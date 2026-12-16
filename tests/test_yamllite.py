"""The stdlib config reader must agree with PyYAML, or refuse. Never misread."""

from pathlib import Path

import pytest

from jobscan import _yamllite

EXAMPLE = Path(__file__).resolve().parents[1] / "config.example.yaml"

SUPPORTED = [
    EXAMPLE.read_text(encoding="utf-8"),
    "# header\n\nkey: value   # trailing\n\nn: 3\nf: 0.5\nb: true\nempty:\nlast: x\n",
    "homepage: https://example.com/x\n",
    "roles:\n- unindented\n- list\nnext: 1\n",
    'roles: ["backend engineer", SDE, \'a, b\']\n',
    "roles: []\n",
    'k: "x # not a comment"\nc: C# developer\n',
    'items:\n  - "quoted: colon"\n  - node.js\n',
    "a:\n  b:\n    c: 1\n  d: 2\ne: 3\n",
    "---\nk: it's fine\n",
]

UNSUPPORTED = [
    "experience: { min: 3, max: 6 }\n",
    "k: |\n  block\n",
    "items:\n  - name: x\n",
    "k: [a,\n  b]\n",
    "k: 1\n   stray: 2\n",
    "a:\n\t- x\n",
    "just text\n",
    'k: "unterminated\n',
]


@pytest.mark.parametrize("text", SUPPORTED)
def test_matches_pyyaml(text):
    yaml = pytest.importorskip("yaml")
    assert _yamllite.load(text) == yaml.safe_load(text)


@pytest.mark.parametrize("text", UNSUPPORTED)
def test_unsupported_syntax_raises_instead_of_misreading(text):
    with pytest.raises(_yamllite.YamlLiteError):
        _yamllite.load(text)


def test_example_config_types():  # runs even where PyYAML isn't installed
    data = _yamllite.load(EXAMPLE.read_text(encoding="utf-8"))
    assert data["keywords"][0] == "backend engineer nodejs typescript"
    assert data["experience"] == {"min": 3, "max": 6}
    assert data["sources"]["linkedin"] is True
    assert data["prescore"]["min_keep"] == 0.2
