import json
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from modules import database
from modules.database import (
    REVIEW_STATUSES,
    get_all_candidates,
    get_all_screening_results,
    get_candidate_profile,
    get_review_events,
    initialize_database,
    safe_json_loads,
    update_candidate_status,
)
from modules.exports import screening_report, to_csv_bytes, to_excel_bytes
from modules.parser import ParserError, api_key_configured, extract_job_description
from modules.pipeline import STORAGE_DIR, process_batch
from modules.scoring import CRITERIA_LABELS
from modules.ui import (
    candidate_row, esc, inject_css, kpi_card, page_header, panel_title,
    review_progress_gauge, weekly_activity_chart, brand,
)

# --------------------------------------------------
# PAGE SETUP
# --------------------------------------------------

st.set_page_config(
    page_title="AI Resume Screening System",
    page_icon="📄",
    layout="wide",
    initial_sidebar_state="expanded"
)

initialize_database()
inject_css()

EXCEL_MIME = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)


# --------------------------------------------------
# SMALL UI HELPERS
# --------------------------------------------------

def show_df(df):
    """st.dataframe that works on old and new Streamlit versions."""
    try:
        st.dataframe(df, width="stretch", hide_index=True)
    except Exception:
        st.dataframe(df, use_container_width=True, hide_index=True)


def show_plot(figure):
    try:
        st.plotly_chart(figure, width="stretch")
    except Exception:
        st.plotly_chart(figure, use_container_width=True)


def fmt_score(value):
    return "N/A" if value is None or pd.isna(value) else f"{value:.1f}%"


def fmt_list(items):
    return ", ".join(items) if items else "—"


def flash(message):
    st.session_state["flash"] = message


def render_score_breakdown(details):
    """Explain a score: criteria, effective weights, evidence, warnings."""

    details = details or {}
    criteria = details.get("criteria_scores", {})
    weights = details.get("active_weights", {})
    reasons = details.get("not_provided", {})

    completeness = details.get("completeness")

    cols = st.columns(3)
    cols[0].metric(
        "Rubric completeness",
        fmt_score(completeness) if completeness is not None else "N/A",
        help="Share of the scoring rubric that could be evaluated for this "
             "candidate. It reflects data availability, not candidate quality."
    )
    cols[1].metric("Rubric version", details.get("rubric_version", "1.0"))
    cols[2].metric("Experience check", details.get("experience_status", "n/a"))

    rows = []

    for criterion, score in criteria.items():
        rows.append({
            "Criterion": CRITERIA_LABELS.get(criterion, criterion),
            "Score": "Not provided" if score is None else f"{score:.1f}%",
            "Effective weight": (
                f"{weights[criterion]:.1f}%" if criterion in weights else "—"
            ),
            "Note": reasons.get(criterion, "")
        })

    if rows:
        show_df(pd.DataFrame(rows))

    left, right = st.columns(2)

    with left:
        st.markdown("**Required skills matched**")
        st.write(fmt_list(details.get("matched_skills")))
        st.markdown("**Preferred skills matched**")
        st.write(fmt_list(details.get("matched_preferred_skills")))
        st.markdown("**Education requirements matched**")
        st.write(fmt_list(details.get("matched_education")))

    with right:
        st.markdown("**Required skills missing**")
        st.write(fmt_list(details.get("missing_skills")))
        st.markdown("**Preferred skills missing**")
        st.write(fmt_list(details.get("missing_preferred_skills")))
        st.markdown("**Certifications matched**")
        st.write(fmt_list(details.get("matched_certifications")))

    for warning in details.get("warnings", []):
        st.warning(warning)

    evidence = details.get("evidence", {})

    if any(evidence.values()):
        with st.expander("Evidence from the resume"):
            for skill, items in evidence.items():
                if not items:
                    continue
                st.markdown(f"**{skill}**")
                for item in items:
                    st.caption(f"{item['source']} — {item['excerpt']}")


