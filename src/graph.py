import json
import traceback
from pathlib import Path
from typing import Optional, TypedDict
from langgraph.graph import END, StateGraph

from src.nodes.gatekeeper_node import gatekeeper_node
from src.nodes.tailor_node import tailor_node
from src.tools.browser_applier import submit_application
from src.tools.tracker_db import log_application

PROFILE_PATH = Path("data/candidate_profile.json")


class JobState(TypedDict):
    job_id: str
    platform: str
    title: str
    company: str
    location: str
    min_exp: float
    max_exp: float
    jd_text: str
    apply_url: str
    match_score: int
    tailored_pdf_path: Optional[str]
    status: str
    dry_run: bool
    headless: bool


def apply_node(state: JobState) -> JobState:
    job_id = state.get("job_id", "unknown")
    dry_run = state.get("dry_run", True)
    headless = state.get("headless", False)
    print(f"[APPLY] Running browser applier for [{job_id}] (dry_run={dry_run}, headless={headless}) -> {state.get('apply_url')}")

    try:
        profile = json.loads(PROFILE_PATH.read_text(encoding="utf-8")) if PROFILE_PATH.exists() else {}
        res = submit_application(
            job_id=state["job_id"],
            company=state["company"],
            platform=state["platform"],
            apply_url=state["apply_url"],
            pdf_path=state.get("tailored_pdf_path"),
            jd_text=state["jd_text"],
            profile=profile,
            dry_run=dry_run,
            headless=headless,
        )

        if res.get("success"):
            new_status = "DRY_RUN_READY" if dry_run else "APPLIED"
            print(f"  -> {new_status}: {res.get('reason')} | Screenshot: {res.get('screenshot')}")
            updated: JobState = {**state, "status": new_status}
            log_application(updated, new_status, res.get("reason", ""))
            return updated

        print(f"  -> FAILED_APPLY: {res.get('reason')}")
        updated = {**state, "status": "FAILED_APPLY"}
        log_application(updated, "FAILED_APPLY", res.get("reason", "Application attempt failed"))
        return updated

    except Exception as exc:
        tb = traceback.format_exc()
        print(f"  -> EXCEPTION in apply_node for [{job_id}]:\n{tb}")
        updated = {**state, "status": "FAILED_APPLY"}
        log_application(updated, "FAILED_APPLY", f"{exc}\n{tb}")
        return updated


def route_after_gate(state: JobState) -> str:
    return "tailor" if state["status"] == "ELIGIBLE" else END


workflow = StateGraph(JobState)
workflow.add_node("gatekeeper", gatekeeper_node)
workflow.add_node("tailor", tailor_node)
workflow.add_node("apply", apply_node)

workflow.set_entry_point("gatekeeper")
workflow.add_conditional_edges("gatekeeper", route_after_gate, {"tailor": "tailor", END: END})
workflow.add_edge("tailor", "apply")
workflow.add_edge("apply", END)

auto_apply_app = workflow.compile()
