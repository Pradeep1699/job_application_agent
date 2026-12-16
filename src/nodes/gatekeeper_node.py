from pathlib import Path
import yaml

from src.skills.matcher_skill import evaluate_job_match
from src.tools.tracker_db import log_application

CRITERIA_PATH = Path("config/user_criteria.yaml")


def load_criteria() -> dict:
    with open(CRITERIA_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def gatekeeper_node(state: dict) -> dict:
    job_id = state.get("job_id", "unknown")
    print(f"\n[GATEKEEPER] Evaluating [{job_id}] {state.get('title')} @ {state.get('company')} ({state.get('location')})")
    criteria = load_criteria()

    # 1. Deterministic Location Check
    job_location = (state.get("location") or "").lower()
    loc_match = any(loc.lower() in job_location for loc in criteria.get("locations", []))
    if not loc_match:
        reason = f"Location mismatch: {state.get('location')}"
        print(f"  -> SKIPPED_LOCATION: {reason}")
        updated = {**state, "status": "SKIPPED_LOCATION"}
        log_application(updated, "SKIPPED_LOCATION", reason)
        return updated

    # 2. Deterministic Experience Check
    user_exp = float(criteria["experience_years"])
    tol = float(criteria.get("experience_tolerance", 1.0))
    min_exp = float(state.get("min_exp", 0.0))
    max_exp = float(state.get("max_exp", 99.0))
    if not (min_exp - tol <= user_exp <= max_exp + tol):
        reason = f"Required {min_exp}-{max_exp} yrs vs {user_exp} yrs"
        print(f"  -> SKIPPED_EXPERIENCE: {reason}")
        updated = {**state, "status": "SKIPPED_EXPERIENCE"}
        log_application(updated, "SKIPPED_EXPERIENCE", reason)
        return updated

    # 3. LLM Role & Structured Match Score
    print("  -> Running LLM match evaluation...")
    result = evaluate_job_match(
        title=state["title"],
        jd_text=state["jd_text"],
        target_roles=criteria.get("target_roles", []),
    )
    print(f"  -> Match Score: {result.match_percentage}% | Aligned: {result.role_aligned} | Reason: {result.reasoning}")

    if not result.role_aligned:
        updated = {**state, "match_score": result.match_percentage, "status": "SKIPPED_ROLE"}
        log_application(updated, "SKIPPED_ROLE", result.reasoning)
        return updated

    min_score = int(criteria.get("min_jd_match_percent", 50))
    if result.match_percentage < min_score:
        updated = {**state, "match_score": result.match_percentage, "status": "SKIPPED_LOW_MATCH"}
        log_application(updated, "SKIPPED_LOW_MATCH", result.reasoning)
        return updated

    print("  -> ELIGIBLE: Passing to Tailor node")
    updated = {**state, "match_score": result.match_percentage, "status": "ELIGIBLE"}
    log_application(updated, "ELIGIBLE", result.reasoning)
    return updated
