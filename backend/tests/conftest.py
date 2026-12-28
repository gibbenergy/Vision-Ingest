"""Shared pytest fixtures for backend tests."""
import sys
import time
from pathlib import Path

# Make sibling test modules and backend/ importable before collecting tests.
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import helpers

helpers.ensure_backend_importable()

import pytest
from fastapi.testclient import TestClient

import config
import llm_parser
import main
import ocr_adapter


@pytest.fixture
def fake_model():
    """Fresh FakeOCRModel instance."""
    return helpers.FakeOCRModel()


@pytest.fixture
def client(tmp_path, monkeypatch, fake_model):
    """FastAPI TestClient backed by a temp dir, FakeOCRModel, and stubbed Ollama."""
    temp_dir = tmp_path / "temp"
    temp_dir.mkdir()
    monkeypatch.setattr(config.settings, "temp_dir", temp_dir)

    adapter = ocr_adapter.OCRAdapter()

    def fake_load_model():
        adapter.reader = fake_model
        return True

    monkeypatch.setattr(adapter, "load_model", fake_load_model)
    monkeypatch.setattr(ocr_adapter, "ocr_adapter", adapter)

    parser = llm_parser.LLMParser()
    monkeypatch.setattr(llm_parser, "llm_parser", parser)

    import ollama

    helpers.use_ollama(monkeypatch, helpers.fake_ollama_chat_json({"invoice_number": "INV-1", "total": 42}),
    )

    with TestClient(main.app, base_url=f"http://{config.HOST}") as test_client:
        while not adapter.is_loaded():  # it's loaded in the background
            time.sleep(0.01)
        yield test_client, adapter, fake_model, temp_dir
