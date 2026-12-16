import json
import os
import random
import shutil
import re
import time
from pathlib import Path
from typing import Any
from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from playwright.sync_api import Page, sync_playwright

load_dotenv()

STATE_DIR = Path("data/browser_state")


def _safe_slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", text).strip("_")[:40] or "company"


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
            elif hasattr(item, "text"):
                parts.append(str(item.text))
        return "\n".join(parts)
    return str(content or "")


def _collect_form_fields(page: Page) -> list[dict[str, Any]]:
    fields = page.evaluate(
        """() => {
            const out = [];
            const elements = document.querySelectorAll('input:not([type="hidden"]):not([type="file"]):not([type="submit"]):not([type="button"]):not([type="search"]), textarea, select');
            elements.forEach((el, idx) => {
                const rect = el.getBoundingClientRect();
                const style = window.getComputedStyle(el);
                if (rect.width === 0 || rect.height === 0 || el.disabled || el.readOnly) return;
                if (style.visibility === 'hidden' || style.display === 'none') return;

                const cls = (el.className || '').toString();
                const id = (el.id || '').toString();
                if (id === 'experienceDD' || cls.includes('suggestor-input') || cls.includes('ddInput')) {
                    return;
                }

                let label = '';
                if (el.id) {
                    const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
                    if (lbl) label = lbl.innerText.trim();
                }
                if (!label) {
                    const parentLbl = el.closest('label');
                    if (parentLbl) label = parentLbl.innerText.trim();
                }
                if (!label) {
                    label = el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.name || '';
                }
                label = label.replace(/\\s+/g, ' ').trim();
                if (!label) return;

                const tag = el.tagName.toLowerCase();
                const type = (el.getAttribute('type') || tag).toLowerCase();
                let options = [];
                if (tag === 'select') {
                    options = Array.from(el.options).map(o => o.text.trim()).filter(Boolean);
                }

                el.setAttribute('data-agent-field-idx', String(idx));
                out.push({
                    idx: String(idx),
                    label,
                    tag,
                    type,
                    options: options.slice(0, 20),
                    current_value: el.value || ''
                });
            });
            return out.slice(0, 30);
        }"""
    )
    return list(fields) if isinstance(fields, list) else []

def _generate_field_values(
    fields: list[dict[str, Any]],
    profile: dict[str, Any],
    jd_text: str,
) -> dict[str, str]:
    if not fields:
        return {}
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        return {}

    llm = ChatGoogleGenerativeAI(model="gemini-3.5-flash-lite", google_api_key=api_key)
    prompt = (
        "You are filling out a job application form on behalf of the candidate.\n"
        "Using ONLY the Candidate Profile and Job Description below, return a JSON object mapping each field's `idx` to the exact value to fill.\n"
        "Rules:\n"
        "- For `select` fields, pick the closest matching string from `options`.\n"
        "- For numeric fields (experience, CTC, notice period), provide plain numbers unless options specify units.\n"
        "- If a field already has an accurate `current_value`, keep it or omit it.\n"
        "- Return ONLY valid JSON.\n\n"
        f"Candidate Profile:\n{json.dumps(profile, indent=2)}\n\n"
        f"Job Description:\n{jd_text[:2500]}\n\n"
        f"Form Fields:\n{json.dumps(fields, indent=2)}"
    )
    raw = _extract_text(llm.invoke(prompt).content).strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return {str(k): str(v) for k, v in parsed.items() if v is not None}
    except json.JSONDecodeError:
        pass
    return {}

def _fill_form_fields(page: Page, fields: list[dict[str, Any]], values_by_idx: dict[str, str]) -> dict[str, str]:
    filled_summary: dict[str, str] = {}
    for field in fields:
        idx = field["idx"]
        val = values_by_idx.get(idx, "").strip()
        if not val:
            continue

        locator = page.locator(f'[data-agent-field-idx="{idx}"]').first
        if locator.count() == 0:
            continue

        try:
            if not locator.is_visible() or not locator.is_editable():
                continue
            tag = field["tag"]
            ftype = field["type"]
            if tag == "select":
                locator.select_option(label=val, timeout=4000)
            elif ftype in ("checkbox", "radio"):
                if val.lower() in ("true", "yes", "1", "checked"):
                    locator.check(timeout=4000)
            else:
                locator.fill(val, timeout=4000)
            filled_summary[field["label"]] = val
        except Exception as exc:
            print(f"    [WARN] Skipped '{field['label']}': {exc}")
    return filled_summary


