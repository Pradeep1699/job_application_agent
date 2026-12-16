import json
import re
import time
from pathlib import Path
from typing import Any
import yaml
from playwright.sync_api import Page, sync_playwright

from src.tools.tracker_db import job_exists

JOBS_QUEUE_PATH = Path("data/jobs_queue.json")
CRITERIA_PATH = Path("config/user_criteria.yaml")
STATE_DIR = Path("data/browser_state")
LIVE_VIEW_PATH = Path("output/live_view.png")


def _save_live_view(page: Page) -> None:
    try:
        LIVE_VIEW_PATH.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(LIVE_VIEW_PATH), full_page=False, timeout=3000)
    except Exception:
        pass


def _parse_exp_range(text: str) -> tuple[float, float]:
    match = re.search(r"(\d+(?:\.\d+)?)\s*[-–to]+\s*(\d+(?:\.\d+)?)\s*(?:yrs?|years?)", text, re.I)
    if match:
        return float(match.group(1)), float(match.group(2))
    single = re.search(r"(\d+(?:\.\d+)?)\+?\s*(?:yrs?|years?)", text, re.I)
    if single:
        val = float(single.group(1))
        return val, val + 3.0
    return 0.0, 10.0


def scrape_naukri_jobs(role: str, location: str, max_jobs: int = 10) -> list[dict[str, Any]]:
    """Scrapes live job cards from Naukri using the persistent Chromium session."""
    role_slug = re.sub(r"[^a-z0-9]+", "-", role.lower()).strip("-")
    loc_slug = re.sub(r"[^a-z0-9]+", "-", location.lower()).strip("-")
    search_url = f"https://www.naukri.com/{role_slug}-jobs-in-{loc_slug}"

    print(f"[SCOUT] Searching Naukri: {search_url}")
    scraped: list[dict[str, Any]] = []
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(STATE_DIR),
            headless=False,
            viewport={"width": 1280, "height": 850},
        )
        page = context.pages[0] if context.pages else context.new_page()
        try:
            page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(3500)
            _save_live_view(page)

            cards = page.locator("div.srp-jobtuple-wrapper, article.jobTuple").all()
            print(f"  -> Found {len(cards)} job card(s) on search page")

            for card in cards[:max_jobs]:
                try:
                    title_el = card.locator("a.title").first
                    if title_el.count() == 0:
                        continue
                    title = title_el.inner_text().strip()
                    href = title_el.get_attribute("href") or ""
                    if not href.startswith("http"):
                        href = f"https://www.naukri.com{href}"

                    job_id_match = re.search(r"(\d{8,})", href)
                    job_id = f"naukri-{job_id_match.group(1)}" if job_id_match else f"naukri-{abs(hash(href))}"
                    if job_exists(job_id):
                        continue

                    company_el = card.locator("a.comp-name, span.comp-name").first
                    company = company_el.inner_text().strip() if company_el.count() > 0 else "Unknown"

                    loc_el = card.locator("span.locWdth, span.location").first
                    job_loc = loc_el.inner_text().strip() if loc_el.count() > 0 else location

                    exp_el = card.locator("span.expwdth, span.experience").first
                    exp_text = exp_el.inner_text().strip() if exp_el.count() > 0 else ""
                    min_exp, max_exp = _parse_exp_range(exp_text)

                    detail_page = context.new_page()
                    detail_page.goto(href, wait_until="domcontentloaded", timeout=25000)
                    detail_page.wait_for_timeout(2000)
                    _save_live_view(detail_page)

                    jd_el = detail_page.locator("section.styles_job-desc-container__txpYf, div.job-desc").first
                    jd_text = jd_el.inner_text().strip() if jd_el.count() > 0 else title
                    detail_page.close()

                    scraped.append(
                        {
                            "job_id": job_id,
                            "platform": "naukri",
                            "title": title,
                            "company": company,
                            "location": job_loc,
                            "min_exp": min_exp,
                            "max_exp": max_exp,
                            "jd_text": jd_text[:5000],
                            "apply_url": href,
                        }
                    )
                    print(f"  -> Queued [{job_id}] {title} @ {company} ({job_loc})")
                    time.sleep(1.5)
                except Exception as card_exc:
                    print(f"  [WARN] Skipped card due to parse error: {card_exc}")
        finally:
            context.close()

    return scraped


def discover_and_queue_jobs(max_per_role: int = 5) -> list[dict[str, Any]]:
    criteria = yaml.safe_load(CRITERIA_PATH.read_text(encoding="utf-8"))
    roles = criteria.get("target_roles", ["Software Engineer"])[:2]
    locations = criteria.get("locations", ["Bengaluru"])[:1]

    existing: list[dict[str, Any]] = []
    if JOBS_QUEUE_PATH.exists():
        loaded = json.loads(JOBS_QUEUE_PATH.read_text(encoding="utf-8"))
        if isinstance(loaded, list):
            existing = loaded

    seen_ids = {str(j["job_id"]) for j in existing if "job_id" in j}
    for role in roles:
        for loc in locations:
            new_jobs = scrape_naukri_jobs(role, loc, max_jobs=max_per_role)
            for j in new_jobs:
                if j["job_id"] not in seen_ids:
                    existing.append(j)
                    seen_ids.add(j["job_id"])

    JOBS_QUEUE_PATH.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    return load_unseen_jobs()


def load_unseen_jobs(queue_path: Path = JOBS_QUEUE_PATH) -> list[dict[str, Any]]:
    if not queue_path.exists():
        return []
    data = json.loads(queue_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        return []
    return [job for job in data if job.get("job_id") and not job_exists(str(job["job_id"]))]
