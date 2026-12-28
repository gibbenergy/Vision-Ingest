"""The server answers at once, and loads the OCR model in the background."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import config
import helpers
import main
import ocr_adapter


@pytest.fixture
def slow_start(tmp_path, monkeypatch, fake_model):
    """A server whose OCR model is loaded when `finish` is set. `works` decides how that ends."""
    monkeypatch.setattr(config.settings, "temp_dir", tmp_path)
    adapter = ocr_adapter.OCRAdapter()
    adapter.finish, adapter.works = threading.Event(), True

    def load_model():
        assert adapter.finish.wait(10)
        adapter.reader = fake_model if adapter.works else None
        return adapter.works

    monkeypatch.setattr(adapter, "load_model", load_model)
    monkeypatch.setattr(ocr_adapter, "ocr_adapter", adapter)
    with TestClient(main.app, base_url=f"http://{config.HOST}") as client:
        yield client, adapter
        adapter.finish.set()


def state(client):
    return client.get("/api/health").json()["ocr_model"]


def wait_for(client, expected):
    end = time.monotonic() + 5
    while state(client) != expected:
        assert time.monotonic() < end, f"it stays {state(client)}"
        time.sleep(0.02)


def read_a_picture(client):
    return client.post("/api/ocr/extract", files={"file": ("a.png", helpers.make_png_bytes())})


def test_the_page_works_while_the_model_loads(slow_start):
    client, adapter = slow_start
    assert state(client) == "loading"
    assert client.get("/api/templates").json()["count"] >= 24
    adapter.finish.set()
    wait_for(client, "ready")


def test_a_document_that_comes_early_waits_for_the_model(slow_start):
    client, adapter = slow_start
    with ThreadPoolExecutor() as pool:
        early = pool.submit(read_a_picture, client)
        time.sleep(0.3)
        assert not early.done()
        adapter.finish.set()
        assert early.result(5).status_code == 200


def test_a_failed_load_is_shown_and_the_next_document_tries_again(slow_start):
    client, adapter = slow_start
    adapter.works = False
    adapter.finish.set()
    wait_for(client, "failed")
    assert read_a_picture(client).status_code == 503
    adapter.works = True
    assert read_a_picture(client).status_code == 200
    assert state(client) == "ready"


def test_a_model_that_made_room_is_not_shown_as_loading(slow_start):
    client, adapter = slow_start
    adapter.finish.set()
    wait_for(client, "ready")
    client.post("/api/ocr/unload")
    assert state(client) == "away"
