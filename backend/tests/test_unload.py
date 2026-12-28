"""Batch and Low VRAM mode: the AI model leaves the graphics memory before the OCR model comes back."""
import httpx
import pytest

import llm_parser

PARSE = {"markdown": "text", "template": "invoice", "llm_model": "made-up"}


@pytest.fixture
def ollama_memory(client, monkeypatch):
    """A stand-in for Ollama that needs a moment to free memory. Another program has a model loaded too."""
    state = {"loaded": ["made-up:latest", "of-another-program:8b"], "asked": [], "looks": 0, "problem": None}

    async def send(self, method, path, **body):
        if path == "/api/version":
            return {"version": "0.40.26"}
        if state["problem"]:
            raise state["problem"]
        if path == "/api/ps":
            state["looks"] += 1
            if state["looks"] == 3 and state["asked"]:
                state["loaded"].remove("made-up:latest")
            return {"models": [{"name": name} for name in state["loaded"]]}
        if body["messages"]:
            return {"message": {"content": '{"total": 1}'}}
        assert body["keep_alive"] == 0
        state["asked"].append(body["model"])
        return {"done_reason": "unload"}

    monkeypatch.setattr(llm_parser.LLMParser, "_send", send)
    return state


def test_it_waits_until_the_memory_is_free(client, ollama_memory):
    assert client[0].post("/api/llm/parse", json=PARSE).status_code == 200
    assert client[0].post("/api/llm/unload").status_code == 200
    assert ollama_memory["asked"] == ["made-up"]
    assert ollama_memory["loaded"] == ["of-another-program:8b"]


def test_a_model_this_app_did_not_use_stays(client, ollama_memory):
    assert client[0].post("/api/llm/unload").status_code == 200
    assert ollama_memory["asked"] == []
    assert len(ollama_memory["loaded"]) == 2


def test_a_closed_ollama_does_not_stop_the_run(client, ollama_memory):
    client[0].post("/api/llm/parse", json=PARSE)
    ollama_memory["problem"] = httpx.ConnectError("closed")
    assert client[0].post("/api/llm/unload").status_code == 200
