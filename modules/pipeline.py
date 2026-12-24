"""Batch screening workflow, independent of Streamlit so it can be tested.

One failed resume never stops the batch: every file gets its own outcome.
"""

import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from modules import database
from modules.parser import Resume, parse_resume, read_resume
from modules.scoring import calculate_score

ALLOWED_EXTENSIONS = {".pdf", ".docx"}
MAX_FILE_BYTES = 10 * 1024 * 1024
STORAGE_DIR = Path(
    os.getenv(
        "RESUME_STORAGE_DIR",
        str(database.BASE_DIR / "resume_storage")
    )
).expanduser().resolve()


@dataclass
class FileOutcome:
    filename: str
    outcome: str                 # "success" | "duplicate" | "error"
    message: str = ""
    candidate_id: int | None = None
    screening_id: int | None = None
    candidate: Resume | None = None
    result: dict | None = None


def _store_file(data, extension, storage_dir):
    storage_dir = Path(storage_dir or STORAGE_DIR).expanduser().resolve()
    storage_dir.mkdir(parents=True, exist_ok=True)

    path = storage_dir / f"{uuid.uuid4().hex}{extension}"

    try:
        path.write_bytes(data)

        if not path.is_file() or path.stat().st_size != len(data):
            raise OSError("Resume file was not saved completely.")

        return path.resolve()

    except Exception:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _candidate_from_record(record):

    parsed = record.get("parsed_json")

    if not parsed:
        return None

    try:
        return Resume.model_validate_json(parsed)
    except Exception:
        return None


def process_resume_file(
    uploaded_file,
    job,
    candidate_type,
    allow_rescreen=False,
    storage_dir=None
):
    """Screen one uploaded file. Never raises; returns a FileOutcome."""

    filename = getattr(uploaded_file, "name", "unknown")
    stored_path = None

    try:
        extension = Path(filename).suffix.lower()

        if extension not in ALLOWED_EXTENSIONS:
            return FileOutcome(
                filename, "error",
                f"Unsupported file type '{extension or 'none'}'. "
                "Only PDF and DOCX are accepted."
            )

        data = uploaded_file.getvalue()

        if not data:
            return FileOutcome(filename, "error", "The file is empty (0 bytes).")

        if len(data) > MAX_FILE_BYTES:
            return FileOutcome(
                filename, "error",
                f"File is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB."
            )

        resume_hash = database.calculate_file_hash(data)
        existing = database.get_candidate_by_hash(resume_hash)

        # ---- identical file already stored ----------------------------
        if existing:

            who = existing.get("name") or existing.get("resume_filename")

            if not allow_rescreen:
                return FileOutcome(
                    filename, "duplicate",
                    f"Identical file already stored (candidate #{existing['id']}, "
                    f"{who}). Tick 'Re-screen existing resumes' to score it "
                    "against this job."
                )

            candidate = _candidate_from_record(existing)

            if candidate is None:
                return FileOutcome(
                    filename, "duplicate",
                    f"Already stored as candidate #{existing['id']}, but it was "
                    "saved by an older version without full parsed data, so it "
                    "cannot be re-screened. Delete the record and upload again."
                )

            result = calculate_score(job, candidate, candidate_type)

            screening_id = database.add_screening_for_existing_candidate(
                existing["id"], result, candidate_type, job.role
            )

            return FileOutcome(
                filename, "success",
                f"Re-screened existing candidate #{existing['id']}.",
                candidate_id=existing["id"],
                screening_id=screening_id,
                candidate=candidate,
                result=result
            )

        # ---- new resume -----------------------------------------------
        text = read_resume(uploaded_file)
        candidate = parse_resume(text)
        result = calculate_score(job, candidate, candidate_type)

        stored_path = _store_file(data, extension, storage_dir)

        ids = database.save_screening_result(
            candidate=candidate,
            result=result,
            candidate_type=candidate_type,
            job_role=job.role,
            filename=filename,
            resume_hash=resume_hash,
            resume_path=str(stored_path)
        )

        return FileOutcome(
            filename, "success", "Screened and saved.",
            candidate_id=ids["candidate_id"],
            screening_id=ids["screening_id"],
            candidate=candidate,
            result=result
        )

    except database.DuplicateResumeError:
        _cleanup(stored_path)
        return FileOutcome(
            filename, "duplicate", "Identical file was just stored by another process."
        )

    except Exception as error:
        _cleanup(stored_path)
        message = str(error) or type(error).__name__
        return FileOutcome(filename, "error", message)


def _cleanup(path):

    if path:
        try:
            os.remove(path)
        except OSError:
            pass


def process_batch(
    job,
    uploaded_files,
    candidate_type,
    allow_rescreen=False,
    progress_callback=None,
    storage_dir=None
):
    outcomes = []
    total = len(uploaded_files)

    def report_progress(index, filename):
        if progress_callback:
            try:
                progress_callback(index, total, filename)
            except Exception:
                pass

    for index, uploaded_file in enumerate(uploaded_files):
        filename = getattr(uploaded_file, "name", "unknown")
        report_progress(index, filename)

        outcomes.append(
            process_resume_file(
                uploaded_file,
                job,
                candidate_type,
                allow_rescreen,
                storage_dir
            )
        )

    report_progress(total, "")

    return outcomes