def render_candidate_fields(candidate):
    """candidate: parsed Resume (object) for the just-screened view."""

    st.markdown("**Skills**")
    st.write(fmt_list(candidate.skills))
    st.markdown("**Education**")
    st.write(fmt_list(candidate.education))
    st.markdown("**Projects**")
    st.write(fmt_list(candidate.projects))
    st.markdown("**Certifications**")
    st.write(fmt_list(candidate.certifications))


def records_to_frame(records):

    df = pd.DataFrame(records)

    if df.empty:
        return df

    df["score"] = pd.to_numeric(df["score"], errors="coerce")
    df["review_status"] = df["review_status"].fillna("Pending")

    return df


def apply_filters(df, key_prefix):
    """Search + role + review-status filters shared by several tabs."""

    col1, col2, col3 = st.columns(3)

    search = col1.text_input("Search name or email", key=f"{key_prefix}_search")

    roles = sorted(df["job_role"].dropna().unique().tolist())
    role = col2.selectbox(
        "Job role", ["All roles"] + roles, key=f"{key_prefix}_role"
    )

    status = col3.selectbox(
        "Review status", ["All statuses"] + REVIEW_STATUSES,
        key=f"{key_prefix}_status"
    )

    filtered = df

    if search:
        hit = (
            filtered["name"].fillna("").str.contains(search, case=False, regex=False)
            | filtered["email"].fillna("").str.contains(search, case=False, regex=False)
        )
        filtered = filtered[hit]

    if role != "All roles":
        filtered = filtered[filtered["job_role"] == role]

    if status != "All statuses":
        filtered = filtered[filtered["review_status"] == status]

    return filtered


# --------------------------------------------------
# NAVIGATION
# --------------------------------------------------

PAGES = [
    "Dashboard", "Screen resumes", "Review decisions",
    "History & export", "Candidate profiles", "Analytics", "Settings",
]

PAGE_ICONS = {
    "Dashboard": ":material/dashboard:",
    "Screen resumes": ":material/upload_file:",
    "Review decisions": ":material/fact_check:",
    "History & export": ":material/history:",
    "Candidate profiles": ":material/groups:",
    "Analytics": ":material/analytics:",
    "Settings": ":material/settings:",
}


def go_to(page_name):
    """Button callback: jump to another page."""
    st.session_state["nav"] = page_name
    st.session_state["_page"] = page_name
    st.query_params["page"] = page_name


def remember_page():
    """Radio callback: remember the page the recruiter picked."""
    st.session_state["_page"] = st.session_state["nav"]
    st.query_params["page"] = st.session_state["nav"]


# Restore the page if the radio's own state was lost on a rerun
if "nav" not in st.session_state:
    wanted = st.session_state.get(
        "_page", st.query_params.get("page", "Dashboard")
    )
    st.session_state["nav"] = wanted if wanted in PAGES else "Dashboard"

with st.sidebar:

    st.markdown(brand(), unsafe_allow_html=True)
    st.markdown('<div class="menu-label">Menu</div>', unsafe_allow_html=True)

    page = st.radio(
        "Navigation", PAGES, key="nav",
        format_func=lambda name: f"{PAGE_ICONS[name]} {name}",
        label_visibility="collapsed",
        on_change=remember_page
    )
    st.session_state["_page"] = page

    st.markdown(
        '<div class="side-note"><b>Human decision required</b>'
        "Scores support your review. They never shortlist or reject "
        "a candidate on their own.</div>",
        unsafe_allow_html=True
    )

if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))


# --------------------------------------------------
# DASHBOARD (home)
# --------------------------------------------------

