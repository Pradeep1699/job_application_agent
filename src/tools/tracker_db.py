import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

DB_PATH = Path("data/applications.db")


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS applications (
                job_id TEXT PRIMARY KEY,
                platform TEXT NOT NULL,
                title TEXT NOT NULL,
                company TEXT NOT NULL,
                location TEXT,
                apply_url TEXT,
                match_score INTEGER,
                status TEXT NOT NULL,
                tailored_pdf_path TEXT,
                notes TEXT,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def job_exists(job_id: str, db_path: Path = DB_PATH) -> bool:
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT 1 FROM applications WHERE job_id = ? LIMIT 1",
            (job_id,),
        ).fetchone()
        return row is not None


def log_application(
    job: dict[str, Any],
    status: str,
    notes: Optional[str] = None,
    db_path: Path = DB_PATH,
) -> None:
    init_db(db_path)
    now_iso = datetime.now(timezone.utc).isoformat()
    notes_str = json.dumps(notes) if isinstance(notes, (dict, list)) else notes

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO applications (
                job_id, platform, title, company, location, apply_url,
                match_score, status, tailored_pdf_path, notes, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                platform = excluded.platform,
                title = excluded.title,
                company = excluded.company,
                location = excluded.location,
                apply_url = excluded.apply_url,
                match_score = COALESCE(excluded.match_score, applications.match_score),
                status = excluded.status,
                tailored_pdf_path = COALESCE(excluded.tailored_pdf_path, applications.tailored_pdf_path),
                notes = COALESCE(excluded.notes, applications.notes),
                updated_at = excluded.updated_at
            """,
            (
                str(job["job_id"]),
                str(job.get("platform", "unknown")),
                str(job.get("title", "")),
                str(job.get("company", "")),
                job.get("location"),
                job.get("apply_url"),
                job.get("match_score"),
                status,
                job.get("tailored_pdf_path"),
                notes_str,
                now_iso,
            ),
        )
        conn.commit()
