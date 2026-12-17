"""Ranking order: the jobs Claude rates first should be plausible ones."""

import pytest

from jobscan.config import Config
from jobscan.models import Job
from jobscan.prescore import _exp_fit, _mentions, _years_in_text, prescore
from jobscan.profile import Profile

CFG = Config(resume="r.md", roles=["product manager"], locations=["Pune"], exp_min=2, exp_max=6)
PROFILE = Profile(skills=["Jira", "Figma"], titles=["Assistant Product Manager"])


def _job(title="Product Manager", description="", experience=""):
    return Job(source="linkedin", title=title, company="C", location="Pune",
               description=description, experience_required=experience)


@pytest.mark.parametrize("text,years", [
    ("3-5 years of relevant product experience", (3, 5)),
    ("Experience: 2 to 4 years", (2, 4)),
    ("2\u20134 years of experience", (2, 4)),
    ("8+ yrs experience in SaaS", (8, None)),
    ("Trusted by brands for 20 years. " + "We build tools. " * 6 + "3+ years of experience",
     (3, None)),
    ("We have been in business for 7 years", (None, None)),
    ("", (None, None)),
])
def test_years_are_read_from_the_description(text, years):
    assert _years_in_text(text) == years


@pytest.mark.parametrize("title,description,experience,fit", [
    ("Product Manager", "3+ years of experience", "", 1.0),
    ("Product Manager", "12+ years of experience", "", 0.0),
    ("Product Manager", "", "", 0.5),                                # nothing to go on
    ("Product Manager", "", "Mid-Senior level", 0.5),                # LinkedIn's label
    ("Product Manager", "12+ years of experience", "2-4 Yrs", 1.0),  # the board's field wins
    ("VP, Product Manager", "", "", 0.0),
    ("Principal Product Manager", "3+ years of experience", "", 0.0),
    ("Senior Product Manager", "", "", 1.0),                         # implies 5, within 2-6
    ("Product Manager Intern", "", "", 0.0),
])
def test_experience_fit(title, description, experience, fit):
    assert _exp_fit(_job(title, description, experience), PROFILE, CFG) == fit


def test_executive_title_is_fine_when_the_user_holds_or_wants_it():
    wants = Config(resume="r.md", roles=["staff engineer"], locations=["Pune"],
                   exp_min=2, exp_max=6)
    assert _exp_fit(_job("Staff Engineer"), PROFILE, wants) == 0.5
    holds = Profile(titles=["Principal Product Manager"])
    assert _exp_fit(_job("Principal Product Manager"), holds, CFG) == 0.5


def test_suitable_job_ranks_above_a_too_senior_one():
    text = "{} years of experience. Jira, Figma."
    assert (prescore(_job(description=text.format("3+")), PROFILE, CFG)
            > prescore(_job("Principal Product Manager", text.format("12+")), PROFILE, CFG))


@pytest.mark.parametrize("skill,text,found", [
    ("git", "digital products", False),
    ("git", "git, docker", True),
    ("node.js", "built with nodejs", True),
    ("node.js", "node js and react", True),
    ("rest api", "designing rest apis", True),
    ("c++", "c++ and go", True),
])
def test_skills_match_whole_words(skill, text, found):
    assert _mentions(text, skill) is found