def render_dashboard():

    records = get_all_screening_results()
    df = records_to_frame(records)

    left, right1, right2 = st.columns([4.2, 1.7, 1.4])

    with left:
        page_header(
            "Dashboard",
            "Screen, review and track candidates with ease."
        )

    with right1:
        st.button(
            "＋ Screen resumes", type="primary",
            on_click=go_to, args=("Screen resumes",), key="dash_screen"
        )

    with right2:
        st.download_button(
            "Export report",
            data=to_csv_bytes(screening_report(records)),
            file_name="screening_report.csv", mime="text/csv",
            disabled=not records, key="dash_export"
        )

    total = len(df)
    counts = df["review_status"].value_counts() if total else {}
    shortlisted = int(counts.get("Shortlisted", 0)) if total else 0
    pending = int(counts.get("Pending", 0)) if total else 0
    rejected = int(counts.get("Rejected", 0)) if total else 0
    people = int(df["candidate_id"].nunique()) if total else 0
    average = df["score"].mean() if total else None

    def share(count):
        return f"{count / total * 100:.0f}% of screenings" if total else "No data yet"

    k1, k2, k3, k4 = st.columns(4)
    k1.markdown(kpi_card(
        "Total screenings", total,
        f"{people} candidates · avg score {fmt_score(average)}", featured=True
    ), unsafe_allow_html=True)
    k2.markdown(kpi_card("Shortlisted", shortlisted, share(shortlisted)),
                unsafe_allow_html=True)
    k3.markdown(kpi_card("Pending review", pending, "Waiting for your decision"),
                unsafe_allow_html=True)
    k4.markdown(kpi_card("Rejected", rejected, share(rejected)),
                unsafe_allow_html=True)

    st.write("")

    c1, c2, c3 = st.columns([2.1, 1.2, 1.3])

    with c1:
        with st.container(key="panel_activity"):
            st.markdown(panel_title("Screening activity, last 7 days"),
                        unsafe_allow_html=True)
            show_plot(weekly_activity_chart(df))

    with c2:
        with st.container(key="panel_pending"):
            st.markdown(panel_title("Pending reviews"), unsafe_allow_html=True)

            if pending:
                oldest = df[df["review_status"] == "Pending"].iloc[-1]
                st.markdown(
                    f'<div class="big-number">{pending}</div>'
                    f'<div class="row-sub" style="margin:6px 0 14px">'
                    f'Longest waiting: {esc(oldest["name"] or "Unknown")}, '
                    f'{esc(oldest["job_role"])}</div>',
                    unsafe_allow_html=True
                )
                st.button(
                    "Review now", type="primary", on_click=go_to,
                    args=("Review decisions",), key="dash_review_now"
                )
            else:
                st.markdown(
                    '<div class="empty">Nothing is waiting for a decision.</div>',
                    unsafe_allow_html=True
                )

    with c3:
        with st.container(key="panel_recent"):
            st.markdown(panel_title("Recent screenings"), unsafe_allow_html=True)

            if total:
                st.markdown("".join(
                    candidate_row(
                        row["name"],
                        f'{row["job_role"]} · {str(row["screened_at"])[:10]}',
                        status=row["review_status"]
                    )
                    for _, row in df.head(5).iterrows()
                ), unsafe_allow_html=True)
            else:
                st.markdown(
                    '<div class="empty">No screenings yet. Upload resumes to begin.</div>',
                    unsafe_allow_html=True
                )

    st.write("")

    d1, d2, d3 = st.columns([1.4, 1.1, 1.0])

    with d1:
        with st.container(key="panel_top"):
            st.markdown(panel_title("Top matches"), unsafe_allow_html=True)

            top = df.dropna(subset=["score"]).nlargest(4, "score") if total else df

            if len(top):
                st.markdown("".join(
                    candidate_row(
                        row["name"], row["job_role"],
                        status=row["review_status"],
                        score_text=fmt_score(row["score"])
                    )
                    for _, row in top.iterrows()
                ), unsafe_allow_html=True)
            else:
                st.markdown('<div class="empty">No scored candidates yet.</div>',
                            unsafe_allow_html=True)

    with d2:
        with st.container(key="panel_progress"):
            st.markdown(panel_title("Review progress"), unsafe_allow_html=True)
            show_plot(review_progress_gauge(shortlisted, rejected, pending))
            st.caption("Shortlisted and rejected = recruiter has decided. "
                       "Hatched = pending.")

    with d3:
        with st.container(key="panel_dark"):
            st.markdown(panel_title("Next step"), unsafe_allow_html=True)
            st.markdown(
                f"**{pending}** screening{'s' if pending != 1 else ''} "
                "waiting for your decision." if pending
                else "You are all caught up. Screen more resumes when ready."
            )
            if pending:
                st.button("Start reviewing", on_click=go_to,
                          args=("Review decisions",), key="dash_start_review")
            else:
                st.button("Screen resumes", on_click=go_to,
                          args=("Screen resumes",), key="dash_start_screen")


