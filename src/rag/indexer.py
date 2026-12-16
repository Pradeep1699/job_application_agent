import os
from pathlib import Path
from typing import Optional

import chromadb
from dotenv import load_dotenv
from langchain_google_genai import GoogleGenerativeAIEmbeddings

load_dotenv()

CHROMA_DIR = Path("data/chroma_db")
COLLECTION_NAME = "resume_chunks"


def _get_api_key() -> str:
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError("Missing GEMINI_API_KEY in environment or .env")
    return api_key


def split_markdown_sections(text: str, source_name: str) -> list[dict]:
    chunks: list[dict] = []
    current_heading = "General"
    buffer: list[str] = []

    for line in text.splitlines():
        if line.startswith("## "):
            content = "\n".join(buffer).strip()
            if content:
                chunks.append(
                    {
                        "source": source_name,
                        "section": current_heading,
                        "text": f"[{source_name} | {current_heading}]\n{content}",
                    }
                )
            current_heading = line[3:].strip() or "Section"
            buffer = []
        else:
            buffer.append(line)

    tail = "\n".join(buffer).strip()
    if tail:
        chunks.append(
            {
                "source": source_name,
                "section": current_heading,
                "text": f"[{source_name} | {current_heading}]\n{tail}",
            }
        )
    return chunks


def build_index(
    resume_path: Path = Path("data/master_resume.md"),
    past_qa_path: Optional[Path] = Path("data/past_qa.md"),
    chroma_dir: Path = CHROMA_DIR,
) -> int:
    if not resume_path.exists():
        raise FileNotFoundError(f"Resume file not found: {resume_path}")

    docs = split_markdown_sections(resume_path.read_text(encoding="utf-8"), resume_path.name)
    if past_qa_path and past_qa_path.exists():
        docs.extend(split_markdown_sections(past_qa_path.read_text(encoding="utf-8"), past_qa_path.name))

    if not docs:
        raise ValueError("No content chunks found to index.")

    embeddings = GoogleGenerativeAIEmbeddings(
        model="models/gemini-embedding-001",
        google_api_key=_get_api_key(),
    )
    vectors = embeddings.embed_documents([d["text"] for d in docs])

    chroma_dir.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(chroma_dir))
    try:
        client.delete_collection(COLLECTION_NAME)
    except Exception:
        pass

    collection = client.create_collection(name=COLLECTION_NAME)
    ids = [f"{d['source']}::{i}" for i, d in enumerate(docs)]
    metadatas = [{"source": d["source"], "section": d["section"]} for d in docs]
    documents = [d["text"] for d in docs]

    collection.add(ids=ids, embeddings=vectors, documents=documents, metadatas=metadatas)
    return len(docs)


if __name__ == "__main__":
    count = build_index()
    print(f"Indexed {count} chunks into {CHROMA_DIR}")
