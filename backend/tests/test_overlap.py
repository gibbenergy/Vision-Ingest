"""OCR locking, Stop cancellation, and reload handling."""
import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import helpers
import ocr_adapter


def test_two_jobs_reading_at_the_same_moment_keep_their_own_text(client):
    """The shared lock makes concurrent OCR jobs take turns cleanly."""
    test_client, _adapter, model, _temp_dir = client
    first_is_reading = threading.Event()
    overlap_detected = False
    active = 0
    guard = threading.Lock()

    def reader(page):
        nonlocal active, overlap_detected
        with guard:
            active += 1
            if active > 1:
                overlap_detected = True
            call_no = len(model.calls)
        if call_no == 1:
            first_is_reading.set()
            time.sleep(0.15)
            result = "FIRST"
        else:
            result = "SECOND"
        with guard:
            active -= 1
        return result

    def send(name):
        response = test_client.post("/api/ocr/extract", files={"file": (name, helpers.make_pdf_bytes(["x"]))})
        return response.json().get("markdown")

    model.reader = reader
    with ThreadPoolExecutor() as pool:
        first = pool.submit(send, "first.pdf")
        assert first_is_reading.wait(5), "the first job never started"
        second = pool.submit(send, "second.pdf")

    assert not overlap_detected, "two OCR jobs ran inference at the same time"
    assert (first.result(), second.result()) == ("FIRST", "SECOND")


def test_unload_waits_for_active_ocr_job(client):
    """Calling /api/ocr/unload during OCR must wait for the lock instead of crashing the job."""
    test_client, adapter, model, _temp_dir = client
    started = threading.Event()

    def slow_reader(page):
        started.set()
        time.sleep(0.15)
        assert adapter.reader is not None, "model was unloaded while OCR was running"
        return "DONE"

    model.reader = slow_reader
    with ThreadPoolExecutor() as pool:
        job = pool.submit(
            test_client.post,
            "/api/ocr/extract",
            files={"file": ("doc.pdf", helpers.make_pdf_bytes(["x"]))},
        )
        assert started.wait(5)
        unload = pool.submit(test_client.post, "/api/ocr/unload")

    assert job.result().status_code == 200
    assert job.result().json()["markdown"] == "DONE"
    assert unload.result().status_code == 200
    assert not adapter.is_loaded()


def test_cancel_stops_multipage_pdf_before_next_page(client):
    """Posting /api/ocr/cancel stops an active multi-page OCR job before the remaining pages."""
    test_client, _adapter, model, _temp_dir = client
    page1_started = threading.Event()
    proceed = threading.Event()

    def slow_reader(page):
        if len(model.calls) == 1:
            page1_started.set()
            proceed.wait(5)
        return f"Page {len(model.calls)}"

    model.reader = slow_reader
    pdf = helpers.make_pdf_bytes(["p1", "p2", "p3", "p4", "p5"])

    with ThreadPoolExecutor() as pool:
        job = pool.submit(test_client.post, "/api/ocr/extract", files={"file": ("five.pdf", pdf)})
        assert page1_started.wait(5)
        cancel = test_client.post("/api/ocr/cancel")
        assert cancel.status_code == 200
        proceed.set()

    assert job.result().status_code == 499
    assert len(model.calls) == 1, f"expected stop after page 1, but ran {len(model.calls)} pages"


def test_stop_reaches_the_page_that_is_being_read(client):
    """The model asks after every word whether to stop, so Stop doesn't wait for the end of the page."""
    test_client, _adapter, model, _temp_dir = client
    reading = threading.Event()

    def reader(page):
        reading.set()
        end = time.monotonic() + 5
        while not model.stopped() and time.monotonic() < end:
            time.sleep(0.01)
        return "half a page"

    model.reader = reader
    with ThreadPoolExecutor() as pool:
        job = pool.submit(test_client.post, "/api/ocr/extract", files={"file": ("a.png", helpers.make_png_bytes())})
        assert reading.wait(5)
        assert not model.stopped()
        start = time.monotonic()
        test_client.post("/api/ocr/cancel")
        assert job.result().status_code == 499
    assert time.monotonic() - start < 1


def test_disconnect_check_stops_before_next_page(client):
    """Direct is_cancelled callback (request.is_disconnected) stops before the next page."""
    _test_client, adapter, model, temp_dir = client
    pdf_path = temp_dir / "three.pdf"
    pdf_path.write_bytes(helpers.make_pdf_bytes(["p1", "p2", "p3"]))

    disconnected = False

    def reader(page):
        nonlocal disconnected
        disconnected = True
        return "page 1"

    async def is_disconnected():
        return disconnected

    model.reader = reader
    with pytest.raises(ocr_adapter.JobCancelledError):
        asyncio.run(adapter.extract_markdown(pdf_path, is_cancelled=is_disconnected))
    assert len(model.calls) == 1


