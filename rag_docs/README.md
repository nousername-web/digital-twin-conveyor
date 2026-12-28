# Base documentaire & RAG — Conveyor 2 drive (Hafsa LAHRECH)

Module de recherche documentaire sémantique (ChromaDB + `all-MiniLM-L6-v2`) conforme au contrat V1.

## Structure
- `docs/knowledge_base/` : 4 documents techniques (`DOC-001` à `DOC-004`).
- `docs/evidence/` : 3 exemples de sorties de recherche (`example_query_1.json` à `example_query_3_no_result.json`).
- `rag/` : configuration, ingestion (`ingest.py`), recherche (`retrieval.py`), évaluation (`eval_retrieval.py`) et export d'exemples (`export_examples.py`).

## Installation et ingestion
```powershell
pip install -r requirements.txt
python rag/ingest.py
python rag/eval_retrieval.py
```
