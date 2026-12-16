"""Mapper tests built from REAL Apify actor output captured 2026-12-09.

These pin the output-field mappings so an actor schema drift (or a careless edit)
is caught here rather than silently producing blank companies/locations.
"""

import threading
from datetime import datetime

import pytest

from jobscan.config import Config
from jobscan.sources import base, linkedin, naukri, spool, wellfound

# --- naukri (valig/naukri-jobs-scraper): nested company/experience/salary ---
NAUKRI_ITEM = {
    "title": "Backend Engineer",
    "url": "https://www.naukri.com/job-listings-backend-engineer-301126503607",
    "company": {"id": 1, "name": "Neysa Networks"},
    "locations": [{"gId": "97", "localities": [], "label": "Bengaluru"}],
    "salary": {"label": "Not Disclosed", "currency": "INR"},
    "experience": {"text": "1-3 Yrs", "minimum": "1", "maximum": "3"},
    "createdDateText": "2026-12-08 15:50:37",
    "createdDate": 1796725237000,
    "description": {"full": "We at Neysa build network management software.",
                    "short": "network software"},
    "skills": {"preferred": ["Node.js"], "other": ["TypeScript"]},
}


def test_naukri_mapping():
    j = naukri._to_job(NAUKRI_ITEM)
    assert j.title == "Backend Engineer"
    assert j.company == "Neysa Networks"        # from nested company.name
    assert j.location == "Bengaluru"            # from locations[].label
    assert j.salary == "Not Disclosed"          # from salary.label
    assert j.experience_required == "1-3 Yrs"   # from experience.text
    assert j.url.startswith("https://www.naukri.com/")
    assert j.posted_at == "2026-12-08 15:50:37"  # the readable field, not epoch millis
    assert j.description.startswith("We at Neysa")  # from description.full


def test_naukri_experience_range_fallback():
    item = dict(NAUKRI_ITEM, experience={"minimum": 2, "maximum": 5})
    assert naukri._to_job(item).experience_required == "2-5 Yrs"


def test_naukri_search_input(monkeypatch):
    calls = []

    def fake_run(actor, run_input, token, **kw):
        calls.append((actor, run_input))
        return []

    monkeypatch.setattr(naukri.apify, "run_actor", fake_run)
    cfg = Config(resume="r.md", roles=["x"], locations=["Bengaluru"],
                 keywords=["backend nodejs", "backend aws"],
                 search_location="India", exp_min=4, freshness_days=1,
                 results_wanted=100)
    naukri.search(cfg, "tok")
    assert [a for a, _ in calls] == ["valig/naukri-jobs-scraper"] * 2
    first_input = min((i for _, i in calls), key=lambda i: i["keywords"] != "backend nodejs")
    assert first_input["keywords"] == "backend nodejs"
    assert first_input["location"] == "India"
    assert first_input["jobAge"] == "1"
    assert first_input["experience"] == 4
    assert first_input["limit"] == 100


# --- spool (spool/job-search): applicationLink is the url, yearsExperienceMin/Max ---
SPOOL_ITEM = {
    "jobTitle": "Senior Software Engineer - Backend Infrastructure",
    "company": "Databricks",
    "location": "Bengaluru, India",
    "city": "Bengaluru",
    "applicationLink": "https://databricks.com/careers/job?gh_jid=7647294002",
    "boardUrl": "https://boards.greenhouse.io/databricks",
    "datePosted": "2026-12-04",
    "yearsExperienceMin": 5,
    "yearsExperienceMax": None,
    "experienceLevel": "senior",
    "isRemote": False,
    "skills": ["Python", "Java", "Scala"],
    "descriptionText": "Build backend infrastructure.",
}


def test_spool_mapping():
    j = spool._to_job(SPOOL_ITEM)
    assert j.company == "Databricks"
    assert j.location == "Bengaluru, India"
    assert j.url == SPOOL_ITEM["applicationLink"]   # not boardUrl
    assert j.experience_required == "5+ years"      # min present, max null
    assert j.remote == "False"
    assert j.description


# --- wellfound (memo23/wellfound-jobs-scraper): list-of-str locations, compensation ---
WELLFOUND_ITEM = {
    "jobTitle": "Backend Engineer (Go), Enterprise",
    "companyName": "Toggle",
    "locations": ["New York"],
    "jobApplicantLocations": None,
    "compensation": "$158k - $202k",
    "remote": False,
    "jobUrl": "https://wellfound.com/jobs/5243436-backend-engineer-go-enterprise",
    "applyUrl": None,
    "postedAt": "2026-12-07T21:17:00.000Z",
    "yearsExperienceMin": None,
    "yearsExperienceMax": None,
    "jobDescription": "Go backend role.",
}


def test_wellfound_mapping():
    j = wellfound._to_job(WELLFOUND_ITEM)
    assert j.company == "Toggle"
    assert j.location == "New York"                 # from locations[] strings
    assert j.salary == "$158k - $202k"              # from compensation
    assert j.url.startswith("https://wellfound.com/")
    assert j.description


# --- linkedin (curious_coder/linkedin-jobs-scraper): link, descriptionText ---
LINKEDIN_ITEM = {
    "title": "Backend Engineer",
    "companyName": "Acme",
    "location": "Bengaluru, Karnataka, India",
    "link": "https://in.linkedin.com/jobs/view/1",
    "applyUrl": "https://acme.com/apply",
    "postedAtRelative": "6 hours ago",
    "salary": "",
    "seniorityLevel": "Mid-Senior level",
    "employmentType": "Full-time",
    "companyEmployeesCount": 330,
    "descriptionText": "Backend role at Acme building Node.js services.",
}


