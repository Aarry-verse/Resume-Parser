"""SQLite persistence layer.

- Every connection is committed on success, rolled back on error, and closed.
- initialize_database() is idempotent and migrates older databases.
- Candidate and screening rows are written in one transaction.
- Review status changes are written to an audit table (review_events).
"""

import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path



# --------------------------------------------------
# DATABASE CONFIGURATION
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent

# Allow an optional external database path.
# Otherwise use the application-local data directory.
DATABASE_DIR = Path(
    os.getenv("RESUME_DB_DIR", str(BASE_DIR / "data"))
).expanduser().resolve()

BACKUP_DIR = Path(
    os.getenv("RESUME_BACKUP_DIR", str(DATABASE_DIR / "backups"))
).expanduser().resolve()

DATABASE_PATH = Path(
    os.getenv(
        "RESUME_DB_PATH",
        str(DATABASE_DIR / "recruitment.db")
    )
).expanduser().resolve()

REVIEW_STATUSES = ["Pending", "Shortlisted", "Rejected"]


# --------------------------------------------------
# DATABASE CONNECTION
# --------------------------------------------------

@contextmanager
def get_connection():

    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(
    DATABASE_PATH,
    timeout=30
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        yield connection
        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def safe_json_loads(value, default=None):
    """Parse stored JSON; return `default` for empty or invalid values."""

    if value is None or value == "":
        return default

    if not isinstance(value, (str, bytes)):
        return value

    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


# --------------------------------------------------
# DATABASE INITIALIZATION (idempotent)
# --------------------------------------------------

def _columns(connection, table):
    return {
        row["name"]
        for row in connection.execute(f"PRAGMA table_info({table})")
    }


def _add_column_if_missing(connection, table, column, definition):

    if column not in _columns(connection, table):
        connection.execute(
            f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
        )


def initialize_database():

    with get_connection() as connection:

        connection.execute("""
            CREATE TABLE IF NOT EXISTS candidates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT,
                email TEXT,
                phone TEXT,
                experience REAL,
                skills TEXT,
                education TEXT,
                projects TEXT,
                certifications TEXT,
                resume_filename TEXT,
                created_at TEXT,
                resume_hash TEXT,
                resume_path TEXT,
                parsed_json TEXT
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS screening_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_id INTEGER,
                job_role TEXT,
                candidate_type TEXT,
                score REAL,
                status TEXT,
                criteria_scores TEXT,
                details TEXT,
                screened_at TEXT,
                review_status TEXT DEFAULT 'Pending',
                reviewed_at TEXT,
                rubric_version TEXT,
                FOREIGN KEY (candidate_id) REFERENCES candidates(id)
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS review_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                screening_id INTEGER NOT NULL,
                old_status TEXT,
                new_status TEXT NOT NULL,
                note TEXT,
                changed_at TEXT NOT NULL,
                FOREIGN KEY (screening_id) REFERENCES screening_results(id)
            )
        """)

        # Migrations for databases created by earlier versions
        for column, definition in [
            ("resume_hash", "TEXT"),
            ("resume_path", "TEXT"),
            ("parsed_json", "TEXT")
        ]:
            _add_column_if_missing(
                connection, "candidates", column, definition
            )

        for column, definition in [
            ("review_status", "TEXT DEFAULT 'Pending'"),
            ("reviewed_at", "TEXT"),
            ("rubric_version", "TEXT")
        ]:
            _add_column_if_missing(
                connection, "screening_results", column, definition
            )

        for statement in [
            "CREATE INDEX IF NOT EXISTS idx_candidates_email "
            "ON candidates(email)",
            "CREATE INDEX IF NOT EXISTS idx_screening_candidate "
            "ON screening_results(candidate_id)",
            "CREATE INDEX IF NOT EXISTS idx_screening_role "
            "ON screening_results(job_role)",
            "CREATE INDEX IF NOT EXISTS idx_screening_date "
            "ON screening_results(screened_at)",
            "CREATE INDEX IF NOT EXISTS idx_events_screening "
            "ON review_events(screening_id)"
        ]:
            connection.execute(statement)

        # One stored row per identical file. Older databases that already
        # contain duplicate hashes fall back to a plain index.
        try:
            connection.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_candidates_hash
                ON candidates(resume_hash)
                WHERE resume_hash IS NOT NULL
            """)
        except sqlite3.IntegrityError:
            connection.execute("""
                CREATE INDEX IF NOT EXISTS idx_candidates_hash_plain
                ON candidates(resume_hash)
            """)


# --------------------------------------------------
# RESUME DUPLICATE DETECTION
# --------------------------------------------------

def calculate_file_hash(file_bytes):

    return hashlib.sha256(file_bytes).hexdigest()


def get_candidate_by_hash(resume_hash):

    with get_connection() as connection:

        record = connection.execute("""
            SELECT *
            FROM candidates
            WHERE resume_hash = ?
            LIMIT 1
        """, (resume_hash,)).fetchone()

        return dict(record) if record else None


def resume_already_exists(resume_hash):

    return get_candidate_by_hash(resume_hash) is not None


# --------------------------------------------------
# SAVE CANDIDATE AND SCREENING RESULT
# --------------------------------------------------

def _insert_screening(
    connection, candidate_id, result, candidate_type, job_role
):

    cursor = connection.execute("""
        INSERT INTO screening_results (
            candidate_id,
            job_role,
            candidate_type,
            score,
            status,
            criteria_scores,
            details,
            screened_at,
            review_status,
            rubric_version
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        candidate_id,
        job_role,
        candidate_type,
        result["score"],
        result["status"],
        json.dumps(result["criteria_scores"]),
        json.dumps(result["details"]),
        datetime.now().isoformat(),
        "Pending",
        result["details"].get("rubric_version")
    ))

    return cursor.lastrowid


