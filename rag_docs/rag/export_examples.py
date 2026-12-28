"""Write example outputs of retrieve_knowledge_response to docs/evidence (owner: B)."""
import json

import config
from retrieval import retrieve_knowledge_response

EXAMPLES = {
    "example_query_1.json": "vibration_rms and motor_temp increasing on conveyor_drive",
    "example_query_2.json": "motor_temp increasing while vibration_rms and motor_current remain at baseline",
    "example_query_3_no_result.json": "what is the weather forecast for tomorrow",
}


def main():
    config.EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    for filename, query in EXAMPLES.items():
        response = retrieve_knowledge_response(query)
        path = config.EVIDENCE_DIR / filename
        path.write_text(json.dumps(response, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"--- {filename} | query: {query}")
        print(path.read_text(encoding="utf-8"))
        print()


if __name__ == "__main__":
    main()