def _click_apply_trigger(page: Page, platform: str) -> bool:
    selectors_by_platform = {
        "linkedin": [
            "button.jobs-apply-button",
            "button:has-text('Easy Apply')",
        ],
        "naukri": [
            "#apply-button",
            "button:has-text('Apply')",
        ],
        "indeed": [
            "#indeedApplyButton",
            "button:has-text('Apply now')",
        ],
    }
    selectors = selectors_by_platform.get(platform.lower(), ["button:has-text('Apply')"])
    for sel in selectors:
        btn = page.locator(sel).first
        if btn.count() > 0 and btn.is_visible():
            print(f"  -> Clicking initial apply button ({sel})")
            btn.click()
            page.wait_for_timeout(2000)
            return True
    return False


def submit_application(
    job_id: str,
    company: str,
    platform: str,
    apply_url: str,
    pdf_path: str | None,
    jd_text: str,
    profile: dict[str, Any],
    dry_run: bool = True,
    headless: bool = False,
) -> dict[str, Any]:
    out_dir = Path("output") / f"{_safe_slug(job_id)}_{_safe_slug(company)}"
    out_dir.mkdir(parents=True, exist_ok=True)
    screenshot_path = out_dir / "screenshot.png"
    answers_path = out_dir / "form_answers.json"

    if not apply_url or not apply_url.startswith(("http://", "https://")):
        return {"success": False, "reason": "Invalid or missing apply_url", "screenshot": None}

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    time.sleep(random.uniform(2, 4) if dry_run else random.uniform(10, 20))

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(STATE_DIR),
            headless=headless,
            viewport={"width": 1280, "height": 850},
        )
        page = context.pages[0] if context.pages else context.new_page()
        try:
            page.goto(apply_url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2500)

            _click_apply_trigger(page, platform)

            all_filled: dict[str, str] = {}
            # Loop up to 4 modal steps (e.g., LinkedIn Easy Apply Next -> Next -> Review)
            for step in range(4):
                if pdf_path and Path(pdf_path).exists():
                    file_inputs = page.locator('input[type="file"]')
                    if file_inputs.count() > 0:
                        file_inputs.first.set_input_files(str(Path(pdf_path).resolve()))
                        print(f"  -> Attached tailored PDF on step {step + 1}")
                        page.wait_for_timeout(1000)

                fields = _collect_form_fields(page)
                if fields:
                    values = _generate_field_values(fields, profile, jd_text)
                    filled = _fill_form_fields(page, fields, values)
                    all_filled.update(filled)
                    print(f"  -> Filled {len(filled)} field(s) on step {step + 1}")

                next_btn = page.locator(
                    "button:has-text('Next'), button:has-text('Continue'), button:has-text('Review')"
                ).first
                if next_btn.count() > 0 and next_btn.is_visible():
                    print("  -> Advancing to next form step...")
                    next_btn.click()
                    page.wait_for_timeout(1500)
                else:
                    break

            answers_path.write_text(json.dumps(all_filled, indent=2), encoding="utf-8")
            page.screenshot(path=str(screenshot_path), full_page=False)
            shutil.copyfile(screenshot_path, Path("output/live_view.png"))

            if dry_run:
                context.close()
                return {
                    "success": True,
                    "reason": f"Dry-run filled {len(all_filled)} field(s) and saved pre-submit screenshot",
                    "screenshot": str(screenshot_path),
                }

            submit_btn = page.locator(
                "button:has-text('Submit application'), button:has-text('Submit'), button[type='submit']"
            ).first
            if submit_btn.count() > 0 and submit_btn.is_visible():
                print("  -> Clicking final Submit button...")
                submit_btn.click()
                page.wait_for_timeout(3000)
                page.screenshot(path=str(screenshot_path), full_page=False)
                shutil.copyfile(screenshot_path, Path("output/live_view.png"))
                context.close()
                return {
                    "success": True,
                    "reason": f"Submitted application ({len(all_filled)} field(s) filled)",
                    "screenshot": str(screenshot_path),
                }

            context.close()
            return {
                "success": False,
                "reason": "Final Submit button not found (likely external ATS redirect or login required)",
                "screenshot": str(screenshot_path),
            }
        except Exception as exc:
            try:
                page.screenshot(path=str(screenshot_path), full_page=False)
                shutil.copyfile(screenshot_path, Path("output/live_view.png"))
            except Exception:
                pass
            context.close()
            raise exc
