import sys
import time
import traceback
from src.graph import JobState, auto_apply_app
from src.nodes.scout_node import discover_and_queue_jobs, load_unseen_jobs


def run_pipeline(scout: bool = False, dry_run: bool = True, headless: bool = False) -> None:
    jobs = discover_and_queue_jobs(max_per_role=5) if scout else load_unseen_jobs()
    if not jobs:
        print("[MAIN] No unseen jobs found in queue. Run with `--scout` or add entries to data/jobs_queue.json.")
        return

    print(f"[MAIN] Processing {len(jobs)} unseen job(s) | dry_run={dry_run} | headless={headless}")
    for i, job in enumerate(jobs):
        initial_state: JobState = {
            "job_id": str(job["job_id"]),
            "platform": str(job.get("platform", "unknown")),
            "title": str(job.get("title", "")),
            "company": str(job.get("company", "")),
            "location": str(job.get("location", "")),
            "min_exp": float(job.get("min_exp", 0.0)),
            "max_exp": float(job.get("max_exp", 10.0)),
            "jd_text": str(job.get("jd_text", "")),
            "apply_url": str(job.get("apply_url", "")),
            "match_score": 0,
            "tailored_pdf_path": None,
            "status": "NEW",
            "dry_run": dry_run,
            "headless": headless,
        }
        try:
            result = auto_apply_app.invoke(initial_state)
            print(f"[RESULT] [{result['job_id']}] {result['title']} @ {result['company']} -> {result['status']}")
        except Exception as exc:
            print(f"[ERROR] [{initial_state['job_id']}] crashed: {exc}\n{traceback.format_exc()}")

        if i < len(jobs) - 1:
            time.sleep(2)


if __name__ == "__main__":
    use_scout = "--scout" in sys.argv
    is_live = "--live" in sys.argv
    run_pipeline(scout=use_scout, dry_run=not is_live, headless=False)
