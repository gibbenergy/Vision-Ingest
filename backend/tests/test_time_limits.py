"""Ollama gets a time limit, and the server keeps answering while it waits."""
import socket
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import config
from llm_parser import LLMParser

real_send = LLMParser._send
PARSE = {"markdown": "text", "template": "invoice"}


@pytest.fixture
def silent_ollama(client, monkeypatch):
    """The real Ollama package, talking to a program that takes the call but never answers."""
    monkeypatch.setattr(LLMParser, "_send", real_send)
    with socket.create_server(("127.0.0.1", 0)) as program:
        monkeypatch.setenv("OLLAMA_HOST", f"127.0.0.1:{program.getsockname()[1]}")
        yield client[0]


def test_the_ai_step_has_a_time_limit(silent_ollama, monkeypatch):
    monkeypatch.setattr(config.settings, "llm_timeout", 0.5)
    response = silent_ollama.post("/api/llm/parse", json=PARSE)
    assert response.status_code == 502
    assert "took longer than" in response.json()["detail"]


def test_the_server_keeps_answering_while_it_waits(silent_ollama, monkeypatch):
    monkeypatch.setattr(config.settings, "llm_timeout", 2)
    with ThreadPoolExecutor() as pool:
        job = pool.submit(silent_ollama.post, "/api/llm/parse", json=PARSE)
        time.sleep(0.3)
        start = time.monotonic()
        assert silent_ollama.get("/api/templates").status_code == 200
        assert time.monotonic() - start < 1
        assert not job.done(), "the AI step ended early, so this test proves nothing"


def test_a_closed_ollama_is_noticed_quickly(client, monkeypatch):
    monkeypatch.setattr(LLMParser, "_send", real_send)
    with socket.create_server(("127.0.0.1", 0)) as program:
        port = program.getsockname()[1]
    monkeypatch.setenv("OLLAMA_HOST", f"127.0.0.1:{port}")
    response = client[0].post("/api/llm/parse", json=PARSE)
    assert "Ollama isn't running" in response.json()["detail"]
    models = client[0].get("/api/ollama/models").json()
    assert (models["status"], models["models"]) == ("error", [])
