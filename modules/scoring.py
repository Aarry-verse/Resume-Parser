"""Deterministic, explainable job-matching score (rubric version 2.0).

The score is a decision-support indicator, NOT a hiring decision.
Only job-related criteria are used; name, email, phone and any personal
characteristic never enter the calculation.

Rubric
------
skills            required skills the candidate declares (skills list or
                  experience skills_used)
preferred_skills  preferred skills the candidate declares (small weight)
projects          required skills demonstrated in project / experience text
experience        years of experience vs. stated minimum (experienced only)
education         explicit education requirements
certifications    explicitly preferred certifications

A criterion that cannot be evaluated is None ("not provided"), not zero.
Its weight is redistributed over the remaining criteria, and `completeness`
reports how much of the rubric was actually evaluated.
"""

import re

RUBRIC_VERSION = "2.0"

WEIGHTS = {
    "fresher": {
        "skills": 35,
        "preferred_skills": 5,
        "projects": 30,
        "education": 20,
        "certifications": 10
    },
    "experienced": {
        "skills": 30,
        "preferred_skills": 5,
        "experience": 35,
        "projects": 15,
        "education": 10,
        "certifications": 5
    }
}

CRITERIA_LABELS = {
    "skills": "Required skills",
    "preferred_skills": "Preferred skills",
    "projects": "Projects / applied work",
    "experience": "Experience",
    "education": "Education",
    "certifications": "Certifications"
}

LOW_COMPLETENESS_THRESHOLD = 60


# --------------------------------------------------
# TEXT NORMALIZATION
# --------------------------------------------------

def normalize(text):
    """Normalize text for consistent matching."""

    if not text:
        return ""

    text = str(text).lower()
    text = re.sub(r"[^a-z0-9+#. ]", " ", text)
    text = re.sub(r"\s+", " ", text)

    return text.strip()


# variant -> canonical (all keys already normalized)
ALIASES = {
    "rest apis": "rest api",
    "restful api": "rest api",
    "restful apis": "rest api",
    "amazon web services": "aws",
    "google cloud": "gcp",
    "google cloud platform": "gcp",
    "structured query language": "sql",
    "js": "javascript",
    "ts": "typescript",
    "postgresql": "postgres",
    "nodejs": "node.js",
    "node js": "node.js",
    "reactjs": "react",
    "react js": "react",
    "react.js": "react",
    "k8s": "kubernetes",
    "ml": "machine learning",
    "nlp": "natural language processing",
    "mongo": "mongodb",
    "golang": "go",
    "sklearn": "scikit learn",
    "ms excel": "excel",
    "microsoft excel": "excel",
    "powerbi": "power bi",
    "html5": "html",
    "css3": "css",
    "cicd": "ci cd"
}

_VARIANTS = {}

for _variant, _canonical in ALIASES.items():
    _VARIANTS.setdefault(_canonical, set()).add(_variant)


def canonicalize_skill(text):
    """Normalize common technical skill variations."""

    text = normalize(text)

    return ALIASES.get(text, text)


def skill_variants(skill):
    canonical = canonicalize_skill(skill)

    return {canonical} | _VARIANTS.get(canonical, set())


def _boundary_pattern(term):
    return (
        r"(?<![A-Za-z0-9+#])"
        + re.escape(term)
        + r"(?![A-Za-z0-9+#])"
    )


def contains_term(normalized_text, term):
    """Whole-word match, so 'go' does not match 'google'."""

    term = normalize(term)

    if not term or not normalized_text:
        return False

    return re.search(_boundary_pattern(term), normalized_text) is not None


def _mentions(text, variants):
    normalized_text = normalize(text)

    return any(
        contains_term(normalized_text, variant)
        for variant in variants
    )


