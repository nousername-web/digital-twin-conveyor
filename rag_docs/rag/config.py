"""Shared configuration for the RAG module (owner: B)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KB_DIR = ROOT / "docs" / "knowledge_base"
DB_DIR = ROOT / "chroma_db"
EVIDENCE_DIR = ROOT / "docs" / "evidence"
COLLECTION = "conveyor_kb"

# Same embedding model for indexing and queries (contract section 1.3).
EMBEDDING_MODEL = "all-MiniLM-L6-v2 (ChromaDB default embedding function)"

CHUNK_SIZE = 800     # max characters per chunk
CHUNK_OVERLAP = 100  # characters shared between two chunks of one section

DEFAULT_ASSET_TYPE = "conveyor_drive"
TOP_K_DEFAULT = 3
TOP_K_MAX = 3        # contract: maximum 3 results for the first validation cycle

# relevance_score = 1 - distance/2, between 0 and 1, higher = more relevant.
# (Equals cosine similarity because the default embeddings are normalised.)
# PROVISIONAL threshold: calibrate it with rag/eval_retrieval.py.
MIN_RELEVANCE = 0.25