def test_linkedin_mapping():
    j = linkedin._to_job(LINKEDIN_ITEM)
    assert j.title == "Backend Engineer"
    assert j.company == "Acme"
    assert j.location.startswith("Bengaluru")
    assert j.url == LINKEDIN_ITEM["link"]        # the `link` field, not applyUrl
    datetime.strptime(j.posted_at, "%Y-%m-%d %H:%M")  # relative age made absolute
    assert j.experience_required == "Mid-Senior level"
    assert "Node.js" in j.description            # from descriptionText


def test_linkedin_search_runs_one_per_keyword(monkeypatch):
    calls = []

    def fake_run(actor, run_input, token, **kw):
        calls.append(run_input)
        return []

    monkeypatch.setattr(linkedin.apify, "run_actor", fake_run)
    cfg = Config(resume="r.md", roles=["x"], locations=["Bengaluru"],
                 keywords=["a", "b", "c"], search_location="India",
                 freshness_days=1, results_wanted=100)
    linkedin.search(cfg, "tok")
    assert sorted(c["keywords"] for c in calls) == ["a", "b", "c"]  # run in parallel
    assert calls[0]["location"] == "India"
    assert calls[0]["datePosted"] == "past24Hours"
    assert calls[0]["scrapeCompany"] is False
    assert calls[0]["limitPerSource"] == 100


def test_linkedin_keywords_fall_back_to_roles(monkeypatch):
    seen = []
    monkeypatch.setattr(linkedin.apify, "run_actor",
                        lambda a, i, t, **k: seen.append(i["keywords"]) or [])
    cfg = Config(resume="r.md", roles=["backend engineer"], locations=["X"],
                 keywords=[], freshness_days=7)
    linkedin.search(cfg, "tok")
    assert seen == ["backend engineer"]
    # freshness_days 7 -> pastWeek


def test_wellfound_searches_roles_in_region_with_a_cap(monkeypatch):
    runs = []
    monkeypatch.setattr(wellfound.apify, "run_actor", lambda a, i, t, **k: runs.append(i) or [])
    cfg = Config(resume="r.md", roles=["backend engineer", "software engineer"],
                 locations=["X"], keywords=["backend nodejs typescript"],
                 search_location="New York", freshness_days=1, results_wanted=50)
    wellfound.search(cfg, "tok")
    assert len(runs) == 1  # the actor takes comma-separated roles in one run
    assert runs[0]["keyword"] == "backend engineer, software engineer"
    assert runs[0]["location"] == "new-york"
    assert runs[0]["maxAgeMinutes"] == 1440
    assert runs[0]["maxItems"] == 50
    assert runs[0]["enrichJobDetail"] is True  # without it no job has a description


def test_spool_input_is_region_wide_and_within_actor_limits(monkeypatch):
    runs = []
    monkeypatch.setattr(spool.apify, "run_actor", lambda a, i, t, **k: runs.append(i) or [])
    spool.search(Config(resume="r.md", roles=["x"], locations=["Bengaluru"]), "tok")
    assert runs[0]["location"] == "India"
    assert runs[0]["maxYearsExperience"] == 30  # default exp_max is 99; actor rejects > 30


@pytest.mark.parametrize("days,age", [(1, "1"), (2, "3"), (5, "7"), (14, "15"), (90, "30")])
def test_naukri_job_age_is_always_an_accepted_value(days, age):
    assert naukri._job_age(days) == age


def test_failed_keyword_keeps_results_already_paid_for(monkeypatch, capsys):
    def flaky(actor, run_input, token, **kw):
        if run_input["keywords"] == "b":
            raise RuntimeError("HTTP 502")
        return [LINKEDIN_ITEM]

    monkeypatch.setattr(linkedin.apify, "run_actor", flaky)
    cfg = Config(resume="r.md", roles=["x"], locations=["X"], keywords=["a", "b", "c"])
    assert len(linkedin.search(cfg, "tok")) == 2
    assert "'b': HTTP 502" in capsys.readouterr().err

    cfg.keywords = ["b"]
    with pytest.raises(RuntimeError, match="HTTP 502"):
        linkedin.search(cfg, "tok")


@pytest.mark.parametrize("text,expected", [
    ("3 hours ago", "2026-12-15 09:00"),
    ("1 day ago", "2026-12-14 12:00"),
    ("Just now", "2026-12-15 12:00"),
    ("30+ Days Ago", "2026-11-15 12:00"),
    ("2026-12-15", "2026-12-15"),
    ("", ""),
])
def test_absolute_date(text, expected):
    assert base.absolute_date(text, now=datetime(2026, 12, 15, 12, 0)) == expected


@pytest.mark.parametrize("stamp", ["1796725237", "1796725237000"])
def test_absolute_date_handles_unix_timestamps(stamp):
    expected = datetime.fromtimestamp(1796725237).strftime("%Y-%m-%d %H:%M")
    assert base.absolute_date(stamp) == expected


def test_phrases_run_in_parallel_but_keep_their_order():
    both_started = threading.Barrier(2, timeout=5)  # breaks if run one at a time

    def run(keyword):
        both_started.wait()
        return [keyword]

    assert base.per_keyword(["a", "b"], run) == ["a", "b"]