def _snippet(text, variants, width=70):
    text = str(text or "")

    for variant in sorted(variants, key=len, reverse=True):

        match = re.search(
            _boundary_pattern(variant),
            text,
            re.IGNORECASE
        )

        if match:
            start = max(match.start() - width, 0)
            end = min(match.end() + width, len(text))
            prefix = "..." if start > 0 else ""
            suffix = "..." if end < len(text) else ""

            return (
                prefix
                + " ".join(text[start:end].split())
                + suffix
            )

    return " ".join(text[:2 * width].split())


# --------------------------------------------------
# SKILL MATCHING
# --------------------------------------------------

def skill_match(job_skills, candidate_skills):
    """Exact (alias-aware) match. Returns (score|None, matched, missing)."""

    candidate_normalized = {
        canonicalize_skill(skill)
        for skill in candidate_skills
        if skill
    }

    matched = []
    missing = []

    for skill in job_skills:

        if canonicalize_skill(skill) in candidate_normalized:
            matched.append(skill)
        else:
            missing.append(skill)

    if not job_skills:
        return None, matched, missing

    return round(len(matched) / len(job_skills) * 100, 2), matched, missing


def collect_skill_evidence(skill, resume):
    """Where in the resume does this skill appear?

    Each item: {source, excerpt, supports} where `supports` lists the
    criteria it counts for: 'skills' (declared) and/or 'projects'
    (demonstrated in project / experience content).
    """

    variants = skill_variants(skill)
    canonical = canonicalize_skill(skill)
    evidence = []

    declared = {
        canonicalize_skill(item)
        for item in resume.skills
        if item
    }

    if canonical in declared:
        evidence.append({
            "source": "Skills list",
            "excerpt": skill,
            "supports": ["skills"]
        })

    for number, project in enumerate(resume.projects, start=1):

        if _mentions(project, variants):
            evidence.append({
                "source": f"Project {number}",
                "excerpt": _snippet(project, variants),
                "supports": ["projects"]
            })

    for experience in resume.experiences:

        label = (
            " at ".join(
                part for part in (experience.role, experience.company)
                if part
            )
            or "Experience"
        )

        listed = canonical in {
            canonicalize_skill(item)
            for item in experience.skills_used
            if item
        }

        described = _mentions(experience.description, variants)

        if listed or described:
            evidence.append({
                "source": f"Experience: {label}",
                "excerpt": (
                    _snippet(experience.description, variants)
                    if described else skill
                ),
                "supports": (
                    ["skills", "projects"] if listed else ["projects"]
                )
            })

    return evidence


def _supports(evidence, criterion):
    return any(criterion in item["supports"] for item in evidence)


# --------------------------------------------------
# EXPERIENCE MATCHING
# --------------------------------------------------

def experience_match(job, resume):

    required = job.minimum_experience
    actual = resume.total_experience_years

    if required is None:
        return None, "No minimum experience specified"

    if actual is None:
        return None, "Candidate experience is not available"

    if required <= 0:
        return 100.0, "No minimum experience required"

    score = min(actual / required, 1.0) * 100

    status = (
        "Requirement met"
        if actual >= required
        else "Requirement not met"
    )

    return round(score, 2), status


# --------------------------------------------------
# PROJECT MATCHING
# --------------------------------------------------

def _has_project_content(resume):
    return bool(resume.projects) or any(
        experience.description or experience.skills_used
        for experience in resume.experiences
    )


def project_match(job, resume):
    """Share of required skills demonstrated in projects / experience."""

    if not job.required_skills or not _has_project_content(resume):
        return None

    matched = [
        skill for skill in job.required_skills
        if _supports(collect_skill_evidence(skill, resume), "projects")
    ]

    return round(len(matched) / len(job.required_skills) * 100, 2)


# --------------------------------------------------
# EDUCATION MATCHING
# --------------------------------------------------

