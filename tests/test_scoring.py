import pytest

from modules.parser import Experience, JobD, Resume
from modules.scoring import (
    WEIGHTS, calculate_score, canonicalize_skill, contains_term,
    education_match, experience_match, normalize, rank_candidates,
)


def job(**kw):
    base = dict(
        role="Backend Developer",
        required_skills=["Python", "SQL", "FastAPI", "REST APIs"],
        education_requirements=["Bachelor's degree in Computer Science"],
    )
    base.update(kw)
    return JobD(**base)


def resume(**kw):
    base = dict(
        name="Rahul Sharma",
        skills=["python", "SQL", "FastAPI"],
        education=["B.Tech in Computer Science and Engineering"],
        projects=["Built an inventory API with Python and FastAPI"],
    )
    base.update(kw)
    return Resume(**base)


# ---------- normalization / matching ----------

def test_alias_canonicalization():
    assert canonicalize_skill("JS") == "javascript"
    assert canonicalize_skill("Amazon Web Services") == "aws"
    assert canonicalize_skill("PostgreSQL") == "postgres"
    assert canonicalize_skill("REST APIs") == "rest api"


def test_whole_word_matching():
    assert not contains_term(normalize("worked at google"), "go")
    assert not contains_term(normalize("javascript developer"), "java")
    assert contains_term(normalize("wrote c++ code"), "c++")
    assert contains_term(normalize("Used Node.js daily"), "node.js")


# ---------- score math ----------

def test_deterministic_score_matches_formula():
    r = calculate_score(job(), resume(), "fresher")
    c = r["criteria_scores"]

    assert c["skills"] == 75.0                   # 3 of 4 required
    assert c["education"] == 100.0
    assert c["certifications"] is None           # nothing requested
    assert c["preferred_skills"] is None

    w = WEIGHTS["fresher"]
    active = {k: v for k, v in c.items() if v is not None}
    expected = sum(v * w[k] for k, v in active.items()) / sum(w[k] for k in active)
    assert r["score"] == round(expected, 2)
    assert r["details"]["rubric_version"] == "2.0"


def test_active_weights_sum_to_100():
    r = calculate_score(job(), resume(), "fresher")
    assert sum(r["details"]["active_weights"].values()) == pytest.approx(100, abs=0.1)


def test_same_inputs_same_score():
    a = calculate_score(job(), resume(), "fresher")["score"]
    b = calculate_score(job(), resume(), "fresher")["score"]
    assert a == b


def test_name_and_email_do_not_affect_score():
    a = calculate_score(job(), resume(name="Aarav", email="a@x.com"), "fresher")
    b = calculate_score(job(), resume(name="Zoya", email="z@y.org"), "fresher")
    assert a["score"] == b["score"]


def test_missing_required_skill_is_visible():
    d = calculate_score(job(), resume(), "fresher")["details"]
    assert d["missing_skills"] == ["REST APIs"]
    assert any("REST APIs" in w for w in d["warnings"])


def test_preferred_skills_scored_separately():
    j = job(preferred_skills=["Docker", "AWS"])
    r = calculate_score(j, resume(skills=["python", "sql", "fastapi", "docker"]), "fresher")
    assert r["criteria_scores"]["preferred_skills"] == 50.0
    assert r["details"]["matched_preferred_skills"] == ["Docker"]
    # a missing preferred skill is never listed as a missing REQUIRED skill
    assert "AWS" not in r["details"]["missing_skills"]


# ---------- unknown vs zero ----------

def test_no_projects_is_not_provided_not_zero():
    r = calculate_score(job(), resume(projects=[]), "fresher")
    assert r["criteria_scores"]["projects"] is None
    assert "projects" in r["details"]["not_provided"]
    assert "projects" not in r["details"]["active_weights"]


def test_missing_education_is_not_provided():
    r = calculate_score(job(), resume(education=[]), "fresher")
    assert r["criteria_scores"]["education"] is None


def test_low_completeness_flagged():
    j = JobD(role="X", required_skills=["Python"], education_requirements=["Bachelor's degree"])
    r = calculate_score(j, Resume(skills=["Python"]), "fresher")
    assert r["details"]["completeness"] < 60
    assert r["status"].endswith("(partial data)")


def test_insufficient_information():
    r = calculate_score(JobD(role="X"), Resume(), "fresher")
    assert r["score"] is None
    assert r["status"] == "Insufficient matching information"


# ---------- fresher vs experienced ----------

def test_fresher_ignores_experience():
    r = calculate_score(job(minimum_experience=5), resume(total_experience_years=0), "fresher")
    assert "experience" not in r["criteria_scores"]


def test_experienced_uses_experience():
    j = job(minimum_experience=4)
    r = calculate_score(j, resume(total_experience_years=2), "experienced")
    assert r["criteria_scores"]["experience"] == 50.0
    assert r["details"]["experience_status"] == "Requirement not met"


def test_experienced_with_unknown_experience():
    r = calculate_score(job(minimum_experience=4), resume(), "experienced")
    assert r["criteria_scores"]["experience"] is None
    assert "Candidate experience is not available" in r["details"]["not_provided"]["experience"]


def test_experience_capped_at_100():
    s, status = experience_match(job(minimum_experience=2), resume(total_experience_years=10))
    assert s == 100.0 and status == "Requirement met"


def test_invalid_candidate_type():
    with pytest.raises(ValueError):
        calculate_score(job(), resume(), "intern")


# ---------- education ----------

@pytest.mark.parametrize("req,edu,expected", [
    ("Bachelor's degree in Computer Science", ["B.Tech in Computer Science"], 100.0),
    ("Bachelor's degree in Computer Science", ["MCA"], 0.0),
    ("Bachelor's degree", ["M.Tech in Data Science"], 100.0),     # higher degree
    ("Master's degree", ["B.Sc Physics"], 0.0),
    ("Bachelor's in Computer Science, Engineering or related field",
     ["B.E. in Electronics Engineering"], 100.0),
])
def test_education_matching(req, edu, expected):
    score, _ = education_match(JobD(role="x", education_requirements=[req]), Resume(education=edu))
    assert score == expected


# ---------- evidence ----------

def test_evidence_has_source_and_excerpt():
    ev = calculate_score(job(), resume(), "fresher")["details"]["evidence"]
    sources = [e["source"] for e in ev["FastAPI"]]
    assert "Skills list" in sources and "Project 1" in sources
    assert "FastAPI" in next(e["excerpt"] for e in ev["FastAPI"] if e["source"] == "Project 1")


def test_skill_in_experience_counts():
    r = resume(skills=[], experiences=[Experience(
        role="Intern", company="Acme", description="Wrote SQL reports",
        skills_used=["Python"])])
    d = calculate_score(job(), r, "fresher")["details"]
    assert "Python" in d["matched_skills"]
    assert "SQL" not in d["matched_skills"]    # described, never declared


# ---------- ranking ----------

def test_ranking_puts_unscored_last():
    ranked = rank_candidates(
        JobD(role="X", required_skills=["Python"]),
        [Resume(name="None"), Resume(name="Low", skills=["Java"]), Resume(name="High", skills=["Python"])],
        "fresher",
    )
    names = [r["name"] for r in ranked]
    assert names[0] == "High" and names[-1] != "High"
