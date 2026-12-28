"""Retrieval interface for the diagnostic service (owner: B).
Implements contract section 1 of the Diagnostic AI & Integration Contracts V1.

    from rag.retrieval import retrieve_knowledge
    chunks = retrieve_knowledge("vibration rising and motor temperature creeping up")

Returns a list of RetrievedChunk dicts:
    chunk_id, content, source_title, source_section, page, relevance_score
An empty list means no relevant passage (the service answer is {"results": []}).

relevance_score: between 0 and 1, higher = more relevant (see config.py).
Rules: the query must never contain scenario_id or a scenario label.
"""
import re
import sys

import chromadb

try:
    from . import config
except ImportError:  # run as a script
    import config

# Technical ground-truth labels forbidden in queries (contract section 2)
FORBIDDEN = re.compile(r"scenario_id|\bS[0-3]\b|bearing_wear|temp_sensor_drift", re.IGNORECASE)

_collection = None


def _get_collection():
    global _collection
    if _collection is None:
        client = chromadb.PersistentClient(path=str(config.DB_DIR))
        try:
            _collection = client.get_collection(config.COLLECTION)
        except Exception as exc:
            raise RuntimeError(
                "Knowledge base not found. Run: python rag\\ingest.py"
            ) from exc
    return _collection


def _clean_text(doc):
    """Remove the 'Title | Section' line added at ingestion to help search."""
    return doc.split("\n", 1)[1].strip() if "\n" in doc else doc.strip()


def retrieve_knowledge(query, asset_type=config.DEFAULT_ASSET_TYPE,
                       top_k=config.TOP_K_DEFAULT, min_relevance=None):
    """Return up to top_k relevant chunks, or [] if nothing is relevant.
    min_relevance is for calibration only; leave it to None in production."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")
    if FORBIDDEN.search(query):
        raise ValueError("query contains scenario_id or a scenario label (forbidden)")
    threshold = config.MIN_RELEVANCE if min_relevance is None else min_relevance
    k = max(1, min(int(top_k), config.TOP_K_MAX))

    res = _get_collection().query(
        query_texts=[query], n_results=k, where={"asset_type": asset_type}
    )
    chunks = []
    for cid, doc, meta, dist in zip(
        res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]
    ):
        score = max(0.0, 1.0 - dist / 2.0)
        if score < threshold:
            continue
        chunks.append({
            "chunk_id": cid,
            "content": _clean_text(doc),
            "source_title": meta["title"],
            "source_section": meta["section"] or None,
            "page": None,  # markdown source: no page number
            "relevance_score": round(score, 3),
        })
    return chunks


def retrieve_knowledge_response(query, asset_type=config.DEFAULT_ASSET_TYPE,
                                top_k=config.TOP_K_DEFAULT):
    """Same as retrieve_knowledge, in the JSON shape of contract section 1.2."""
    return {"results": retrieve_knowledge(query, asset_type, top_k)}


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "vibration rising and motor temperature creeping up"
    results = retrieve_knowledge(q)
    if not results:
        print('{"results": []}  -> no relevant passage')
    for r in results:
        print(f"{r['chunk_id']} | {r['source_section']} | score {r['relevance_score']}")
        print(f"   {r['source_title']}")