def test_cancel_during_single_page_ocr_skips_ai_step(client, monkeypatch):
    """Pressing Stop while the only page is being read must not start the AI step."""
    test_client, _adapter, model, _temp_dir = client
    ocr_started = threading.Event()
    proceed = threading.Event()
    ai_called = False

    def slow_reader(page):
        ocr_started.set()
        proceed.wait(5)
        return "Only page text"

    def spy_chat(**kwargs):
        nonlocal ai_called
        ai_called = True
        return {"message": {"content": '{"invoice_number": "INV-1"}'}}

    model.reader = slow_reader
    helpers.use_ollama(monkeypatch, spy_chat)

    with ThreadPoolExecutor() as pool:
        job = pool.submit(
            test_client.post,
            "/api/ocr/process",
            params={"llm_model": "made-up-model", "template": "invoice"},
            files={"file": ("one.png", helpers.make_png_bytes(), "image/png")},
        )
        assert ocr_started.wait(5)
        assert test_client.post("/api/ocr/cancel").status_code == 200
        proceed.set()

    assert job.result().status_code == 499
    assert not ai_called, "AI step started even though Stop was pressed during OCR"


def test_cancel_aborts_running_ai_step_immediately(client, monkeypatch):
    """Pressing Stop while Ollama is answering aborts the in-flight AI step immediately."""
    test_client, _adapter, _model, _temp_dir = client
    ai_started = threading.Event()
    ai_cancelled = threading.Event()

    async def hanging_chat(**kwargs):
        ai_started.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            ai_cancelled.set()
            raise

    helpers.use_ollama(monkeypatch, hanging_chat)

    with ThreadPoolExecutor() as pool:
        job = pool.submit(
            test_client.post,
            "/api/llm/parse",
            json={"markdown": "Invoice #1", "template": "invoice"},
        )
        assert ai_started.wait(5)
        start = time.monotonic()
        assert test_client.post("/api/ocr/cancel").status_code == 200
        resp = job.result(timeout=5)
        elapsed = time.monotonic() - start

    assert resp.status_code == 499
    assert ai_cancelled.is_set()
    assert elapsed < 1.0, f"AI step took {elapsed:.2f}s to cancel"


def test_cancel_stops_queued_document_waiting_for_lock(client):
    """If a second document is waiting its turn when Stop is pressed, it must not run either."""
    test_client, _adapter, model, _temp_dir = client
    first_started = threading.Event()
    proceed = threading.Event()

    def slow_reader(page):
        if len(model.calls) == 1:
            first_started.set()
            proceed.wait(5)
        return "text"

    model.reader = slow_reader
    pdf = helpers.make_pdf_bytes(["p1", "p2"])

    with ThreadPoolExecutor() as pool:
        first = pool.submit(test_client.post, "/api/ocr/extract", files={"file": ("first.pdf", pdf)})
        assert first_started.wait(5)
        second = pool.submit(test_client.post, "/api/ocr/extract", files={"file": ("second.pdf", pdf)})
        # Give the second request time to queue up on the lock
        time.sleep(0.15)
        assert test_client.post("/api/ocr/cancel").status_code == 200
        proceed.set()

    assert first.result().status_code == 499
    assert second.result().status_code == 499
    assert len(model.calls) == 1, f"queued document ran OCR after Stop ({len(model.calls)} calls)"


@pytest.mark.parametrize("endpoint", ["/api/ocr/extract", "/api/ocr/process"])
def test_failed_model_reload_returns_503_with_clear_message(client, monkeypatch, endpoint):
    """If reloading the OCR model fails, return 503 with a clear message."""
    test_client, adapter, _model, _temp_dir = client
    assert test_client.post("/api/ocr/unload").status_code == 200
    monkeypatch.setattr(adapter, "load_model", lambda: False)

    resp = test_client.post(
        endpoint,
        files={"file": ("a.png", helpers.make_png_bytes(), "image/png")},
    )
    assert resp.status_code == 503
    assert "model" in resp.json()["detail"].lower()


def test_health_stays_responsive_while_model_is_reloading(client, monkeypatch):
    """Reloading the model runs in a worker thread so /api/health keeps answering."""
    test_client, adapter, model, _temp_dir = client
    assert test_client.post("/api/ocr/unload").status_code == 200

    loading = threading.Event()
    finish_load = threading.Event()

    def slow_load():
        loading.set()
        finish_load.wait(5)
        adapter.reader = model
        return True

    monkeypatch.setattr(adapter, "load_model", slow_load)

    with ThreadPoolExecutor() as pool:
        job = pool.submit(
            test_client.post,
            "/api/ocr/extract",
            files={"file": ("a.png", helpers.make_png_bytes(), "image/png")},
        )
        assert loading.wait(5)
        start = time.monotonic()
        health = test_client.get("/api/health")
        elapsed = time.monotonic() - start
        finish_load.set()

    assert health.status_code == 200
    assert elapsed < 0.25, f"/api/health blocked for {elapsed:.2f}s while model loaded"
    assert job.result().status_code == 200
