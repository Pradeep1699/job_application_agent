import os
from pathlib import Path
from typing import Any
from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI

from src.rag.retriever import get_relevant_experience
from src.tools.pdf_generator import build_tailored_pdf
from src.tools.tracker_db import log_application

load_dotenv()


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


def tailor_node(state: dict) -> dict:
    job_id = state.get("job_id", "unknown")
    print(f"[TAILOR] Retrieving ChromaDB chunks & tailoring resume for [{job_id}]...")

    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError("Missing GEMINI_API_KEY in environment or .env")

    relevant_chunks = get_relevant_experience(state["jd_text"], top_k=5)
    print(f"  -> Retrieved {len(relevant_chunks)} resume chunk(s)")
    master_header = Path("data/master_resume.md").read_text(encoding="utf-8")[:1200]

    llm = ChatGoogleGenerativeAI(
        model="gemini-3.5-flash-lite",
        google_api_key=api_key,
    )

    prompt = (
        "Create a clean, ATS-ready Markdown resume tailored to the target job description.\n"
        "RULES:\n"
        "- Use ONLY factual skills, roles, companies, and metrics present in the candidate data below. Never invent experience.\n"
        "- Use `# Full Name` at the top and `## Section` headings (`## Summary`, `## Technical Skills`, `## Experience`, `## Projects`, `## Education`).\n"
        "- Reorder and emphasize bullets that match the JD keywords.\n\n"
        f"Target Job Title: {state['title']} at {state['company']}\n"
        f"Job Description:\n{state['jd_text'][:4000]}\n\n"
        f"Candidate Header & Summary:\n{master_header}\n\n"
        f"Retrieved Resume Sections:\n" + "\n\n".join(relevant_chunks)
    )

    tailored_md = _extract_text(llm.invoke(prompt).content)
    pdf_path = build_tailored_pdf(state["job_id"], state["company"], tailored_md)
    print(f"  -> Saved tailored PDF: {pdf_path}")

    updated = {**state, "tailored_pdf_path": pdf_path, "status": "TAILORED"}
    log_application(updated, "TAILORED", "Generated tailored resume PDF")
    return updated
