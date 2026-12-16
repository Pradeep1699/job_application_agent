from pathlib import Path
from playwright.sync_api import sync_playwright

STATE_DIR = Path("data/browser_state")

URLS = {
    "linkedin": "https://www.linkedin.com/login",
    "naukri": "https://www.naukri.com/nlogin/login",
    "indeed": "https://secure.indeed.com/account/login",
}


def main() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(STATE_DIR),
            headless=False,
            viewport={"width": 1280, "height": 800},
        )
        page = context.pages[0] if context.pages else context.new_page()

        for name, url in URLS.items():
            try:
                if page.is_closed():
                    page = context.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
            except Exception as exc:
                print(f"Note on {name}: {exc}")
                print(f"You can manually type {url} in the browser address bar if needed.")

            input(f"Log in to {name} in the browser window, complete any 2FA, then press Enter here...")

        context.close()
    print(f"Saved persistent browser session to {STATE_DIR}")


if __name__ == "__main__":
    main()
