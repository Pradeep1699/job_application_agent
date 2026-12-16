import asyncio
import json
import sqlite3
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import streamlit as st
import yaml

from src.graph import JobState, auto_apply_app
from src.nodes.scout_node import discover_and_queue_jobs, load_unseen_jobs

if sys.platform.startswith("win"):
    try:
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    except Exception:
        pass

CRITERIA_PATH = Path("config/user_criteria.yaml")
PROFILE_PATH = Path("data/candidate_profile.json")
DB_PATH = Path("data/applications.db")

st.set_page_config(
    page_title="My Job Hunt Helper",
    page_icon="✨",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Initialize session state so notifications & completed results stay visible
st.session_state.setdefault("recent_completions", [])
st.session_state.setdefault("last_run_summary", None)
st.session_state.setdefault("show_completion_modal", False)

st.markdown(
    """
    <style>
    .hero-banner {
        background: linear-gradient(135deg, #1e293b 0%, #0f766e 100%);
        padding: 1.5rem 1.8rem;
        border-radius: 16px;
        color: #f8fafc;
        margin-bottom: 1.2rem;
    }
    .hero-banner h1 { margin: 0; font-size: 1.8rem; font-weight: 700; }
    .hero-banner p { margin: 0.4rem 0 0 0; color: #e2e8f0; font-size: 1rem; }
    .stage-card {
        padding: 0.9rem 1rem;
        border-radius: 14px;
        text-align: center;
        font-weight: 600;
        border: 1px solid #cbd5e1;
        background: #f8fafc;
        color: #475569;
    }
    .stage-active {
        background: linear-gradient(135deg, #0284c7, #0d9488);
        color: #ffffff;
        border-color: #0284c7;
        box-shadow: 0 6px 18px rgba(2, 132, 199, 0.25);
    }
    .stage-done {
        background: #ecfdf5;
        color: #065f46;
        border-color: #34d399;
    }
    .story-card {
        background: #ffffff;
        border: 1px solid #e2e8f0;
        border-left: 5px solid #0d9488;
        border-radius: 12px;
        padding: 0.95rem 1.15rem;
        margin-bottom: 0.75rem;
        color: #0f172a;
    }
    .story-card-skip {
        border-left-color: #f59e0b;
    }
    .story-title {
        font-weight: 700;
        font-size: 1.02rem;
        margin-bottom: 0.3rem;
        color: #0f172a;
    }
    .story-line {
        font-size: 0.93rem;
        color: #334155;
        margin: 0.18rem 0;
    }
    .complete-box {
        background: #ecfdf5;
        border: 1px solid #10b981;
        border-radius: 14px;
        padding: 1.1rem 1.3rem;
        color: #064e3b;
        margin-bottom: 1rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def human_status(status: str) -> str:
    mapping = {
        "DRY_RUN_READY": "Form checked & ready (safe preview mode)",
        "APPLIED": "Application submitted!",
        "FAILED_APPLY": "Couldn't finish the form automatically",
        "SKIPPED_LOCATION": "Skipped — outside your preferred cities",
        "SKIPPED_EXPERIENCE": "Skipped — experience requirement didn't quite fit",
        "SKIPPED_ROLE": "Skipped — role didn't match what you're looking for",
        "SKIPPED_LOW_MATCH": "Skipped — skill match was below your minimum goal",
        "ELIGIBLE": "Looks like a strong match!",
        "TAILORED": "Tailored resume created",
    }
    return mapping.get(status, status.replace("_", " ").title())


def run_in_worker(fn, *args, **kwargs):
    def _runner():
        if sys.platform.startswith("win"):
            try:
                loop = asyncio.WindowsProactorEventLoopPolicy().new_event_loop()
                asyncio.set_event_loop(loop)
            except Exception:
                pass
        return fn(*args, **kwargs)

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_runner).result()


def load_yaml_config() -> dict:
    if CRITERIA_PATH.exists():
        return yaml.safe_load(CRITERIA_PATH.read_text(encoding="utf-8")) or {}
    return {
        "target_roles": ["Software Engineer", "Full Stack Developer"],
        "locations": ["Bengaluru"],
        "experience_years": 2.5,
        "experience_tolerance": 1.0,
        "min_jd_match_percent": 70,
    }


def load_profile_config() -> dict:
    if PROFILE_PATH.exists():
        return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    return {}


def get_db_stats() -> tuple[int, int, int]:
    if not DB_PATH.exists():
        return 0, 0, 0
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    try:
        total = cur.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
        ready = cur.execute(
            "SELECT COUNT(*) FROM applications WHERE status IN ('DRY_RUN_READY', 'APPLIED')"
        ).fetchone()[0]
        skipped = cur.execute(
            "SELECT COUNT(*) FROM applications WHERE status LIKE 'SKIPPED%'"
        ).fetchone()[0]
        return total, ready, skipped
    except Exception:
        return 0, 0, 0
    finally:
        conn.close()


def render_stage_bar(placeholder, active_idx: int, completed_up_to: int = -1) -> None:
    stages = [
        ("Finding Jobs", "🔎"),
        ("Checking Fit", "🎯"),
        ("Customizing Resume", "✍️"),
        ("Filling Application", "📝"),
    ]
    with placeholder.container():
        cols = st.columns(4)
        for idx, (label, icon) in enumerate(stages):
            css_class = "stage-card"
            status_text = "Up next"
            if idx == active_idx:
                css_class += " stage-active"
                status_text = "Happening now..."
            elif idx <= completed_up_to:
                css_class += " stage-done"
                status_text = "Done"
            cols[idx].markdown(
                f'<div class="{css_class}">{icon} {label}<br><small>{status_text}</small></div>',
                unsafe_allow_html=True,
            )


@st.dialog("🎉 Run Completed — Summary")
def completion_modal(summary: dict) -> None:
    st.markdown(f"**Checked Roles:** {summary.get('total', 0)}")
    st.markdown(f"**Ready / Prepped:** {summary.get('ready', 0)}")
    st.markdown(f"**Filtered Out:** {summary.get('skipped', 0)}")
    st.caption(summary.get("note", "All finished items are saved in your tracker."))
    if st.button("Got it", type="primary", use_container_width=True):
        st.session_state["show_completion_modal"] = False
        st.rerun()


st.markdown(
    """
    <div class="hero-banner">
        <h1>✨ My Job Hunt Helper</h1>
        <p>Tell me what roles and cities you want, and I'll find openings, tailor your resume, and prep applications step by step.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# Show persistent completion banner & modal trigger if a run recently finished
if st.session_state.get("last_run_summary"):
    s = st.session_state["last_run_summary"]
    b_col1, b_col2 = st.columns([4, 1])
    with b_col1:
        st.markdown(
            f"""
            <div class="complete-box">
                <strong>🎉 Completed!</strong> Checked <strong>{s['total']}</strong> role(s) —
                <strong>{s['ready']}</strong> ready/prepped and <strong>{s['skipped']}</strong> filtered out.
            </div>
            """,
            unsafe_allow_html=True,
        )
    with b_col2:
        if st.button("📋 View Summary Popup", use_container_width=True):
            st.session_state["show_completion_modal"] = True

if st.session_state.get("show_completion_modal") and st.session_state.get("last_run_summary"):
    try:
        completion_modal(st.session_state["last_run_summary"])
    except Exception:
        st.info(f"Run complete: {st.session_state['last_run_summary']}")

total_apps, ready_apps, skipped_apps = get_db_stats()
m1, m2, m3 = st.columns(3)
m1.metric("Jobs Checked So Far", total_apps)
m2.metric("Applications Prepped / Sent", ready_apps)
m3.metric("Roles Filtered Out", skipped_apps)

st.divider()

# --- TOP SECTION: Friendly Preferences Form ---
st.subheader("🎯 What Kind of Roles Are You Looking For?")
cfg = load_yaml_config()
profile = load_profile_config()

with st.container(border=True):
    col1, col2, col3 = st.columns(3)

    with col1:
        roles_str = st.text_area(
            "Job Titles You Want (one per line)",
            value="\n".join(cfg.get("target_roles", ["Software Engineer", "Full Stack Developer"])),
            height=110,
        )
        locations_str = st.text_input(
            "Cities You Prefer (comma-separated)",
            value=", ".join(cfg.get("locations", ["Bengaluru"])),
        )

    with col2:
        exp_years = st.number_input(
            "Your Total Experience (Years)",
            min_value=0.0,
            max_value=30.0,
            value=float(cfg.get("experience_years", 2.5)),
            step=0.5,
        )
        exp_tol = st.number_input(
            "Wiggle Room on Experience (+/- Years)",
            min_value=0.0,
            max_value=5.0,
            value=float(cfg.get("experience_tolerance", 1.0)),
            step=0.5,
        )
        min_match = st.slider(
            "Minimum Skill Fit You Want (%)",
            min_value=30,
            max_value=95,
            value=int(cfg.get("min_jd_match_percent", 70)),
            step=5,
        )

    with col3:
        candidate_name = st.text_input(
            "Your Name on Applications",
            value=str(profile.get("full_name", profile.get("name", ""))),
        )
        max_per_role = st.number_input(
            "How Many Jobs to Check per Title",
            min_value=1,
            max_value=20,
            value=3,
            step=1,
        )
        use_scout = st.toggle("🌐 Search Naukri for fresh openings", value=True)
        dry_run = st.toggle("👀 Preview mode (fill form & pause before submitting)", value=True)

    btn_col1, btn_col2, _ = st.columns([1.2, 1.4, 3])
    save_cfg = btn_col1.button("💾 Save My Preferences", use_container_width=True)
    start_run = btn_col2.button("🚀 Start Helping Me", type="primary", use_container_width=True)

if save_cfg:
    updated_cfg = {
        **cfg,
        "target_roles": [r.strip() for r in roles_str.splitlines() if r.strip()],
        "locations": [l.strip() for l in locations_str.split(",") if l.strip()],
        "experience_years": float(exp_years),
        "experience_tolerance": float(exp_tol),
        "min_jd_match_percent": int(min_match),
    }
    CRITERIA_PATH.parent.mkdir(parents=True, exist_ok=True)
    CRITERIA_PATH.write_text(yaml.safe_dump(updated_cfg, sort_keys=False), encoding="utf-8")

    if candidate_name.strip():
        profile["full_name"] = candidate_name.strip()
        PROFILE_PATH.write_text(json.dumps(profile, indent=2), encoding="utf-8")
    st.toast("Your preferences are saved!", icon="✅")

st.divider()

# --- BOTTOM SECTION: Plain-Language Progress & Story Cards ---
st.subheader("📍 What's Happening Right Now")
stage_bar_placeholder = st.empty()
render_stage_bar(stage_bar_placeholder, active_idx=-1, completed_up_to=-1)

progress_bar = st.progress(0, text="Ready whenever you are — click 'Start Helping Me' above.")
status_banner = st.empty()
toast_banner = st.empty()

left_col, right_col = st.columns([1.35, 1])
with left_col:
    st.markdown("**Step-by-Step Update**")
    story_container = st.container()

with right_col:
    st.markdown("**Snapshot of the Application Screen**")
    screenshot_box = st.empty()

# Show any saved story cards from prior runs so history isn't wiped on UI interaction
if not start_run and st.session_state["recent_completions"]:
    with story_container:
        for past_html in st.session_state["recent_completions"][-6:]:
            st.markdown(past_html, unsafe_allow_html=True)

if start_run:
    active_cfg = {
        **cfg,
        "target_roles": [r.strip() for r in roles_str.splitlines() if r.strip()],
        "locations": [l.strip() for l in locations_str.split(",") if l.strip()],
        "experience_years": float(exp_years),
        "experience_tolerance": float(exp_tol),
        "min_jd_match_percent": int(min_match),
    }
    CRITERIA_PATH.write_text(yaml.safe_dump(active_cfg, sort_keys=False), encoding="utf-8")
    live_view_file = Path("output/live_view.png")
    if live_view_file.exists():
        try:
            live_view_file.unlink()
        except Exception:
            pass

    def refresh_live_peek(caption_text: str) -> None:
        if live_view_file.exists():
            try:
                screenshot_box.image(str(live_view_file), caption=caption_text, width=460)
            except Exception:
                pass

    batch_ready = 0
    batch_skipped = 0

    try:
        render_stage_bar(stage_bar_placeholder, active_idx=0, completed_up_to=-1)
        if use_scout:
            status_banner.info("🔎 **Step 1 of 4 — Finding Jobs:** Searching Naukri for fresh openings...")
            with ThreadPoolExecutor(max_workers=1) as scout_pool:
                future = scout_pool.submit(run_in_worker, discover_and_queue_jobs, int(max_per_role))
                while not future.done():
                    refresh_live_peek("Live browser peek while searching Naukri...")
                    time.sleep(1.5)
                jobs = future.result()
            refresh_live_peek("Latest job page spotted during search")
        else:
            status_banner.info("📋 **Step 1 of 4 — Finding Jobs:** Checking your saved list for roles you haven't reviewed yet...")
            jobs = load_unseen_jobs()

        if not jobs:
            render_stage_bar(stage_bar_placeholder, active_idx=-1, completed_up_to=0)
            progress_bar.progress(100, text="All caught up — no new roles found this time.")
            status_banner.warning(
                "No new roles were waiting right now. Try turning on **'Search Naukri for fresh openings'** or broadening your cities/titles."
            )
            st.toast("No new roles found right now.", icon="ℹ️")
        else:
            total = len(jobs)
            with story_container:
                st.info(f"Found **{total}** new role(s) to check for you. Working through them one by one...")

            for idx, job in enumerate(jobs):
                role_title = job.get("title", "Role")
                company_name = job.get("company", "Company")
                city_name = job.get("location", "")
                base_pct = int((idx / total) * 100)

                render_stage_bar(stage_bar_placeholder, active_idx=1, completed_up_to=0)
                progress_bar.progress(
                    min(base_pct + 5, 99),
                    text=f"Checking role {idx + 1} of {total}: {role_title} at {company_name}",
                )
                status_banner.info(f"🎯 **Step 2 of 4 — Checking Fit:** Seeing how well **{role_title}** at **{company_name}** matches you...")

                initial_state: JobState = {
                    "job_id": str(job["job_id"]),
                    "platform": str(job.get("platform", "naukri")),
                    "title": str(role_title),
                    "company": str(company_name),
                    "location": str(city_name),
                    "min_exp": float(job.get("min_exp", 0.0)),
                    "max_exp": float(job.get("max_exp", 10.0)),
                    "jd_text": str(job.get("jd_text", "")),
                    "apply_url": str(job.get("apply_url", "")),
                    "match_score": 0,
                    "tailored_pdf_path": None,
                    "status": "NEW",
                    "dry_run": dry_run,
                    "headless": False,
                }

                events = run_in_worker(lambda st_in: list(auto_apply_app.stream(st_in)), initial_state)
                final_state = dict(initial_state)

                lines: list[str] = []
                skipped = False
                job_done_label = ""

                for event in events:
                    for node_name, node_output in event.items():
                        final_state.update(node_output)
                        if node_name == "gatekeeper":
                            score = final_state.get("match_score", 0)
                            status = final_state.get("status", "")
                            if status == "ELIGIBLE":
                                lines.append(f"• **Fit check:** {score}% match — worth applying!")
                                render_stage_bar(stage_bar_placeholder, active_idx=2, completed_up_to=1)
                                progress_bar.progress(
                                    min(base_pct + 12, 99),
                                    text=f"Customizing resume for {role_title} at {company_name}...",
                                )
                                status_banner.info(
                                    f"✍️ **Step 3 of 4 — Customizing Resume:** Highlighting your most relevant experience for **{role_title}**..."
                                )
                            else:
                                skipped = True
                                batch_skipped += 1
                                job_done_label = human_status(status)
                                lines.append(f"• **Decision:** {job_done_label}")

                        elif node_name == "tailor":
                            lines.append("• **Resume:** Created a tailored resume PDF for this role.")
                            render_stage_bar(stage_bar_placeholder, active_idx=3, completed_up_to=2)
                            progress_bar.progress(
                                min(base_pct + 20, 99),
                                text=f"Preparing application for {role_title} at {company_name}...",
                            )
                            status_banner.info(
                                f"📝 **Step 4 of 4 — Filling Application:** Opening the job page and filling in your details for **{company_name}**..."
                            )

                        elif node_name == "apply":
                            status = final_state.get("status", "")
                            job_done_label = human_status(status)
                            lines.append(f"• **Application:** {job_done_label}")
                            if status in ("DRY_RUN_READY", "APPLIED"):
                                batch_ready += 1
                            out_folders = list(Path("output").glob(f"*{job['job_id']}*"))
                            if out_folders:
                                shot = out_folders[0] / "screenshot.png"
                                if shot.exists():
                                    screenshot_box.image(
                                        str(shot),
                                        caption=f"{role_title} — {company_name}",
                                        width=460,
                                    )

                card_cls = "story-card story-card-skip" if skipped else "story-card"
                loc_suffix = f" ({city_name})" if city_name else ""
                body_html = "".join(f'<div class="story-line">{line}</div>' for line in lines)
                card_html = (
                    f'<div class="{card_cls}"><div class="story-title">{role_title} at {company_name}{loc_suffix}</div>{body_html}</div>'
                )
                st.session_state["recent_completions"].append(card_html)

                with story_container:
                    st.markdown(card_html, unsafe_allow_html=True)

                # Toast + banner notification as each job completes
                st.toast(f"Finished {role_title} @ {company_name}: {job_done_label}", icon="✅")
                toast_banner.success(f"🔔 **Completed:** **{role_title}** at **{company_name}** — {job_done_label}")

                time.sleep(0.4)

            render_stage_bar(stage_bar_placeholder, active_idx=-1, completed_up_to=3)
            progress_bar.progress(100, text=f"All done! Checked {total} role(s) for you.")
            status_banner.success(f"🎉 **All caught up!** Reviewed {total} role(s) and updated your progress.")
            st.session_state["last_run_summary"] = {
                "total": total,
                "ready": batch_ready,
                "skipped": batch_skipped,
                "note": "Completed in preview mode" if dry_run else "Completed in live apply mode",
            }
            st.session_state["show_completion_modal"] = True
            st.toast(f"All {total} role(s) completed!", icon="🎉")
            st.rerun()

    except Exception as exc:
        tb = traceback.format_exc()
        status_banner.error("Something interrupted the run. Here are the details:")
        st.toast("Run hit an interruption — check details below.", icon="⚠️")
        with story_container:
            st.error(str(exc))
            st.caption(tb)
