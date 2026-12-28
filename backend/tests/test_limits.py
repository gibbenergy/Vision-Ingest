"""Limits on the size of a file and on the context window."""
import pytest

import config


@pytest.mark.parametrize("address", ["/api/ocr/analyze", "/api/ocr/extract", "/api/ocr/process"])
def test_a_file_over_the_limit_is_refused(client, address):
    test_client, _adapter, model, _temp_dir = client
    too_large = b"x" * (config.settings.max_file_size + 1)
    response = test_client.post(address, files={"file": ("made-up.pdf", too_large)})
    assert response.status_code == 413
    assert response.json()["detail"] == "This file is too large. The limit is 10 MB."
    assert model.calls == []


@pytest.mark.parametrize("tokens, status", [(-1, 422), (1023, 422), (1024, 200), (131072, 200), (131073, 422)])
def test_the_context_window_has_a_range(client, tokens, status):
    test_client, _adapter, _model, _temp_dir = client
    response = test_client.post(
        "/api/llm/parse", json={"markdown": "text", "template": "invoice", "context_window": tokens}
    )
    assert response.status_code == status