if page == "Dashboard":
    render_dashboard()


# --------------------------------------------------
# TAB 1: SCREEN RESUMES
# --------------------------------------------------

if page == "Screen resumes":

    page_header("Screen resumes", "Add a job description, upload resumes and get explainable match scores.")

    st.subheader("Job description")

    job_description = st.text_area(
        "Paste the complete job description",
        height=220,
        placeholder="Paste the complete job description here..."
    )

    candidate_type = st.selectbox(
        "Candidate pool (selects the scoring rubric)",
        ["fresher", "experienced"],
        help="Fresher: skills, projects, education, certifications. "
             "Experienced: adds years of experience."
    )

    st.subheader("Upload resumes")

    uploaded_files = st.file_uploader(
        "Candidate resumes (PDF or DOCX)",
        type=["pdf", "docx"],
        accept_multiple_files=True
    )

    allow_rescreen = st.checkbox(
        "Re-screen existing resumes against this job",
        help="By default an identical file that is already stored is skipped. "
             "Tick this to add a new screening result for it instead."
    )

    if st.button("Screen candidates", type="primary"):

        if not job_description.strip():
            st.error("Please enter a job description.")

        elif not uploaded_files:
            st.error("Please upload at least one resume.")

        else:
            try:
                with st.spinner("Analyzing job description..."):
                    job = extract_job_description(job_description)

                progress = st.progress(0.0)
                status_text = st.empty()

                def on_progress(done, total, name):
                    progress.progress(done / total if total else 1.0)
                    status_text.write(
                        f"Processing {name}..." if name else "Finished."
                    )

                outcomes = process_batch(
                    job, uploaded_files, candidate_type,
                    allow_rescreen=allow_rescreen,
                    progress_callback=on_progress
                )

                st.session_state["last_run"] = {
                    "job": job,
                    "candidate_type": candidate_type,
                    "outcomes": outcomes
                }

            except ParserError as error:
                st.error(str(error))

            except Exception as error:
                st.error(f"Screening failed: {error}")

    last_run = st.session_state.get("last_run")

    if last_run:

        job = last_run["job"]
        outcomes = last_run["outcomes"]

        st.divider()
        st.subheader(f"Results for: {job.role}")

        with st.expander("Requirements extracted from the job description"):
            st.write("**Required skills:**", fmt_list(job.required_skills))
            st.write("**Preferred skills:**", fmt_list(job.preferred_skills))
            st.write(
                "**Minimum experience:**",
                "Not specified" if job.minimum_experience is None
                else f"{job.minimum_experience} years"
            )
            st.write("**Education:**", fmt_list(job.education_requirements))
            st.write(
                "**Preferred certifications:**",
                fmt_list(job.preferred_certifications)
            )

        # per-file outcome table: nothing fails silently
        icon = {"success": "✅ Screened", "duplicate": "⚠️ Duplicate", "error": "❌ Error"}

        show_df(pd.DataFrame([
            {
                "File": item.filename,
                "Outcome": icon[item.outcome],
                "Details": item.message
            }
            for item in outcomes
        ]))

        successes = [item for item in outcomes if item.outcome == "success"]

        if successes:

            successes.sort(
                key=lambda item: (
                    item.result["score"] is not None,
                    item.result["score"] or 0
                ),
                reverse=True
            )

            ranking_rows = []

            for rank, item in enumerate(successes, start=1):
                details = item.result["details"]
                ranking_rows.append({
                    "Rank": rank,
                    "Name": item.candidate.name or "Unknown",
                    "Email": item.candidate.email,
                    "Score (%)": item.result["score"],
                    "Completeness (%)": details.get("completeness"),
                    "Required skills matched": fmt_list(details["matched_skills"]),
                    "Required skills missing": fmt_list(details["missing_skills"]),
                    "System status": item.result["status"],
                    "Review status": "Pending",
                    "File": item.filename
                })

            ranking_df = pd.DataFrame(ranking_rows)

            st.markdown("#### Ranking")
            show_df(ranking_df)

            st.download_button(
                "Download this ranking (CSV)",
                data=to_csv_bytes(ranking_df),
                file_name="candidate_screening_results.csv",
                mime="text/csv"
            )

            st.markdown("#### Candidate details")

            for rank, item in enumerate(successes, start=1):
                with st.expander(
                    f"{rank}. {item.candidate.name or 'Unknown'} "
                    f"— {fmt_score(item.result['score'])}"
                ):
                    c1, c2 = st.columns(2)
                    c1.write(f"**Email:** {item.candidate.email or 'Not provided'}")
                    c1.write(f"**Phone:** {item.candidate.phone or 'Not provided'}")
                    c2.write(
                        "**Experience:** "
                        + (
                            f"{item.candidate.total_experience_years} years"
                            if item.candidate.total_experience_years is not None
                            else "Not provided"
                        )
                    )
                    render_candidate_fields(item.candidate)
                    st.markdown("---")
                    render_score_breakdown(item.result["details"])

            st.info(
                "Record the shortlisting decision in the 'Review decisions' tab."
            )