def save_screening_result(
    candidate,
    result,
    candidate_type,
    job_role,
    filename,
    resume_hash,
    resume_path=None
):
    """Insert candidate + screening result atomically.

    Returns {"candidate_id": int, "screening_id": int}.
    Raises DuplicateResumeError if the file hash is already stored.
    """

    try:
        with get_connection() as connection:

            cursor = connection.execute("""
                INSERT INTO candidates (
                    name, email, phone, experience,
                    skills, education, projects, certifications,
                    resume_filename, created_at,
                    resume_hash, resume_path, parsed_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                candidate.name,
                candidate.email,
                candidate.phone,
                candidate.total_experience_years,
                json.dumps(candidate.skills),
                json.dumps(candidate.education),
                json.dumps(candidate.projects),
                json.dumps(candidate.certifications),
                filename,
                datetime.now().isoformat(),
                resume_hash,
                resume_path,
                candidate.model_dump_json()
            ))

            candidate_id = cursor.lastrowid

            screening_id = _insert_screening(
                connection, candidate_id, result,
                candidate_type, job_role
            )

            return {
                "candidate_id": candidate_id,
                "screening_id": screening_id
            }

    except sqlite3.IntegrityError as error:
        if "resume_hash" in str(error) or "UNIQUE" in str(error):
            raise DuplicateResumeError(
                "This resume file is already stored."
            ) from error
        raise


def add_screening_for_existing_candidate(
    candidate_id, result, candidate_type, job_role
):
    """Screen an already-stored candidate against another job."""

    with get_connection() as connection:

        return _insert_screening(
            connection, candidate_id, result, candidate_type, job_role
        )


# --------------------------------------------------
# QUERIES
# --------------------------------------------------

def get_all_screening_results():

    with get_connection() as connection:

        rows = connection.execute("""
            SELECT
                screening_results.id AS id,
                screening_results.candidate_id,
                screening_results.job_role,
                screening_results.candidate_type,
                screening_results.score,
                screening_results.status,
                screening_results.criteria_scores,
                screening_results.details,
                screening_results.screened_at,
                screening_results.review_status,
                screening_results.reviewed_at,
                screening_results.rubric_version,

                candidates.name,
                candidates.email,
                candidates.phone,
                candidates.experience,
                candidates.skills,
                candidates.education,
                candidates.projects,
                candidates.certifications,
                candidates.resume_filename,
                candidates.resume_path,
                candidates.created_at

            FROM screening_results

            INNER JOIN candidates
                ON screening_results.candidate_id = candidates.id

            ORDER BY screening_results.id DESC
        """).fetchall()

        return [dict(row) for row in rows]


def get_all_candidates():

    with get_connection() as connection:

        rows = connection.execute("""
            SELECT *
            FROM candidates
            ORDER BY id DESC
        """).fetchall()

        return [dict(row) for row in rows]


def get_candidate_profile(candidate_id):

    with get_connection() as connection:

        candidate = connection.execute("""
            SELECT *
            FROM candidates
            WHERE id = ?
        """, (candidate_id,)).fetchone()

        if candidate is None:
            return None

        candidate = dict(candidate)

        screenings = connection.execute("""
            SELECT
                id, job_role, candidate_type, score, status,
                criteria_scores, details, screened_at,
                review_status, reviewed_at, rubric_version
            FROM screening_results
            WHERE candidate_id = ?
            ORDER BY id DESC
        """, (candidate_id,)).fetchall()

        candidate["screening_history"] = [dict(row) for row in screenings]

        return candidate


# --------------------------------------------------
# REVIEW STATUS (with audit trail)
# --------------------------------------------------

def update_candidate_status(screening_id, new_status, note=None):

    if new_status not in REVIEW_STATUSES:
        raise ValueError("Invalid candidate review status.")

    now = datetime.now().isoformat()

    with get_connection() as connection:

        row = connection.execute("""
            SELECT review_status
            FROM screening_results
            WHERE id = ?
        """, (screening_id,)).fetchone()

        if row is None:
            return False

        connection.execute("""
            UPDATE screening_results
            SET review_status = ?, reviewed_at = ?
            WHERE id = ?
        """, (new_status, now, screening_id))

        connection.execute("""
            INSERT INTO review_events (
                screening_id, old_status, new_status, note, changed_at
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            screening_id,
            row["review_status"],
            new_status,
            (note or "").strip() or None,
            now
        ))

        return True


