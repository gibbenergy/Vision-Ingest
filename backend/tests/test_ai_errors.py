"""A failed AI step is an error with a reason, never an empty result."""
import httpx
import ollama
import pytest

import helpers


def answer(text, done_reason="stop"):
    return lambda **request: {"message": {"content": text}, "done_reason": done_reason}


def fail(error):
    def chat(**request):
        raise error
    return chat


FAILURES = {
    "Ollama is closed": (fail(httpx.ConnectError("refused")), "Ollama isn't running"),
    "model is missing": (fail(ollama.ResponseError("not found", 404)), "made-up-model isn't installed"),
    "not enough memory": (fail(ollama.ResponseError("out of memory", 500)), "more memory"),
    "connection lost": (fail(httpx.RemoteProtocolError("closed")), "connection to Ollama was lost"),
    "no JSON": (answer("Sorry, I can't do that."), "couldn't be used"),
    "nothing": (answer(""), "couldn't be used"),
    "empty JSON": (answer("{}"), "couldn't be used"),
    "a list": (answer("[1, 2]"), "couldn't be used"),
    "half an answer": (answer('{"items": [{"price": 1}, {"pri', "length"), "cut off"),
    "half an answer, no reason": (answer('{"items": [{"price": 1}, {"pri'), "couldn't be used"),
}


@pytest.mark.parametrize("address", ["/api/llm/parse", "/api/ocr/process"])
@pytest.mark.parametrize("kind", FAILURES)
def test_every_failure_has_a_reason(client, monkeypatch, address, kind):
    chat, reason = FAILURES[kind]
    helpers.use_ollama(monkeypatch, chat)
    test_client = client[0]
    options = {"llm_model": "made-up-model", "template": "invoice"}
    if address == "/api/llm/parse":
        response = test_client.post(address, json={"markdown": "text", **options})
    else:
        response = test_client.post(address, params=options, files={"file": ("a.png", helpers.make_png_bytes())})
    assert response.status_code == 502
    assert reason in response.json()["detail"]
