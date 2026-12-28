
from app.diagnosis import llm_client


def test_ollama_payload_contains_optimized_options(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": '{"status": "OK"}'}}

    def fake_post(url, json, timeout):
        captured["url"] = url
        captured["payload"] = json
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(llm_client.requests, "post", fake_post)

    result = llm_client._call_provider(
        messages=[{"role": "user", "content": "Test"}],
        provider="ollama",
        model="qwen2.5:7b-instruct",
        base_url="http://localhost:11434",
        api_key="",
        temperature=0.1,
        timeout_seconds=240,
    )

    assert result == '{"status": "OK"}'

    options = captured["payload"]["options"]

    assert options["temperature"] == 0.1
    assert options["num_predict"] == 220
    assert options["num_ctx"] == 4096
    assert options["repeat_penalty"] == 1.05
    assert options["top_k"] == 20
