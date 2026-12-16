from jobscan import dedupe
from jobscan.models import Job


def test_job_id_is_normalization_stable():
    a = dedupe.job_id("Acme Corp", "Backend Engineer", "Bengaluru, India")
    b = dedupe.job_id("acme  corp", "backend  engineer", "bengaluru, india")
    assert a == b


def test_job_id_distinguishes_different_jobs():
    a = dedupe.job_id("Acme", "Backend Engineer", "Bengaluru")
    b = dedupe.job_id("Acme", "Frontend Engineer", "Bengaluru")
    assert a != b


def _job(source, desc=""):
    j = Job(source=source, title="Backend Engineer", company="Acme", location="Bengaluru",
            description=desc)
    j.job_id = dedupe.job_id(j.company, j.title, j.location)
    return j


def test_dedupe_prefers_higher_trust_source():
    board = _job("linkedin", desc="a much longer description than the ats one")
    ats = _job("spool", desc="short")
    out = dedupe.dedupe([board, ats])
    assert len(out) == 1
    assert out[0].source == "spool"  # trust beats description length


def test_dedupe_prefers_longer_description_within_same_trust():
    short = _job("linkedin", desc="short")
    long = _job("naukri", desc="a considerably longer job description")
    out = dedupe.dedupe([short, long])
    assert len(out) == 1
    assert out[0].description == "a considerably longer job description"
