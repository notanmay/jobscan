from pathlib import Path

from jobscan import profile

FIXTURE = Path(__file__).parent / "fixtures" / "resume_format_a.md"


def test_parses_format_a():
    prof = profile.load(FIXTURE)
    assert prof.name == "Test Candidate"
    assert "Bengaluru" in prof.location
    # HTML wrapping on the location must be stripped
    assert "<" not in prof.location


def test_extracts_skills():
    prof = profile.load(FIXTURE)
    lowered = {s.lower() for s in prof.skills}
    for expected in {"go", "python", "java", "kubernetes", "postgresql", "redis"}:
        assert expected in lowered
    # the category label itself must not leak in as a skill
    assert "languages" not in lowered


def test_extracts_experience_titles():
    prof = profile.load(FIXTURE)
    assert "Senior Software Engineer" in prof.titles
    assert "Software Engineer" in prof.titles
    # education headings live in a different section and must not be titles
    assert not any("B.Tech" in t for t in prof.titles)


def test_estimates_yoe_from_date_ranges():
    prof = profile.load(FIXTURE)
    # 06/2020 -> 10/2024 span is ~4.3 years
    assert 4.0 <= prof.yoe <= 5.0


def test_handles_freeform_resume():
    prof = profile.parse("just some freeform notes, no structure at all")
    assert prof.raw_text  # never crashes, raw text preserved


def test_bracketed_skills_are_split():
    prof = profile.parse("## Skills\n\n**Cloud:** AWS (Lambda, ECS), Node.js\n")
    assert prof.skills == ["AWS", "Lambda", "ECS", "Node.js"]
