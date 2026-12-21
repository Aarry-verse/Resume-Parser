import json
from io import BytesIO
from types import SimpleNamespace

from docx import Document

from modules import pipeline
from modules.parser import JobD, ParserError, Resume

JOB = JobD(role="Dev", required_skills=["Python", "SQL"])


def upload(name="a.docx", text="Alice Python SQL", data=None):
    if data is None:
        doc = Document(); doc.add_paragraph(text)
        buf = BytesIO(); doc.save(buf); data = buf.getvalue()
    return SimpleNamespace(name=name, getvalue=lambda: data)


def fake_parse(monkeypatch, **kw):
    resume = Resume(name="Alice", email="a@x.com", skills=["Python", "SQL"], **kw)
    monkeypatch.setattr(pipeline, "parse_resume", lambda text: resume)


def run(db, tmp_path, files, **kw):
    return pipeline.process_batch(JOB, files, "fresher", storage_dir=tmp_path / "store", **kw)


def test_success(db, tmp_path, monkeypatch):
    fake_parse(monkeypatch)
    [out] = run(db, tmp_path, [upload()])
    assert out.outcome == "success" and out.result["score"] == 100.0
    assert db.get_database_statistics()["total_screenings"] == 1
    assert len(list((tmp_path / "store").iterdir())) == 1


def test_duplicate_skipped_then_rescreened(db, tmp_path, monkeypatch):
    fake_parse(monkeypatch)
    f = upload()
    run(db, tmp_path, [f])
    [dup] = run(db, tmp_path, [f])
    assert dup.outcome == "duplicate" and db.get_database_statistics()["total_screenings"] == 1

    [again] = run(db, tmp_path, [f], allow_rescreen=True)
    assert again.outcome == "success"
    assert db.get_database_statistics() == {"total_candidates": 1, "total_screenings": 2}


def test_bad_files_do_not_stop_batch(db, tmp_path, monkeypatch):
    fake_parse(monkeypatch)
    files = [
        upload("good.docx", "one"),
        upload("empty.docx", data=b""),
        upload("notes.txt", data=b"hello"),
        upload("broken.docx", data=b"not a zip"),
        upload("good2.docx", "two"),
    ]
    outs = run(db, tmp_path, files)
    assert [o.outcome for o in outs] == ["success", "error", "error", "error", "success"]
    assert "empty" in outs[1].message.lower()
    assert "Unsupported" in outs[2].message
    assert db.get_database_statistics()["total_screenings"] == 2


def test_parser_failure_isolated(db, tmp_path, monkeypatch):
    calls = {"n": 0}
    def flaky(text):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ParserError("Parsing failed: AI service error.")
        return Resume(name="B", skills=["Python"])
    monkeypatch.setattr(pipeline, "parse_resume", flaky)
    outs = run(db, tmp_path, [upload("a.docx", "one"), upload("b.docx", "two")])
    assert [o.outcome for o in outs] == ["error", "success"]


def test_db_failure_removes_stored_file(db, tmp_path, monkeypatch):
    fake_parse(monkeypatch)
    def boom(**kw): raise RuntimeError("disk full")
    monkeypatch.setattr(pipeline.database, "save_screening_result", boom)
    [out] = run(db, tmp_path, [upload()])
    assert out.outcome == "error"
    assert list((tmp_path / "store").iterdir()) == []


def test_oversize_file(db, tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "MAX_FILE_BYTES", 10)
    [out] = run(db, tmp_path, [upload()])
    assert out.outcome == "error" and "larger" in out.message


def test_legacy_record_cannot_be_rescreened(db, tmp_path, monkeypatch):
    fake_parse(monkeypatch)
    f = upload()
    run(db, tmp_path, [f])
    with db.get_connection() as c:
        c.execute("UPDATE candidates SET parsed_json = NULL")
    [out] = run(db, tmp_path, [f], allow_rescreen=True)
    assert out.outcome == "duplicate" and "older version" in out.message
