"""Ingest docs/knowledge_base/DOC-*.md into ChromaDB. Rerunnable."""
import re

import chromadb

import config


def parse_front_matter(text):
    text = text.lstrip("\ufeff")
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.DOTALL)
    if not m:
        raise ValueError("Missing front matter (--- ... ---)")
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip()] = value.split("#")[0].strip()
    return meta, m.group(2)


def split_sections(body):
    parts = re.split(r"^## ", body, flags=re.MULTILINE)
    sections = []
    for part in parts[1:]:
        heading, _, text = part.partition("\n")
        sections.append((heading.strip(), text.strip()))
    return sections


def chunk_text(text, size=config.CHUNK_SIZE, overlap=config.CHUNK_OVERLAP):
    if len(text) <= size:
        return [text]
    chunks, start = [], 0
    while start < len(text):
        chunks.append(text[start:start + size])
        start += size - overlap
    return chunks


def main():
    client = chromadb.PersistentClient(path=str(config.DB_DIR))
    try:
        client.delete_collection(config.COLLECTION)
    except Exception:
        pass
    collection = client.create_collection(
        config.COLLECTION, metadata={"embedding_model": config.EMBEDDING_MODEL}
    )

    ids, documents, metadatas = [], [], []
    for path in sorted(config.KB_DIR.glob("DOC-*.md")):
        meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
        for s_idx, (heading, text) in enumerate(split_sections(body), start=1):
            for c_idx, chunk in enumerate(chunk_text(text), start=1):
                ids.append(f"{meta['document_id']}-s{s_idx}-c{c_idx}")
                # Title + section in the indexed text helps retrieval
                documents.append(f"{meta['title']} | {heading}\n{chunk}")
                # No scenario labels in the metadata (contract section 2)
                metadatas.append({
                    "document_id": meta["document_id"],
                    "procedure_id": meta.get("procedure_id", ""),
                    "title": meta["title"],
                    "section": heading,
                    "data_label": meta.get("data_label", ""),
                    "asset_type": meta.get("asset_type", config.DEFAULT_ASSET_TYPE),
                })

    collection.add(ids=ids, documents=documents, metadatas=metadatas)
    n_docs = len(set(m["document_id"] for m in metadatas))
    print(f"Ingested {len(ids)} chunks from {n_docs} documents.")
    print(f"Embedding model: {config.EMBEDDING_MODEL}")


if __name__ == "__main__":
    main()