# --------------------------------------------------
# TAB 2: REVIEW DECISIONS
# --------------------------------------------------

if page == "Review decisions":

    page_header("Review decisions", "Inspect the evidence, then record your own decision.")

    records = get_all_screening_results()

    if not records:
        st.info("No screening results yet. Screen resumes first.")

    else:
        df = records_to_frame(records)
        filtered = apply_filters(df, "review")

        st.caption(f"{len(filtered)} of {len(df)} results shown")

        if filtered.empty:
            st.info("No results match the filters.")

        else:
            show_df(filtered[[
                "id", "name", "email", "job_role", "score",
                "review_status", "screened_at"
            ]])

            ids = filtered["id"].tolist()
            labels = {
                int(row["id"]): (
                    f"#{row['id']} · {row['name'] or 'Unknown'} · "
                    f"{row['job_role']} · {fmt_score(row['score'])}"
                )
                for _, row in filtered.iterrows()
            }

            selected_id = int(st.selectbox(
                "Select a screening result",
                ids,
                format_func=lambda value: labels[int(value)],
                key="review_selected"
            ))

            row = filtered[filtered["id"] == selected_id].iloc[0]

            st.subheader(row["name"] or "Unknown candidate")

            c1, c2, c3 = st.columns(3)
            c1.metric("Match score", fmt_score(row["score"]))
            c2.metric("Job role", row["job_role"])
            c3.metric(
                "Experience",
                "Not provided" if pd.isna(row["experience"])
                else f"{row['experience']} years"
            )

            st.write(f"**Email:** {row['email'] or 'Not provided'}  |  "
                     f"**Phone:** {row['phone'] or 'Not provided'}")

            st.markdown("##### Recruiter decision")

            current = row["review_status"]
            new_status = st.selectbox(
                "Review status",
                REVIEW_STATUSES,
                index=REVIEW_STATUSES.index(current)
                if current in REVIEW_STATUSES else 0,
                key=f"status_{selected_id}"
            )

            note = st.text_input(
                "Note (optional, saved in the audit trail)",
                key=f"note_{selected_id}"
            )

            if st.button("Save decision", key=f"save_{selected_id}"):
                try:
                    if update_candidate_status(selected_id, new_status, note):
                        flash(f"Status for #{selected_id} set to {new_status}.")
                        st.rerun()
                    else:
                        st.error("Screening result not found.")
                except Exception as error:
                    st.error(f"Could not save: {error}")

            events = get_review_events(selected_id)

            if events:
                with st.expander(f"Decision history ({len(events)})"):
                    show_df(pd.DataFrame(events))

            st.markdown("##### Parsed profile")

            for field in ("skills", "education", "projects", "certifications"):
                values = safe_json_loads(row[field], [])
                st.markdown(f"**{field.title()}**")
                st.write(fmt_list(values) if isinstance(values, list) else str(values))

            st.markdown("##### Score breakdown")
            render_score_breakdown(safe_json_loads(row["details"], {}))


