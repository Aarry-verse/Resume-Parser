from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from modules.parser import JobD, Resume
from modules.scoring import calculate_score

APP = str(Path(__file__).resolve().parent.parent / "app.py")

PAGES = [
    "Dashboard", "Screen resumes", "Review decisions",
    "History & export", "Candidate profiles", "Analytics", "Settings",
]


def add(db, name="Smoke Test", h="h1", status=None):
    cand = Resume(name=name, email="s@x.com", skills=["Python"],
                  education=["B.Tech Computer Science"], projects=["Python API"])
    res = calculate_score(JobD(role="Dev", required_skills=["Python", "Go"]), cand, "fresher")
    ids = db.save_screening_result(cand, res, "fresher", "Dev", "s.pdf", h, None)
    if status:
        db.update_candidate_status(ids["screening_id"], status)
    return ids


def run(page="Dashboard"):
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["nav"] = page
    return at.run()


@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders_empty(db, page):
    at = run(page)
    assert not at.exception, [e.value for e in at.exception]


@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders_with_data(db, page):
    add(db, "A", "h1", "Shortlisted"); add(db, "B", "h2", "Rejected"); add(db, "C", "h3")
    at = run(page)
    assert not at.exception, [e.value for e in at.exception]


def test_dashboard_buttons_navigate(db):
    add(db)
    at = run("Dashboard")
    at.button(key="dash_review_now").click().run()
    assert at.session_state["nav"] == "Review decisions"
    assert not at.exception


def test_status_update_through_ui(db):
    sid = add(db)["screening_id"]
    at = run("Review decisions")
    at.selectbox(key=f"status_{sid}").select("Shortlisted")
    at.button(key=f"save_{sid}").click().run()
    assert not at.exception
    assert db.get_all_screening_results()[0]["review_status"] == "Shortlisted"


def test_resume_text_cannot_inject_html(db):
    add(db, name="<script>alert(1)</script>")
    at = run("Dashboard")
    assert not at.exception
    html = " ".join(m.value for m in at.markdown)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_page_survives_actions(db):
    sid = add(db)["screening_id"]
    at = run("Review decisions")
    at.selectbox(key=f"status_{sid}").select("Rejected")
    at.button(key=f"save_{sid}").click().run()
    assert at.session_state["nav"] == "Review decisions"
    assert not at.exception
    at.run()   # plain rerun must not bounce back to the Dashboard
    assert at.session_state["nav"] == "Review decisions"
