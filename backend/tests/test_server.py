"""The whole way through the server: from a file to the text and the filled-in fields."""
import asyncio
import json
import threading
from pathlib import Path

import httpx
import pytest

import helpers
import main
import ollama


def test_health_and_templates(client):
    test_client, _adapter, _model, _temp_dir = client

    health = test_client.get("/api/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "healthy"
    assert body["model_loaded"] is True

    templates = test_client.get("/api/templates")
    assert templates.status_code == 200
    t_body = templates.json()
    assert t_body["status"] == "success"
    assert t_body["count"] >= 24


def test_process_image_happy_path(client):
    test_client, _adapter, _model, _temp_dir = client
    png = helpers.make_png_bytes()

    resp = test_client.post(
        "/api/ocr/process",
        params={"llm_model": "made-up-model", "template": "invoice"},
        files={"file": ("sample.png", png, "image/png")},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert data["parsed_data"] == {"invoice_number": "INV-1", "total": 42}
    assert data["raw_output"] == "Text of the page"


def test_extract_and_parse_happy_path(client):
    test_client, _adapter, _model, _temp_dir = client
    pdf = helpers.make_pdf_bytes(["Invoice #100"])

    extract = test_client.post(
        "/api/ocr/extract",
        files={"file": ("doc.pdf", pdf, "application/pdf")},
    )
    assert extract.status_code == 200
    assert extract.json()["status"] == "success"

    parse = test_client.post(
        "/api/llm/parse",
        json={
            "markdown": extract.json()["markdown"],
            "filename": "doc.pdf",
            "llm_model": "made-up-model",
            "template": "invoice",
        },
    )
    assert parse.status_code == 200
    assert parse.json()["parsed_data"] == {"invoice_number": "INV-1", "total": 42}


def test_upload_filename_traversal_does_not_touch_victim_file(client, tmp_path):
    test_client, _adapter, _model, _temp_dir = client
    victim = tmp_path / "victim.png"
    original = b"ORIGINAL_VICTIM_CONTENT"
    victim.write_bytes(original)

    # Leading `../` after the first path component traverses out of temp_dir to `victim`:
    # `temp_dir / "extract_<ts>_/../../victim.png"` -> `tmp_path / "victim.png"`.
    resp = test_client.post(
        "/api/ocr/extract",
        files={"file": (f"/../../{victim.name}", helpers.make_png_bytes(), "image/png")},
    )
    assert resp.status_code in (200, 400)
    assert victim.exists(), "Uploaded traversal filename deleted a file outside temp_dir"
    assert victim.read_bytes() == original, "Uploaded traversal filename overwrote a file outside temp_dir"


def test_template_name_cannot_read_arbitrary_json_file(client, tmp_path, monkeypatch):
    test_client, _adapter, _model, _temp_dir = client
    secret_file = tmp_path / "secret_config.json"
    secret_payload = {"api_token": "super-secret-value-123"}
    secret_file.write_text(json.dumps(secret_payload), encoding="utf-8")

    def fail_chat(*args, **kwargs):
        raise ConnectionError("Ollama unavailable")

    helpers.use_ollama(monkeypatch, fail_chat)

    # Pass full path without .json suffix (Path / abs_path resolves to abs_path)
    evil_template = str(secret_file.with_suffix(""))
    resp = test_client.post(
        "/api/llm/parse",
        json={
            "markdown": "hello",
            "filename": "doc.pdf",
            "llm_model": "missing-model",
            "template": evil_template,
        },
    )
    assert resp.status_code == 400
    assert "super-secret-value-123" not in resp.text


def test_concurrent_pdf_jobs_do_not_mix_up_pages(client):
    _test_client, _adapter, fake_model, _temp_dir = client

    entered_first = threading.Event()
    release_first = threading.Event()
    call_count = 0
    call_lock = threading.Lock()

    def slow_color_reader(page) -> str:
        nonlocal call_count
        with call_lock:
            call_count += 1
            is_first = call_count == 1
        if is_first:
            entered_first.set()
            # Give the second job time to get in between
            release_first.wait(timeout=2.0)
        return helpers.dominant_color(page)

    fake_model.reader = slow_color_reader

    red_pdf = helpers.make_pdf_bytes(["Red doc"], page_colors=[(1.0, 0.0, 0.0)])
    blue_pdf = helpers.make_pdf_bytes(["Blue doc"], page_colors=[(0.0, 0.0, 1.0)])

    async def run_both():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as ac:
            task_red = asyncio.create_task(
                ac.post("/api/ocr/extract", files={"file": ("red.pdf", red_pdf, "application/pdf")})
            )
            await asyncio.to_thread(entered_first.wait, 2.0)
            task_blue = asyncio.create_task(
                ac.post("/api/ocr/extract", files={"file": ("blue.pdf", blue_pdf, "application/pdf")})
            )
            # Let blue finish rendering its page before releasing red's inference
            await asyncio.sleep(0.3)
            release_first.set()
            return await asyncio.gather(task_red, task_blue)

    resp_red, resp_blue = asyncio.run(run_both())
    assert resp_red.status_code == 200
    assert resp_blue.status_code == 200
    assert resp_red.json()["markdown"].strip() == "red"
    assert resp_blue.json()["markdown"].strip() == "blue"


def test_performance_mode_works_after_unload(client):
    test_client, _adapter, _model, _temp_dir = client

    unload = test_client.post("/api/ocr/unload")
    assert unload.status_code == 200

    resp = test_client.post(
        "/api/ocr/process",
        params={"llm_model": "made-up-model", "template": "invoice"},
        files={"file": ("after_unload.png", helpers.make_png_bytes(), "image/png")},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "success"


def test_failed_llm_parse_returns_error_not_empty_success(client, monkeypatch):
    test_client, _adapter, _model, _temp_dir = client

    def fail_chat(*args, **kwargs):
        raise ConnectionError("Ollama is not running")

    helpers.use_ollama(monkeypatch, fail_chat)

    resp = test_client.post(
        "/api/llm/parse",
        json={
            "markdown": "Invoice #123 Total $50",
            "filename": "invoice.pdf",
            "llm_model": "made-up-model",
            "template": "invoice",
        },
    )
    assert resp.status_code >= 400


@pytest.mark.parametrize("text, kind, needs_ocr", [("\n".join(["il" * 30] * 8), "text", False), ("", "scanned", True)])
def test_a_pdf_with_real_text_is_recognised(client, text, kind, needs_ocr):
    pdf = helpers.make_pdf_bytes([text, text])
    answer = client[0].post("/api/ocr/analyze", files={"file": ("a.pdf", pdf)}).json()
    assert (answer["pdf_type"], answer["requires_ocr"], answer["page_count"]) == (kind, needs_ocr, 2)