DEGREE_LEVELS = [
    (4, r"\bph\.?d\b|\bdoctorate\b|\bdoctoral\b"),
    (3, r"\bmaster|\bm\.?tech\b|\bm\.?sc\b|\bm\.e\b|\bmca\b|\bmba\b"
        r"|\bm\.s\b|\bms\b"),
    (2, r"\bbachelor|\bundergraduate\b|\bb\.?tech\b|\bb\.?sc\b|\bb\.e\b"
        r"|\bbca\b|\bb\.?com\b|\bb\.?a\b|\bb\.s\b|\bbs\b"),
    (1, r"\bdiploma\b")
]

EDUCATION_STOPWORDS = {
    "a", "an", "the", "in", "of", "or", "and", "s", "degree", "degrees",
    "related", "field", "fields", "equivalent", "relevant", "similar",
    "with", "from", "preferred", "required", "minimum", "years",
    "bachelor", "bachelors", "master", "masters", "phd", "doctorate",
    "diploma", "undergraduate", "graduate", "any", "discipline",
    "stream", "subject", "subjects"
}


def _degree_level(normalized_text):
    for level, pattern in DEGREE_LEVELS:
        if re.search(pattern, normalized_text):
            return level

    return 0


def _requirement_met(requirement, education_text, education_tokens):

    required_text = normalize(requirement)

    if not required_text:
        return False

    if contains_term(education_text, required_text):
        return True

    required_level = _degree_level(required_text)
    candidate_level = _degree_level(education_text)

    if required_level and candidate_level < required_level:
        return False

    alternatives = []

    for part in re.split(r"\bor\b|/|,|;", str(requirement).lower()):
        tokens = {
            token for token in normalize(part).split()
            if token not in EDUCATION_STOPWORDS
        }
        if tokens:
            alternatives.append(tokens)

    if not alternatives:
        # Level-only requirement, e.g. "Bachelor's degree"
        return bool(required_level) and candidate_level >= required_level

    return any(tokens <= education_tokens for tokens in alternatives)


def education_match(job, resume):

    requirements = job.education_requirements

    if not requirements:
        return None, []

    if not resume.education:
        return None, []

    education_text = normalize(" ".join(resume.education))
    education_tokens = set(education_text.split())

    matched = [
        requirement
        for requirement in requirements
        if _requirement_met(requirement, education_text, education_tokens)
    ]

    return round(len(matched) / len(requirements) * 100, 2), matched


# --------------------------------------------------
# CERTIFICATION MATCHING
# --------------------------------------------------

def certification_match(job, resume):

    requirements = getattr(job, "preferred_certifications", []) or []

    if not requirements:
        return None, []

    candidate_certs = [
        normalize(cert) for cert in resume.certifications if cert
    ]

    matched = []

    for requirement in requirements:

        wanted = normalize(requirement)

        if wanted and any(
            wanted in cert or cert in wanted
            for cert in candidate_certs
        ):
            matched.append(requirement)

    return round(len(matched) / len(requirements) * 100, 2), matched


# --------------------------------------------------
# FINAL SCORE CALCULATION
# --------------------------------------------------

