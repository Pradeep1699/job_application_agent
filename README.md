# Job Application Agent

A Python command-line tool that finds jobs on Naukri, checks them against your criteria with Google Gemini, creates a tailored resume PDF, and prepares or submits applications using a browser.

> **Use with care:** By default, the tool runs in dry-run mode: it can open application pages and fill forms, but does not click the final submit button. `--live` enables final submission. Review all generated resumes and form answers, and follow each job site's terms before use.

## Requirements

- Python 3.10 or later
- Git
- A Google Gemini API key
- Chromium (installed through Playwright below)
- Internet access
- A Naukri account for job discovery; browser login is optional for manually queued jobs and may be needed to apply

The project currently discovers jobs from Naukri. The browser automation also has application flows for LinkedIn and Indeed, but discovery for those sites is not implemented.

## Setup

Clone the repository and enter its folder:

```bash
git clone https://github.com/Pradeep1699/job_application_agent.git
cd job_application_agent
```

Create and activate a virtual environment.

**Windows PowerShell:**

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS/Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install the Python dependencies and Playwright's Chromium browser:

```bash
python -m pip install --upgrade pip
python -m pip install langgraph langchain-google-genai chromadb python-dotenv playwright PyYAML fpdf2
python -m playwright install chromium
```

Create a `.env` file in the project root and add your Gemini API key:

```dotenv
GEMINI_API_KEY=your_gemini_api_key
```

`GOOGLE_API_KEY` is also accepted. Keep the key private; do not commit `.env`.

## Prepare your candidate data

Before running the workflow, replace the example/personal data in these files with your own:

- `data/master_resume.md` — source resume text. Keep it in Markdown; its `##` headings are used to split content for resume search.
- `data/candidate_profile.json` — candidate details used to fill application fields. Keep valid JSON.
- `config/user_criteria.yaml` — target roles, locations, experience, and minimum match score.

The application sends resume/job information to Google's Gemini API for matching, resume tailoring, and (when applicable) form-answer generation. Do not use data you are not comfortable sending to that service.

Build the local resume search index after adding your resume and setting the API key:

```bash
python -m src.rag.indexer
```

To save a browser login session, run this optional step and sign in when the browser opens:

```bash
python scripts/login_browser.py
```

The browser profile is stored under `data/browser_state/`; keep it private and do not share or commit it.

## Run

Process jobs already in `data/jobs_queue.json` (dry run; does not perform the final submit):

```bash
python main.py
```

Discover jobs on Naukri using the first two configured target roles and first configured location, add them to the queue, and process unseen jobs in dry-run mode:

```bash
python main.py --scout
```

To enable final application submission, add `--live`:

```bash
python main.py --live
python main.py --scout --live
```

Use live mode only after reviewing the configuration, resume, candidate profile, and behavior on a dry run. The application opens a visible Chromium browser.

## Project data

- `data/jobs_queue.json` — queued jobs; you can add jobs manually using the same JSON structure as discovered jobs.
- `data/applications.db` — locally maintained SQLite application history.
- `data/chroma_db/` — local resume search index.
- `output/` — generated PDFs, screenshots, and form-answer files.
- `data/browser_state/` — persistent browser session and login data.

These files may contain personal information, credentials/session data, or application records. Keep them private and back up only what you intend to retain.
