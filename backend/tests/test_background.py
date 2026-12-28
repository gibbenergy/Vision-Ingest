"""The server keeps answering while the pages of a PDF are being prepared."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import helpers
import ocr_adapter


def test_the_hardware_display_keeps_updating(client, monkeypatch):
    test_client, _adapter, _model, _temp_dir = client
    preparing = threading.Event()
    prepare = ocr_adapter.preprocess_image_memory

    def slow_prepare(page):
        preparing.set()
        time.sleep(0.2)
        return prepare(page)

    monkeypatch.setattr(ocr_adapter, "preprocess_image_memory", slow_prepare)
    pdf = helpers.make_pdf_bytes([f"page {number}" for number in range(10)])
    with ThreadPoolExecutor() as pool:
        job = pool.submit(test_client.post, "/api/ocr/extract", files={"file": ("ten.pdf", pdf)})
        assert preparing.wait(10)
        waits = []
        while not job.done():
            start = time.monotonic()
            assert test_client.get("/api/health").status_code == 200
            waits.append(time.monotonic() - start)
    assert job.result().json()["metadata"]["page_count"] == 10
    assert len(waits) > 10 and max(waits) < 0.15, f"{len(waits)} answers, slowest {max(waits):.2f} s"
