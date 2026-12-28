"""Nothing from a document ends up in the log or in an error message."""
import pytest
from loguru import logger

import helpers

WORD = "Zanzibar"  # stands for anything in a document or its file name


@pytest.fixture
def log():
    lines = []
    sink = logger.add(lines.append, level=0)
    yield lines
    logger.remove(sink)


def send_everywhere(test_client):
    upload = {"file": (f"{WORD}.png", helpers.make_png_bytes())}
    return [
        test_client.post("/api/ocr/process", params={"template": "invoice"}, files=upload),
        test_client.post("/api/ocr/extract", files=upload),
        test_client.post("/api/llm/parse", json={"markdown": WORD, "filename": WORD, "template": "invoice"}),
    ]


@pytest.mark.parametrize("ai_answer", [{WORD: WORD}, {}], ids=["good-answer", "unusable-answer"])
def test_the_log_has_no_document_text(client, monkeypatch, log, ai_answer):
    test_client, _adapter, model, _temp_dir = client
    model.reader = lambda path: WORD
    helpers.use_ollama(monkeypatch, lambda **r: {"message": {"content": f"{WORD} {helpers.json.dumps(ai_answer)}"}})
    send_everywhere(test_client)
    assert any("Job" in line for line in log)
    assert WORD not in "".join(log)


def test_an_unexpected_error_is_logged_without_its_text(client, monkeypatch, log):
    test_client, _adapter, model, _temp_dir = client

    def fail(*args, **options):
        raise RuntimeError(f"unexpected: {WORD}")

    model.reader = fail
    helpers.use_ollama(monkeypatch, fail)
    responses = send_everywhere(test_client)
    assert [response.status_code for response in responses] == [500, 500, 500]
    assert WORD not in "".join(response.text for response in responses) + "".join(log)
    assert sum("RuntimeError at" in line and "test_logs.py" in line for line in log) == 3
