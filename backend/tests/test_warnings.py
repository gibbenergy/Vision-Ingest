"""Only warn about empty fields that belong to the chosen document type."""
import json

import pytest

import helpers
from config import TEMPLATES_DIR, list_templates


def warnings_for(client, monkeypatch, template, data):
    helpers.use_ollama(monkeypatch, helpers.fake_ollama_chat_json(data))
    response = client[0].post(
        "/api/ocr/process", params={"template": template}, files={"file": ("a.png", helpers.make_png_bytes())}
    )
    assert response.status_code == 200, response.text
    return response.json()["warnings"]


@pytest.mark.parametrize("template", [template["id"] for template in list_templates()])
def test_a_complete_document_gives_no_warnings(client, monkeypatch, template):
    fields = json.loads((TEMPLATES_DIR / f"{template}.json").read_text(encoding="utf-8"))
    assert warnings_for(client, monkeypatch, template, {field: "made up" for field in fields}) == []


def test_empty_fields_are_named(client, monkeypatch):
    fields = json.loads((TEMPLATES_DIR / "invoice.json").read_text(encoding="utf-8"))
    data = {field: "made up" for field in fields}
    data.update(vendor={"name": None, "address": {"city": ""}}, items=[], tax_amount=0)
    del data["notes"]
    assert warnings_for(client, monkeypatch, "invoice", data) == [
        "Nothing found for: vendor", "Nothing found for: items", "Nothing found for: notes",
    ]
