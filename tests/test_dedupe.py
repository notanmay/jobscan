import pytest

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


def _id(location):
    return dedupe.job_id("Acme", "Backend Engineer", location)


@pytest.mark.parametrize("spellings", [
    ["Bengaluru", "Bangalore", "bangalore", "Bengaluru, Karnataka, India", "Bangalore, IND",
     "Bengaluru, Karn\u0101taka, India", "Bangalore,Karnataka,India", "Bengaluru, KA",
     "India, Bengaluru", "Bangalore Urban", "Bengaluru East, Karnataka, India"],
    ["Gurugram", "Gurgaon", "Gurgaon, Haryana, India"],
    ["Hyderabad", "Hyderabad, Telangana, India", "Hyderabad, TG, India"],
    ["Trivandrum, Kerala, India", "Thiruvananthapuram"],
    ["Delhi", "New Delhi", "New Delhi, Delhi, India"],
    ["Pune", "Pune, IN", "Pune City, Maharashtra, India"],
    ["Mumbai, Bengaluru", "Bangalore, Karnataka, India; Mumbai, Maharashtra, India"],
    ["KA, India", "Karnataka, India"],
])
def test_same_place_written_differently_is_one_job(spellings):
    assert len({_id(s) for s in spellings}) == 1


def test_different_places_stay_different_jobs():
    places = [
        "Bengaluru", "Bangalore Rural, Karnataka, India", "Karnataka, India", "Mysuru",
        "Hyderabad", "Hyderabad, Sindh, Pakistan",
        "Mumbai", "Navi Mumbai", "Mumbai Metropolitan Region", "Thane",
        "Noida", "Greater Noida", "Delhi", "Delhi / NCR", "Gurugram",
        "Pune", "Pune, Mumbai", "India", "Remote, India", "",
        "San Jose, California", "San Jose, Costa Rica", "Salem, Oregon", "Salem, Tamil Nadu, India",
        "Gary, IN", "Gary, India",
    ]
    assert len({_id(p) for p in places}) == len(places)


def test_places_outside_the_table_keep_their_old_id():
    for place in ("San Francisco", "London (GB)", "Remote, India", "Austin, Washington, New York"):
        assert _id(place) == dedupe.legacy_job_id("Acme", "Backend Engineer", place)