def get_review_events(screening_id):

    with get_connection() as connection:

        rows = connection.execute("""
            SELECT old_status, new_status, note, changed_at
            FROM review_events
            WHERE screening_id = ?
            ORDER BY id DESC
        """, (screening_id,)).fetchall()

        return [dict(row) for row in rows]


# --------------------------------------------------
# BACKUP / DELETE / STATISTICS
# --------------------------------------------------

def backup_database():
    """Copy the database using SQLite's online backup API."""

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    backup_path = BACKUP_DIR / (
        "recruitment_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".db"
    )

    source = sqlite3.connect(DATABASE_PATH)
    target = sqlite3.connect(backup_path)

    try:
        source.backup(target)
    finally:
        target.close()
        source.close()

    return backup_path


def delete_all_records(create_backup=True):
    """Delete every candidate and screening record.

    A backup is made first unless explicitly disabled.
    Returns the backup path (or None).
    """

    backup_path = backup_database() if create_backup else None

    with get_connection() as connection:
        connection.execute("DELETE FROM review_events")
        connection.execute("DELETE FROM screening_results")
        connection.execute("DELETE FROM candidates")

    return backup_path


def get_database_statistics():

    with get_connection() as connection:

        candidates = connection.execute(
            "SELECT COUNT(*) AS total FROM candidates"
        ).fetchone()["total"]

        screenings = connection.execute(
            "SELECT COUNT(*) AS total FROM screening_results"
        ).fetchone()["total"]

        return {
            "total_candidates": candidates,
            "total_screenings": screenings
        }
