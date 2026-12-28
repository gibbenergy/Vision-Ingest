"""The text is exactly what the model read, and a document without text is refused."""
import pytest

import helpers


def test_the_text_is_exactly_what_the_model_read(client):
    test_client, _adapter, model, _temp_dir = client
    text = '# Made-up invoice\n\nTotal tokens: 500\n=== Terms ===\n<table border="1"><tr><td>2 pairs</td></tr></table>'
    model.reader = lambda page: text
    response = test_client.post("/api/ocr/extract", files={"file": ("a.png", helpers.make_png_bytes())})
    assert response.json()["markdown"] == text


def test_every_page_gets_its_number_and_empty_pages_are_left_out(client):
    test_client, _adapter, model, _temp_dir = client
    model.reader = lambda page: ["first", "", "third"][len(model.calls) - 1]
    pdf = helpers.make_pdf_bytes(["1", "2", "3"])
    response = test_client.post("/api/ocr/extract", files={"file": ("a.pdf", pdf)}).json()
    assert response["markdown"] == "--- Page 1 ---\nfirst\n\n--- Page 3 ---\nthird"
    assert response["metadata"]["page_count"] == 3


@pytest.mark.parametrize("address", ["/api/ocr/extract", "/api/ocr/process"])
@pytest.mark.parametrize("name, data", [
    ("a.png", helpers.make_png_bytes()), ("a.pdf", helpers.make_pdf_bytes([""])), ("b.pdf", helpers.make_pdf_bytes(["", ""])),
])
def test_without_text_the_ai_step_cannot_make_something_up(client, monkeypatch, address, name, data):
    test_client, _adapter, model, _temp_dir = client
    asked = []
    helpers.use_ollama(monkeypatch, lambda **request: asked.append(request))
    model.reader = lambda page: ""
    response = test_client.post(address, files={"file": (name, data)}, params={"template": "invoice"})
    assert response.status_code == 422
    assert response.json()["detail"] == "No text was found in this document."
    assert asked == []
