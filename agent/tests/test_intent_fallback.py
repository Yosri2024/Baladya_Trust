import pytest

from agent import langgraph_agent as agent_loop


class FakeOllamaResponse:
    def __init__(self, content: str):
        self._content = content

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {"message": {"content": self._content}}


def test_ollama_is_used_when_groq_key_is_missing(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    seen = {}

    def fake_post(url, json, timeout):
        seen["url"] = url
        seen["model"] = json["model"]
        return FakeOllamaResponse('{"intent": "STATUS_QUERY", "project_code": ""}')

    monkeypatch.setattr("requests.post", fake_post)

    out = agent_loop.groq_parse_intent("win wsal SIM-0001")

    assert out["source"] == "ollama"
    assert out["intent"] == "STATUS_QUERY"
    assert out["project_code"] == "SIM-0001"
    assert seen["url"].endswith("/api/chat")


def test_unknown_llm_intent_is_normalized_to_other(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(
        "requests.post",
        lambda *a, **k: FakeOllamaResponse('{"intent": "PAY_EVERYTHING", "project_code": "SIM-0001"}'),
    )

    out = agent_loop.groq_parse_intent("bonjour SIM-0001")

    assert out == {"intent": "OTHER", "project_code": "SIM-0001", "source": "ollama"}


def test_weak_ollama_intent_is_corrected_by_the_heuristic(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(
        "requests.post",
        lambda *a, **k: FakeOllamaResponse('{"intent": "STATUS_QUERY", "project_code": ""}'),
    )

    out = agent_loop.groq_parse_intent("khlass tranche SIM-0001")

    assert out == {"intent": "TRANCHE_REQUEST", "project_code": "SIM-0001", "source": "ollama+heuristic"}


def test_plain_text_llm_reply_is_normalized_to_the_json_contract():
    out = agent_loop._validate_intent("TRANCHE_REQUEST SIM-0007", "groq")

    assert out == {
        "intent": "TRANCHE_REQUEST",
        "project_code": "SIM-0007",
        "source": "groq",
    }


def test_ollama_failure_falls_back_to_the_heuristic(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    def unavailable(*args, **kwargs):
        raise ConnectionError("ollama is down")

    monkeypatch.setattr("requests.post", unavailable)

    out = agent_loop.groq_parse_intent("khlass tranche SIM-0001")

    assert out["source"] == "heuristic"
    assert out["intent"] == "TRANCHE_REQUEST"
    assert out["project_code"] == "SIM-0001"
