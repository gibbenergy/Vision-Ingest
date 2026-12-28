"""Safe uploads, temp cleanup, paths, PDF validation."""
from pathlib import Path

import cv2
import numpy as np
import pytest

import config
import helpers
import main
from fastapi.testclient import TestClient


def _make_encrypted_pdf_bytes() -> bytes:
    """Create a minimal password-protected PDF without requiring PyMuPDF."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>",
        b"<< /Filter /Standard /V 1 /R 2 /O <" + b"00" * 32 + b"> /U <" + b"00" * 32 + b"> /P -4 >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Encrypt 4 0 R /ID [<01> <01>] >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode()
    )
    return bytes(out)


def test_temp_dir_is_empty_after_forced_failure(client):
    test_client, _adapter, fake_model, temp_dir = client
    pdf = helpers.make_pdf_bytes(["Page 1", "Page 2", "Page 3"])

    calls = 0

    def fail_on_second_page(page) -> str:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("boom on page 2")
        return "Page 1 ok"

    fake_model.reader = fail_on_second_page

    resp = test_client.post(
        "/api/ocr/extract",
        files={"file": ("three_pages.pdf", pdf, "application/pdf")},
    )
    assert resp.status_code == 500
    assert list(temp_dir.iterdir()) == [], f"Leftover temp files after failure: {list(temp_dir.iterdir())}"


def test_temp_dir_clears_only_app_job_folders_on_start_and_stop(tmp_path, monkeypatch, fake_model):
    temp_dir = tmp_path / "temp"
    temp_dir.mkdir()
    other_file = temp_dir / "keep_me.txt"
    other_file.write_bytes(b"user file")
    other_dir = temp_dir / "unrelated_folder"
    other_dir.mkdir()
    (other_dir / "note.txt").write_bytes(b"stay")

    leftover_job = temp_dir / "visioningest_job_crashed"
    leftover_job.mkdir()
    (leftover_job / "page_0.png").write_bytes(b"sensitive")

    monkeypatch.setattr(config.settings, "temp_dir", temp_dir)

    import ocr_adapter

    adapter = ocr_adapter.OCRAdapter()
    monkeypatch.setattr(adapter, "load_model", lambda: (setattr(adapter, "reader", fake_model) or True))
    monkeypatch.setattr(ocr_adapter, "ocr_adapter", adapter)

    with TestClient(main.app):
        assert not leftover_job.exists()
        assert other_file.read_bytes() == b"user file"
        assert (other_dir / "note.txt").read_bytes() == b"stay"

    # Also verify non-app files survive shutdown
    assert other_file.read_bytes() == b"user file"
    assert (other_dir / "note.txt").read_bytes() == b"stay"


def test_config_paths_are_anchored_to_code_location():
    backend_dir = Path(config.__file__).resolve().parent
    assert config.Settings().temp_dir == backend_dir / "temp"
    assert config.Settings().models_dir == backend_dir.parent / "models"


@pytest.mark.parametrize("endpoint", ["/api/ocr/analyze", "/api/ocr/extract", "/api/ocr/process"])
def test_pdf_over_page_limit_is_refused(client, monkeypatch, endpoint):
    test_client, _adapter, fake_model, temp_dir = client
    monkeypatch.setattr(config.settings, "max_pages", 3)
    pdf = helpers.make_pdf_bytes(["p1", "p2", "p3", "p4"])

    resp = test_client.post(endpoint, files={"file": ("many.pdf", pdf, "application/pdf")})
    assert resp.status_code == 413
    assert "3 pages" in resp.json()["detail"]
    assert fake_model.calls == []
    assert list(temp_dir.iterdir()) == []


def test_oversized_pdf_page_is_scaled_down_instead_of_refused(client, monkeypatch):
    test_client, _adapter, fake_model, temp_dir = client
    monkeypatch.setattr(config.settings, "max_page_pixels", 10_000)
    pdf = helpers.make_pdf_bytes(["normal page"])  # 200x200 * 2x = 160,000 px > 10,000

    observed_sizes = []

    import ocr_adapter
    orig_preprocess = ocr_adapter.preprocess_image_memory

    def record_size(img):
        observed_sizes.append((img.shape[1], img.shape[0]))
        return orig_preprocess(img)

    monkeypatch.setattr(ocr_adapter, "preprocess_image_memory", record_size)

    resp = test_client.post(
        "/api/ocr/extract",
        files={"file": ("huge_page.pdf", pdf, "application/pdf")},
    )
    assert resp.status_code == 200
    assert len(observed_sizes) == 1
    w, h = observed_sizes[0]
    assert w * h <= 10_500  # scaled down to ~100x100 before preprocessing
    assert len(fake_model.calls) == 1
    assert list(temp_dir.iterdir()) == []


def test_oversized_image_dimensions_are_refused_before_loading(client, monkeypatch):
    test_client, _adapter, fake_model, temp_dir = client
    monkeypatch.setattr(config.settings, "max_page_pixels", 500)
    png = helpers.make_png_bytes(size=(32, 32))  # 1024 px > 500

    import ocr_adapter

    def should_not_decode(*args, **kwargs):
        raise AssertionError("the image was opened before checking its dimensions")

    monkeypatch.setattr(ocr_adapter.cv2, "imdecode", should_not_decode)

    resp = test_client.post(
        "/api/ocr/extract",
        files={"file": ("huge.png", png, "image/png")},
    )
    assert resp.status_code == 413
    assert "too large" in resp.json()["detail"].lower()
    assert fake_model.calls == []
    assert list(temp_dir.iterdir()) == []


@pytest.mark.parametrize("folder", ["Jürgen", "Šimková", "書類"])
@pytest.mark.parametrize("name, data", [("a.png", helpers.make_png_bytes()), ("a.pdf", helpers.make_pdf_bytes())])
def test_the_app_works_in_a_folder_with_any_letters(client, monkeypatch, tmp_path, folder, name, data):
    test_client, _adapter, fake_model, _temp_dir = client
    monkeypatch.setattr(config.settings, "temp_dir", tmp_path / folder)
    assert test_client.post("/api/ocr/extract", files={"file": (name, data)}).status_code == 200
    assert len(fake_model.calls) == 1


@pytest.mark.parametrize("kind", [".bmp", ".tiff", ".jp2", ".gif", ".ppm"])
def test_another_kind_of_picture_is_refused_whatever_its_name(client, kind):
    """The size check only knows PNG, JPEG and WebP. OpenCV would open these too, at any size."""
    test_client, _adapter, fake_model, _temp_dir = client
    _ok, picture = cv2.imencode(kind, np.full((40, 40, 3), 200, np.uint8))
    resp = test_client.post("/api/ocr/extract", files={"file": ("scan.jpg", picture.tobytes())})
    assert resp.status_code == 400
    assert "isn't really a PNG, JPEG or WebP" in resp.json()["detail"]
    assert fake_model.calls == []


@pytest.mark.parametrize("kind", [".png", ".jpg", ".webp"])
def test_the_name_of_a_picture_can_have_the_wrong_ending(client, kind):
    test_client, _adapter, fake_model, _temp_dir = client
    _ok, picture = cv2.imencode(kind, np.full((40, 40, 3), 200, np.uint8))
    assert test_client.post("/api/ocr/extract", files={"file": ("scan.jpg", picture.tobytes())}).status_code == 200
    assert len(fake_model.calls) == 1


@pytest.mark.parametrize("endpoint", ["/api/ocr/analyze", "/api/ocr/extract", "/api/ocr/process"])
def test_damaged_pdf_returns_clear_400_without_leaking_path(client, endpoint):
    test_client, _adapter, _model, temp_dir = client
    resp = test_client.post(endpoint, files={"file": ("broken.pdf", b"not a real pdf", "application/pdf")})
    assert resp.status_code == 400
    assert resp.json()["detail"] == "This PDF is damaged or empty."
    assert str(temp_dir) not in resp.text
    assert list(temp_dir.iterdir()) == []


@pytest.mark.parametrize("endpoint", ["/api/ocr/analyze", "/api/ocr/extract", "/api/ocr/process"])
def test_password_protected_pdf_returns_clear_400(client, endpoint):
    test_client, _adapter, _model, temp_dir = client
    locked = _make_encrypted_pdf_bytes()
    resp = test_client.post(endpoint, files={"file": ("locked.pdf", locked, "application/pdf")})
    assert resp.status_code == 400
    assert "password" in resp.json()["detail"].lower()
    assert list(temp_dir.iterdir()) == []


def test_uppercase_pdf_extension_is_accepted_by_analyze(client):
    test_client, _adapter, _model, temp_dir = client
    pdf = helpers.make_pdf_bytes(["Hello from uppercase filename"])
    resp = test_client.post("/api/ocr/analyze", files={"file": ("SCAN.PDF", pdf, "application/pdf")})
    assert resp.status_code == 200
    assert resp.json()["page_count"] == 1
    assert list(temp_dir.iterdir()) == []
