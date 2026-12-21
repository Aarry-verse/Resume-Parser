# Resume Screening & Recruitment Management System

Local, single-recruiter tool: paste a job description, upload PDF/DOCX resumes,
get an explainable job-match score, record your own decision, export reports.
**Scores support a human decision; they never shortlist or reject anyone.**

## Setup (Windows PowerShell)

```powershell
cd "C:\Aary\Projects\Resume_Parser"
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env      # then put your GROQ_API_KEY in .env
streamlit run app.py
```

## Run the tests

```powershell
pip install -r requirements-dev.txt
python -m pytest -q
```

## Layout

| Path | Purpose |
|---|---|
| `app.py` | Streamlit pages (sidebar navigation) |
| `modules/ui.py` | Theme CSS, cards, charts (escape all resume text with `esc()`) |
| `.streamlit/config.toml` | Theme colours, localhost-only server |
| `modules/parser.py` | PDF/DOCX text, Groq extraction, Pydantic validation, retries |
| `modules/scoring.py` | Rubric v2.0, evidence, weights, completeness |
| `modules/pipeline.py` | Batch workflow: validation, duplicates, per-file outcomes |
| `modules/database.py` | SQLite, migrations, audit trail, backup |
| `modules/exports.py` | CSV / Excel reports (formula-injection safe) |
| `tests/` | Parser, scoring, database, pipeline, export, UI smoke tests |

## Scoring rubric v2.0

| Criterion | Fresher | Experienced |
|---|---|---|
| Required skills (declared) | 35 | 30 |
| Preferred skills (declared) | 5 | 5 |
| Projects / applied work | 30 | 15 |
| Experience vs. minimum | - | 35 |
| Education | 20 | 10 |
| Certifications | 10 | 5 |

* A criterion that cannot be evaluated is **"Not provided"**, not zero. Its weight is
  redistributed; the UI shows effective weights and a **completeness** percentage.
* Skills are matched as whole words with aliases (`JS` = JavaScript, `REST APIs` = REST API).
* "Projects" = required skills demonstrated in project text or experience entries;
  "Skills" = required skills the candidate declares. A skill can legitimately support both.
* Name, email, phone and all personal characteristics never enter the score.
* Every score stores its `rubric_version`; records from earlier versions show as 1.0.

## Known limitations

* Duplicate detection is SHA-256 of file bytes: edited copies are not detected.
* Matching is lexical, not semantic ("ML" matches "machine learning" only via the alias table).
* Education matching combines all education lines; degree level + field keywords only.
* Scanned/image-only PDFs have no text and are reported as errors (no OCR).
* Records saved by the previous version have no `parsed_json`, so they cannot be re-screened
  against a new job; they still display normally.
* `resume_storage/` files are not removed by "Delete all records".
* Heuristic scores are not a validated predictor of job performance.
