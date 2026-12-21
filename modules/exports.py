"""Report builders for CSV / Excel export (spreadsheet-injection safe)."""

import re
from io import BytesIO

import pandas as pd

from modules.database import safe_json_loads

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


PHONE_LIKE = re.compile(r"^\+?[\d\s().-]+$")


def sanitize_cell(value):
    """Stop spreadsheet apps from running text such as '=HYPERLINK(...)'."""

    if (
        isinstance(value, str)
        and value.startswith(FORMULA_PREFIXES)
        and not PHONE_LIKE.match(value)
    ):
        return "'" + value

    return value


def sanitize_dataframe(df):

    return df.apply(lambda column: column.map(sanitize_cell)) \
        if not df.empty else df


def to_csv_bytes(df):
    # utf-8-sig so Excel opens non-ASCII names correctly
    return sanitize_dataframe(df).to_csv(index=False).encode("utf-8-sig")


def to_excel_bytes(df, sheet_name="Report"):

    buffer = BytesIO()

    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        sanitize_dataframe(df).to_excel(
            writer, index=False, sheet_name=sheet_name
        )

    return buffer.getvalue()


def screening_report(records):
    """Flatten stored screening rows into a stable-column DataFrame."""

    rows = []

    for record in records:

        details = safe_json_loads(record.get("details"), {}) or {}
        criteria = safe_json_loads(record.get("criteria_scores"), {}) or {}

        rows.append({
            "Screening ID": record.get("id"),
            "Name": record.get("name"),
            "Email": record.get("email"),
            "Phone": record.get("phone"),
            "Job Role": record.get("job_role"),
            "Candidate Type": record.get("candidate_type"),
            "Score (%)": record.get("score"),
            "Completeness (%)": details.get("completeness"),
            "Skills (%)": criteria.get("skills"),
            "Preferred Skills (%)": criteria.get("preferred_skills"),
            "Projects (%)": criteria.get("projects"),
            "Experience (%)": criteria.get("experience"),
            "Education (%)": criteria.get("education"),
            "Certifications (%)": criteria.get("certifications"),
            "Matched Skills": ", ".join(details.get("matched_skills", [])),
            "Missing Skills": ", ".join(details.get("missing_skills", [])),
            "Warnings": " | ".join(details.get("warnings", [])),
            "System Status": record.get("status"),
            "Review Status": record.get("review_status"),
            "Reviewed At": record.get("reviewed_at"),
            "Screened At": record.get("screened_at"),
            "Rubric Version": record.get("rubric_version") or "1.0",
            "Resume File": record.get("resume_filename")
        })

    return pd.DataFrame(rows)