# --------------------------------------------------
# TAB 3: HISTORY & EXPORT
# --------------------------------------------------

if page == "History & export":

    page_header("History & export", "Every screening, with filters and downloadable reports.")

    records = get_all_screening_results()

    if not records:
        st.info("No screening history yet.")

    else:
        df = records_to_frame(records)

        st.markdown("#### Screenings by job and day")

        summary = df.assign(date=df["screened_at"].str[:10]) \
            .groupby(["date", "job_role", "candidate_type"], as_index=False) \
            .agg(candidates=("id", "count"), average_score=("score", "mean")) \
            .sort_values("date", ascending=False)
        summary["average_score"] = summary["average_score"].round(2)

        show_df(summary)

        st.markdown("#### All screening results")

        filtered = apply_filters(df, "history")

        report = screening_report(filtered.to_dict("records"))

        show_df(report)

        d1, d2, _ = st.columns([2, 2, 6])

        d1.download_button(
            "Download report (CSV)",
            data=to_csv_bytes(report),
            file_name="screening_report.csv",
            mime="text/csv",
            disabled=report.empty
        )

        d2.download_button(
            "Download report (Excel)",
            data=to_excel_bytes(report, "Screening Report") if not report.empty else b"",
            file_name="screening_report.xlsx",
            mime=EXCEL_MIME,
            disabled=report.empty
        )


# --------------------------------------------------
# TAB 4: CANDIDATE PROFILES
# --------------------------------------------------

if page == "Candidate profiles":

    page_header("Candidate profiles", "Parsed details and screening history for each candidate.")

    candidates = get_all_candidates()

    if not candidates:
        st.info("No candidates stored yet.")

    else:
        names = {c["id"]: c for c in candidates}

        candidate_id = st.selectbox(
            "Select a candidate",
            list(names.keys()),
            format_func=lambda value: (
                f"{names[value]['name'] or 'Unknown'} · ID {value}"
            ),
            key="profile_candidate"
        )

        profile = get_candidate_profile(candidate_id)

        if profile:
            history = profile["screening_history"]

            st.subheader(profile["name"] or "Unnamed candidate")

            c1, c2, c3 = st.columns(3)
            c1.metric(
                "Experience",
                "Not provided" if profile["experience"] is None
                else f"{profile['experience']} years"
            )
            c2.metric("Screenings", len(history))
            c3.metric(
                "Latest score",
                fmt_score(history[0]["score"]) if history else "N/A"
            )

            st.write(f"**Email:** {profile['email'] or 'Not available'}  |  "
                     f"**Phone:** {profile['phone'] or 'Not available'}")
            st.write(f"**Resume file:** {profile['resume_filename']}")

            # Offer the stored original, only from inside resume_storage
            stored = profile.get("resume_path")

            if stored and Path(stored).is_file():
                with open(stored, "rb") as file:
                    resume_data = file.read()

                st.download_button(
                    label="Download Resume",
                    data=resume_data,
                    file_name=Path(stored).name,
                    mime="application/octet-stream"
                )
            else:
                st.warning("Original resume file is unavailable.")


        if stored:
            try:
                storage_root = STORAGE_DIR.resolve()
                stored_path = Path(stored).resolve()
        
                # Prevent downloading files outside the resume storage directory.
                inside_storage = storage_root in stored_path.parents
        
                if inside_storage and stored_path.is_file():
                    st.download_button(
                        label="Download original resume",
                        data=stored_path.read_bytes(),
                        file_name=profile.get("resume_filename") or stored_path.name,
                        mime=(
                            "application/pdf"
                            if stored_path.suffix.lower() == ".pdf"
                            else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                        ),
                        key=f"dl_{candidate_id}"
                    )
                else:
                    st.warning(
                        "Original resume is unavailable. The file may have been "
                        "removed or its stored path may be invalid."
                    )
        
            except OSError as error:
                st.warning(f"Could not read the original resume: {error}")
        else:
            st.info("No original resume is linked to this candidate.") 
        
            for field in ("skills", "education", "projects", "certifications"):
                        values = safe_json_loads(profile[field], [])
                        st.markdown(f"**{field.title()}**")
                        st.write(fmt_list(values) if isinstance(values, list) else str(values))
        
                        st.markdown("**Screening history**")
        
            if history:
                        show_df(pd.DataFrame(history)[[
                            "job_role", "candidate_type", "score", "status",
                            "review_status", "screened_at"
                        ]])
            else:
                        st.info("No screening history available.")


