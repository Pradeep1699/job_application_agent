import os
from pathlib import Path

import chromadb
from dotenv import load_dotenv
from langchain_google_genai import GoogleGenerativeAIEmbeddings

from src.rag.indexer import CHROMA_DIR, COLLECTION_NAME

load_dotenv()


def _get_api_key() -> str:
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError("Missing GEMINI_API_KEY in environment or .env")
    return api_key


def get_relevant_experience(
    jd_text: str,
    top_k: int = 5,
    chroma_dir: Path = CHROMA_DIR,
) -> list[str]:
    if not chroma_dir.exists():
        raise FileNotFoundError(f"Chroma index not found at {chroma_dir}. Run indexer first.")

    client = chromadb.PersistentClient(path=str(chroma_dir))
    collection = client.get_collection(COLLECTION_NAME)

    embeddings = GoogleGenerativeAIEmbeddings(
        model="models/gemini-embedding-001",
        google_api_key=_get_api_key(),
    )
    query_vector = embeddings.embed_query(jd_text[:3000])

    results = collection.query(query_embeddings=[query_vector], n_results=top_k)
    docs = results.get("documents") or []
    return docs[0] if docs else []
