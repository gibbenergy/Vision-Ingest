"""Only files in the templates folder can be used as a template."""
import pytest

import config
import helpers
import llm_parser
from config import list_templates


def test_all_built_in_templates_work(client):
    test_client, _adapter, _model, _temp_dir = client
    names = [template["id"] for template in list_templates()]
    assert len(names) == 24
    for name in names:
        response = test_client.post("/api/llm/parse", json={"markdown": "text", "template": name})
        assert response.status_code == 200, name


def test_an_own_type_works_like_the_readme_says(client, tmp_path, monkeypatch):
    asked = []

    def answer_boat(**request):
        asked.append(str(request))
        return {"message": {"content": '{"boat": "Tern"}'}}

    monkeypatch.setattr(config, "TEMPLATES_DIR", tmp_path)
    monkeypatch.setattr(llm_parser, "TEMPLATES_DIR", tmp_path)
    helpers.use_ollama(monkeypatch, answer_boat)
    (tmp_path / "boat_licence.json").write_text('{"boat": null}', encoding="utf-8")
    (tmp_path / "boat_licence.txt").write_text("Read this boat licence.", encoding="utf-8")

    menu = client[0].get("/api/templates").json()["categories"]
    assert menu == {"Other": [{"id": "boat_licence", "name": "Boat Licence"}]}
    answer = client[0].post("/api/llm/parse", json={"markdown": "Tern", "template": "boat_licence"})
    assert answer.json()["parsed_data"] == {"boat": "Tern"}
    assert "Read this boat licence." in asked[0]


@pytest.mark.parametrize("name", ["", "unknown", "../config", "..\\templates\\resume", "\\\\server\\share\\file"])
def test_other_names_are_refused(client, name):
    test_client, _adapter, model, _temp_dir = client
    parse = test_client.post("/api/llm/parse", json={"markdown": "text", "template": name})
    process = test_client.post(
        "/api/ocr/process", params={"template": name}, files={"file": ("a.png", helpers.make_png_bytes())}
    )
    assert (parse.status_code, process.status_code) == (400, 400)
    assert model.calls == [], "the slow OCR step ran for a template that doesn't exist"