# --------------------------------------------------
# TAB 5: DASHBOARD
# --------------------------------------------------

if page == "Analytics":

    page_header("Analytics", "Filter screenings and see how they are distributed.")

    records = get_all_screening_results()

    if not records:
        st.info("Screen resumes to see recruitment analytics.")

    else:
        df = records_to_frame(records)
        filtered = apply_filters(df, "dash")

        if filtered.empty:
            st.info("No results match the selected filters.")

        else:
            counts = filtered["review_status"].value_counts()
            mean_score = filtered["score"].mean()

            m1, m2, m3, m4, m5 = st.columns(5)
            m1.metric("Total screenings", len(filtered))
            m2.metric("Shortlisted", int(counts.get("Shortlisted", 0)))
            m3.metric("Pending", int(counts.get("Pending", 0)))
            m4.metric("Rejected", int(counts.get("Rejected", 0)))
            m5.metric("Average match score", fmt_score(mean_score))

            st.caption(
                "Match scores measure overlap with the stated job criteria. "
                "A higher score does not guarantee a better hire."
            )

            c1, c2 = st.columns(2)

            with c1:
                status_df = counts.rename_axis("Status").reset_index(name="Screenings")
                show_plot(px.pie(
                    status_df, names="Status", values="Screenings",
                    title="Review status", hole=0.45
                ))

            with c2:
                scored = filtered.dropna(subset=["score"])

                if scored.empty:
                    st.info("No score data available.")
                else:
                    show_plot(px.histogram(
                        scored, x="score", nbins=10,
                        title="Match score distribution",
                        labels={"score": "Match score (%)"}
                    ))

            role_df = (
                filtered["job_role"].fillna("Unknown")
                .value_counts().rename_axis("Job role")
                .reset_index(name="Screenings")
            )
            show_plot(px.bar(
                role_df, x="Job role", y="Screenings",
                title="Screenings by job role", text="Screenings"
            ))

            show_df(filtered[[
                "name", "email", "job_role", "score",
                "review_status", "screened_at"
            ]])


# --------------------------------------------------
# SETTINGS
# --------------------------------------------------

if page == "Settings":

    page_header("Settings", "System status and data management.")

    if api_key_configured():
        st.success("Active")
    else:
        st.error("GROQ_API_KEY is missing. Add it to the .env file and restart the app.")

    stats = database.get_database_statistics()
    s1, s2 = st.columns(2)
    s1.metric("Candidates stored", stats["total_candidates"])
    s2.metric("Screenings stored", stats["total_screenings"])

    
    st.subheader("Backup")

    if st.button("Create database backup"):
        try:
            path = database.backup_database()

            st.session_state["backup_path"] = str(path)

            st.success("Database backup created successfully.")

        except Exception as error:
            st.error(f"Backup failed: {error}")


        backup_path = st.session_state.get("backup_path")
        
        if backup_path:
            path = Path(backup_path)
        
            if path.is_file():
                st.download_button(
                    "Download database backup",
                    data=path.read_bytes(),
                    file_name=path.name,
                    mime="application/octet-stream",
                    key="download_database_backup"
                )
        
            st.subheader("Delete all records")
        
            st.caption(
                "A backup is created first. Stored resume files in "
                "'resume_storage' are not deleted."
            )
        
            confirm = st.text_input("Type DELETE to confirm", key="delete_confirm")
        
            if st.button("Delete everything", disabled=(confirm != "DELETE")):
                try:
                    backup = database.delete_all_records(create_backup=True)
                    flash(f"All records deleted. Backup: {Path(backup).name}")
                    st.rerun()
                except Exception as error:
                    st.error(f"Delete failed: {error}")


st.divider()
st.caption(
    "AI Resume Screening System | Scores support human review and must not "
    "be treated as automatic hiring decisions."
)
