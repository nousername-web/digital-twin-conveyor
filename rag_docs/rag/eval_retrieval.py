"""Retrieval evaluation (owner: B). Saved to docs/evidence/retrieval_eval.csv.
Queries describe observed signals only: no scenario label (contract section 1.1)."""
import csv
import re

import config
from retrieval import FORBIDDEN, retrieve_knowledge

# (group, query, expected document, expected section number)
ON_TOPIC = [
    ("S1", "vibration is rising and motor temperature is creeping up", "DOC-001", "2."),
    ("S1", "vibration_rms increasing, motor_temp rising, motor_current slightly higher", "DOC-001", "2."),
    ("S1", "vibration about three times normal with temperature and current rising, how severe is it", "DOC-001", "4."),
    ("S1", "what inspection should be done when vibration and motor temperature keep rising together", "DOC-001", "5."),
    ("S2", "only motor temperature drifts while vibration and current stay at baseline", "DOC-002", "2."),
    ("S2", "motor_temp reading is high but all other signals are normal", "DOC-002", "2."),
    ("S2", "temperature reading is high, should the machine be shut down", "DOC-002", "5."),
    ("S2", "how do I verify the temperature measurement against a second reference", "DOC-002", "5."),
    ("S0", "all signals are within the normal envelope, no fault", "DOC-003", "2."),
    ("S0", "what are the normal values and noise of the signals", "DOC-004", "2."),
]
# Expected: empty result (contract test AT-4)
OFF_TOPIC = [
    "what is the weather forecast for tomorrow",
    "how to cook pasta carbonara",
    "how to configure a wifi router password",
]


def normalize(s):
    return re.sub(r"\s+", " ", s).strip()


def doc_id(chunk):
    return chunk["chunk_id"].split("-s")[0]


def citation_ok(chunk):
    files = list(config.KB_DIR.glob(f"{doc_id(chunk)}_*.md"))
    if not files:
        return False
    content = normalize(files[0].read_text(encoding="utf-8"))
    return (normalize("## " + (chunk["source_section"] or "")) in content
            and normalize(chunk["content"]) in content)


def main():
    config.EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    rows, best_on = [], []
    for group, query, exp_doc, exp_sec in ON_TOPIC:
        raw = retrieve_knowledge(query, min_relevance=0.0)
        hits = retrieve_knowledge(query)
        best_on.append(raw[0]["relevance_score"])
        row = {
            "group": group, "query": query,
            "expected_doc": exp_doc, "expected_section": exp_sec,
            "top1_doc": bool(hits) and doc_id(hits[0]) == exp_doc,
            "top3_doc": any(doc_id(h) == exp_doc for h in hits),
            "section_in_top3": any(doc_id(h) == exp_doc and (h["source_section"] or "").startswith(exp_sec) for h in hits),
            "citations_valid": all(citation_ok(h) for h in hits),
            "no_labels": not any(FORBIDDEN.search(h["content"]) for h in hits),
            "best_score": raw[0]["relevance_score"],
        }
        rows.append(row)
        print(f"{group} | top1={row['top1_doc']} top3={row['top3_doc']} sec={row['section_in_top3']} "
              f"cites={row['citations_valid']} labels_ok={row['no_labels']} score={row['best_score']} | {query}")

    best_off = []
    empty_ok = 0
    for query in OFF_TOPIC:
        raw = retrieve_knowledge(query, min_relevance=0.0)
        best_off.append(raw[0]["relevance_score"])
        is_empty = retrieve_knowledge(query) == []
        empty_ok += is_empty
        print(f"OFF | empty={is_empty} score={raw[0]['relevance_score']} | {query}")

    n = len(rows)
    print("\nSummary")
    for key in ("top1_doc", "top3_doc", "section_in_top3", "citations_valid", "no_labels"):
        print(f"  {key}: {sum(r[key] for r in rows)}/{n}")
    print(f"  off_topic_returns_empty: {empty_ok}/{len(OFF_TOPIC)}")
    print("\nThreshold calibration")
    print(f"  lowest best-score on-topic : {min(best_on)}")
    print(f"  highest best-score off-topic: {max(best_off)}")
    print(f"  current MIN_RELEVANCE      : {config.MIN_RELEVANCE}")
    print("  Pick a MIN_RELEVANCE between the two values (off-topic < threshold <= on-topic).")

    with open(config.EVIDENCE_DIR / "retrieval_eval.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nSaved to {config.EVIDENCE_DIR / 'retrieval_eval.csv'}")


if __name__ == "__main__":
    main()