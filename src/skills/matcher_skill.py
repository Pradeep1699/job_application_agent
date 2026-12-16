import os
from pathlib import Path
from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

load_dotenv()


class MatchEvaluation(BaseModel):
    role_aligned: bool = Field(description="True if the JD matches one of the target roles")
    match_percentage: int = Field(ge=0, le=100, description="0 to 100 skill and role alignment score")
    missing_skills: list[str] = Field(default_factory=list)
    reasoning: str


def evaluate_job_match(
    title: str,
    jd_text: str,
    target_roles: list[str],
    resume_path: Path = Path("data/master_resume.md"),
    model_name: str = "gemini-3.5-flash-lite",
) -> MatchEvaluation:
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError("Missing GEMINI_API_KEY in environment or .env")

    resume_summary = resume_path.read_text(encoding="utf-8")[:5000]
    llm = ChatGoogleGenerativeAI(model=model_name, temperature=0.1, google_api_key=api_key)
    evaluator = llm.with_structured_output(MatchEvaluation)

    prompt = (
        "Evaluate candidate fit against the Job Description strictly using facts in the resume.\n"
        f"Target Roles: {target_roles}\n"
        f"JD Title: {title}\n"
        f"JD Text:\n{jd_text[:4500]}\n\n"
        f"Candidate Resume:\n{resume_summary}"
    )
    return evaluator.invoke(prompt)