def calculate_score(job, resume, candidate_type):

    if candidate_type not in WEIGHTS:
        raise ValueError(
            "candidate_type must be fresher or experienced"
        )

    weights = WEIGHTS[candidate_type]
    required = list(job.required_skills)
    preferred = list(getattr(job, "preferred_skills", []) or [])

    scores = {}
    reasons = {}
    warnings = []

    # --- Required skills (declared) and evidence -----------------------
    evidence = {
        skill: collect_skill_evidence(skill, resume)
        for skill in required + preferred
    }

    matched_skills = [
        s for s in required if _supports(evidence[s], "skills")
    ]
    missing_skills = [s for s in required if s not in matched_skills]

    if required:
        scores["skills"] = round(
            len(matched_skills) / len(required) * 100, 2
        )
    else:
        scores["skills"] = None
        reasons["skills"] = "Job description lists no required skills"

    # --- Preferred skills ----------------------------------------------
    matched_preferred = [
        s for s in preferred if _supports(evidence[s], "skills")
    ]
    missing_preferred = [s for s in preferred if s not in matched_preferred]

    if preferred:
        scores["preferred_skills"] = round(
            len(matched_preferred) / len(preferred) * 100, 2
        )
    else:
        scores["preferred_skills"] = None
        reasons["preferred_skills"] = "Job description lists no preferred skills"

    # --- Experience (experienced pool only) ----------------------------
    details = {}

    if candidate_type == "experienced":
        exp_score, exp_status = experience_match(job, resume)
        scores["experience"] = exp_score
        details["experience_status"] = exp_status

        if exp_score is None:
            reasons["experience"] = exp_status

    # --- Projects ------------------------------------------------------
    scores["projects"] = project_match(job, resume)

    if scores["projects"] is None:
        reasons["projects"] = (
            "Job description lists no required skills"
            if not required
            else "No projects or experience details found in the resume"
        )

    # --- Education -----------------------------------------------------
    edu_score, matched_education = education_match(job, resume)
    scores["education"] = edu_score

    if edu_score is None:
        reasons["education"] = (
            "Job description states no education requirement"
            if not job.education_requirements
            else "No education details found in the resume"
        )

    # --- Certifications ------------------------------------------------
    cert_score, matched_certifications = certification_match(job, resume)
    scores["certifications"] = cert_score

    if cert_score is None:
        reasons["certifications"] = (
            "Job description names no preferred certifications"
        )

    # --- Combine -------------------------------------------------------
    active = {
        criterion: score
        for criterion, score in scores.items()
        if score is not None
    }

    total_weight = sum(weights.values())
    active_weight = sum(weights[criterion] for criterion in active)
    completeness = round(active_weight / total_weight * 100, 2)

    if missing_skills:
        warnings.append(
            "Missing required skills: " + ", ".join(missing_skills)
        )

    for criterion, reason in reasons.items():
        if criterion in ("skills", "experience", "projects", "education"):
            warnings.append(
                f"{CRITERIA_LABELS[criterion]} not scored: {reason}"
            )

    details.update({
        "rubric_version": RUBRIC_VERSION,
        "candidate_type": candidate_type,
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "matched_preferred_skills": matched_preferred,
        "missing_preferred_skills": missing_preferred,
        "matched_education": matched_education,
        "matched_certifications": matched_certifications,
        "evidence": evidence,
        "criteria_scores": scores,
        "not_provided": reasons,
        "completeness": completeness,
        "warnings": warnings
    })

    if active_weight == 0:

        details["active_weights"] = {}

        return {
            "score": None,
            "details": details,
            "criteria_scores": scores,
            "status": "Insufficient matching information"
        }

    final_score = sum(
        score * weights[criterion]
        for criterion, score in active.items()
    ) / active_weight

    details["active_weights"] = {
        criterion: round(weights[criterion] / active_weight * 100, 2)
        for criterion in active
    }

    if completeness < LOW_COMPLETENESS_THRESHOLD:
        status = "Ready for HR review (partial data)"
        warnings.append(
            f"Score is based on only {completeness:.0f}% of the rubric. "
            "Review the resume directly."
        )
    else:
        status = "Ready for HR review"

    return {
        "score": round(final_score, 2),
        "details": details,
        "criteria_scores": scores,
        "status": status
    }


# --------------------------------------------------
# RANK CANDIDATES
# --------------------------------------------------

def rank_candidates(job, candidates, candidate_type):

    results = []

    for resume in candidates:

        result = calculate_score(job, resume, candidate_type)

        results.append({
            "name": resume.name or "Unknown",
            "email": resume.email,
            "score": result["score"],
            "details": result["details"],
            "status": result["status"]
        })

    results.sort(
        key=lambda item: (
            item["score"] is not None,
            item["score"] or 0
        ),
        reverse=True
    )

    return results
