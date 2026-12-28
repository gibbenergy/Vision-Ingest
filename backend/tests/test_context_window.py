"""A document is read as a whole, or the message says that it's too long."""
import json

import httpx
import ollama
import pytest

import helpers
import llm_parser

GOOD = {"message": {"content": '{"total": 42}'}, "done_reason": "stop"}
REAL_SEND = llm_parser.LLMParser._send  # before a test puts a stand-in there


def send(client, address, **settings):
    options = {"llm_model": "made-up-model", "template": "invoice", **settings}
    if address == "/api/llm/parse":
        return client[0].post(address, json={"markdown": "text", **options})
    return client[0].post(address, params=options, files={"file": ("a.png", helpers.make_png_bytes())})


@pytest.fixture
def requests(monkeypatch):
    """What really arrives at Ollama, through its own package."""
    received = []

    def answer(request):
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.40.26"})
        received.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(200, json=GOOD)

    monkeypatch.setattr(llm_parser.LLMParser, "_send", REAL_SEND)
    monkeypatch.setattr(llm_parser.LLMParser, "_client", ollama.AsyncClient(transport=httpx.MockTransport(answer)))
    return received


@pytest.mark.parametrize("address", ["/api/llm/parse", "/api/ocr/process"])
@pytest.mark.parametrize("settings, window", [({}, 8192), ({"context_window": 32768}, 32768)])
def test_the_setting_is_the_real_window(client, requests, address, settings, window):
    assert send(client, address, **settings).status_code == 200
    [(method, path, body)] = requests
    assert (method, path) == ("POST", "/api/chat")
    assert body["options"]["num_ctx"] == window
    assert body["truncate"] is False and body["shift"] is False and body["stream"] is False


# Both are real answers of Ollama 0.40. Which one it gives depends on `shift`
NO_NUMBERS = "the prompt is longer than the context length currently available to the model; shorten the prompt, adjust the context length in settings, or use a model with a longer context length"
NUMBERS = "request ({} tokens) exceeds the available context size ({} tokens), try increasing it"


@pytest.mark.parametrize("error, chosen, message", [
    (NUMBERS.format(6340, 4096), 4096,
     "This document doesn't fit in the context window of 4,096 tokens. "
     "It needs 6,340, and room for the answer as well. Choose 16,384 or more."),
    (NUMBERS.format(100000, 65536), 65536,
     "This document doesn't fit in the context window of 65,536 tokens. "
     "It needs 100,000, and room for the answer as well. Choose 131,072 or more."),
    (NUMBERS.format(140000, 131072), 131072,
     "This document doesn't fit in the context window of 131,072 tokens. "
     "It needs 140,000, and room for the answer as well. Split it into smaller files."),
    (NUMBERS.format(9000, 8192), 32768,
     "This document is too long for made-up-model, which can only hold 8,192 tokens. "
     "It needs 9,000, and room for the answer as well. Choose another AI model."),
    ("the input length exceeds the context length", 4096,
     "This document doesn't fit in the context window of 4,096 tokens. Choose 8,192 or more."),
    (None, 4096,  # Ollama is closed at that moment
     "This document doesn't fit in the context window of 4,096 tokens. Choose 8,192 or more."),
])
@pytest.mark.parametrize("address", ["/api/llm/parse", "/api/ocr/process"])
def test_a_document_that_is_too_long_says_so(client, monkeypatch, address, error, chosen, message):
    def chat(**request):
        if request["shift"] and not error:
            raise httpx.ConnectError("closed")
        raise ollama.ResponseError(json.dumps({"error": error if request["shift"] else NO_NUMBERS}), 400)

    helpers.use_ollama(monkeypatch, chat)
    response = send(client, address, context_window=chosen)
    assert response.status_code == 502
    assert response.json()["detail"] == message


@pytest.mark.parametrize("version, status", [("0.12.5", 502), ("0.9.6", 502), ("0.12.6", 200), ("0.13.0-rc1", 200), ("1.0.0", 200)])
def test_an_ollama_that_cuts_documents_is_not_used(client, monkeypatch, version, status):
    asked = []
    helpers.use_ollama(monkeypatch, lambda **request: asked.append(request) or GOOD, version=version)
    response = send(client, "/api/llm/parse")
    assert response.status_code == status
    if status != 200:
        assert "Update Ollama first" in response.json()["detail"]
        assert not asked
