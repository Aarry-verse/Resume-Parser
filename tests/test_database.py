import sqlite3

import pytest

from modules import database as dbm
from modules.parser import JobD, Resume
from modules.scoring import calculate_score


def make(skills=("Python",)):
    cand = Resume(name="A", email="a@x.com", skills=list(skills))
    res = calculate_score(JobD(role="Dev", required_skills=["Python"]), cand, "fresher")
    return cand, res


def save(db, h="h1"):
    cand, res = make()
    return db.save_screening_result(cand, res, "fresher", "Dev", "a.pdf", h, "/x/a.pdf")


def test_initialize_twice(db):
    db.initialize_database()
    db.initialize_database()


def test_migrates_legacy_database(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE candidates (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, email TEXT,"
                " phone TEXT, experience REAL, skills TEXT, education TEXT, projects TEXT,"
                " certifications TEXT, resume_filename TEXT, created_at TEXT)")
    con.execute("CREATE TABLE screening_results (id INTEGER PRIMARY KEY AUTOINCREMENT, candidate_id INTEGER,"
                " job_role TEXT, candidate_type TEXT, score REAL, status TEXT, criteria_scores TEXT,"
                " details TEXT, screened_at TEXT)")
    con.execute("INSERT INTO candidates (name) VALUES ('Old')")
    con.commit(); con.close()

    monkeypatch.setattr(dbm, "DATABASE_PATH", path)
    dbm.initialize_database()
    dbm.initialize_database()
    assert dbm.get_all_candidates()[0]["name"] == "Old"
    assert save(dbm, "new")["candidate_id"] > 0


def test_save_and_fetch(db):
    ids = save(db)
    rows = db.get_all_screening_results()
    assert len(rows) == 1 and rows[0]["id"] == ids["screening_id"]
    assert rows[0]["review_status"] == "Pending"
    assert rows[0]["rubric_version"] == "2.0"


def test_duplicate_hash_rejected(db):
    save(db)
    with pytest.raises(db.DuplicateResumeError):
        save(db)
    assert db.get_database_statistics()["total_candidates"] == 1


def test_failed_result_insert_leaves_no_orphan(db):
    cand, _ = make()
    with pytest.raises(KeyError):
        db.save_screening_result(cand, {"score": 1, "status": "x", "details": {}},
                                 "fresher", "Dev", "a.pdf", "h9", None)
    assert db.get_database_statistics() == {"total_candidates": 0, "total_screenings": 0}


def test_status_update_and_audit(db):
    sid = save(db)["screening_id"]
    assert db.update_candidate_status(sid, "Shortlisted", "strong SQL")
    assert db.update_candidate_status(sid, "Rejected")
    assert db.get_all_screening_results()[0]["review_status"] == "Rejected"
    events = db.get_review_events(sid)
    assert [e["new_status"] for e in events] == ["Rejected", "Shortlisted"]
    assert events[1]["old_status"] == "Pending" and events[1]["note"] == "strong SQL"


def test_invalid_status_and_unknown_id(db):
    sid = save(db)["screening_id"]
    with pytest.raises(ValueError):
        db.update_candidate_status(sid, "Hired")
    assert db.update_candidate_status(9999, "Pending") is False


def test_second_screening_same_candidate(db):
    ids = save(db)
    cand, res = make()
    db.add_screening_for_existing_candidate(ids["candidate_id"], res, "fresher", "Other Role")
    assert len(db.get_candidate_profile(ids["candidate_id"])["screening_history"]) == 2


def test_delete_all_makes_backup(db):
    sid = save(db)["screening_id"]
    db.update_candidate_status(sid, "Shortlisted")
    backup = db.delete_all_records()
    assert backup.exists()
    assert db.get_database_statistics() == {"total_candidates": 0, "total_screenings": 0}
    # the backup still holds the data
    con = sqlite3.connect(backup)
    assert con.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 1
    con.close()


def test_safe_json_loads():
    assert db_safe("not json", []) == []
    assert db_safe(None, {}) == {}
    assert db_safe('["a"]', []) == ["a"]


def db_safe(v, d):
    return dbm.safe_json_loads(v, d)


def test_parameterized_queries_resist_injection(db):
    cand, res = make()
    cand.name = "x'); DROP TABLE candidates;--"
    db.save_screening_result(cand, res, "fresher", "Dev", "a.pdf", "hx", None)
    assert db.get_database_statistics()["total_candidates"] == 1
