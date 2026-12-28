"""Choosing an AI model on the page and downloading it. Nothing here uses the internet or Ollama."""
import asyncio
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import ollama
import pytest

import ollama_models
from ollama_models import GB, Download, Library, fit, read_library


def entry(name, updated, *labels):
    spans = "".join(f"<span >{label}</span>" for label in labels)
    return f"""<li class="x"><a href="/library/{name}"><h2><span class="y">{name}</span></h2><p class="z">About {name} &amp; more</p>
        {spans}<span >5M</span><span>&nbsp;Pulls</span><span title="{updated} 3:23 PM UTC"><span>Updated</span></span></a></li>"""


PAGE = "<ul>" + "".join([
    entry("good", "Oct 9, 2026", "tools", "cloud", "8b", "e4b", "270m"),
    entry("old", "Jul 2, 2024", "8b"),
    entry("compares-texts", "Oct 9, 2026", "embedding", "8b"),
    entry("only-cloud", "Oct 9, 2026", "tools", "cloud"),
    entry("huge", "Dec 1, 2026", "405b"),
]) + "</ul>"


def test_the_list_only_has_current_models_that_suit_the_app():
    models = read_library(PAGE, datetime(2026, 12, 26, tzinfo=timezone.utc))
    assert [model["name"] for model in models] == ["good", "huge"]
    assert models[0] == {
        "name": "good", "about": "About good & more", "downloads": "5M", "updated": "Oct 2026", "sizes": ["8b", "e4b", "270m"],
    }


@pytest.mark.parametrize("size, expected", [(13, "every"), (23, "batch"), (40, "slow"), (400, "no"), (None, None)])
def test_what_fits_on_a_32_gb_card(size, expected):
    assert fit(size and size * GB, 32 * GB, 64 * GB) == expected


@pytest.fixture
def website(client, monkeypatch):
    """A stand-in for Ollama's website. `website.page` is its list; every 8b model is 5 GB and every 405b one is 400 GB."""
    site = SimpleNamespace(client=client[0], page=PAGE, asked=[])

    def answer(request):
        site.asked.append(request.url.path)
        if site.page is None:
            raise httpx.ConnectError("no internet")
        if request.url.path == "/library":
            return httpx.Response(200, text=site.page)
        size = {"8b": 5, "405b": 400}.get(request.url.path.rsplit("/", 1)[1])
        return httpx.Response(200, json={"layers": [{"size": size * GB}, {"size": 100}]}) if size else httpx.Response(404)

    real = httpx.AsyncClient
    monkeypatch.setattr(ollama_models.httpx, "AsyncClient", lambda **options: real(transport=httpx.MockTransport(answer), **options))
    monkeypatch.setattr(ollama_models, "library", Library())
    monkeypatch.setattr(ollama_models, "datetime", type("Day", (datetime,), {"now": classmethod(lambda cls, tz: datetime(2026, 12, 26, tzinfo=tz))}))
    monkeypatch.setattr("main.hardware_info", lambda: {"vram_total": 32 * 1024, "ram_total": 64 * 1024})
    return site


def test_the_page_gets_names_sizes_and_what_fits(website):
    models = website.client.get("/api/ollama/library").json()["models"]
    assert [model["name"] for model in models] == ["good"], "a model that can't run here is left out"
    assert models[0]["sizes"][0] == {"name": "good:8b", "label": "8b", "bytes": 5 * GB + 100, "fit": "every"}
    assert models[0]["sizes"][1] == {"name": "good:e4b", "label": "e4b", "bytes": None, "fit": None}


def test_the_website_is_asked_once_and_only_when_needed(website):
    assert website.asked == []
    website.client.get("/api/ollama/library")
    count = len(website.asked)
    website.client.get("/api/ollama/library")
    assert len(website.asked) == count > 0


@pytest.mark.parametrize("page, reason", [(None, "Are you online?"), ("<html>new layout</html>", "can't be read any more")])
def test_a_missing_list_gives_a_clear_reason(website, page, reason):
    website.page = page
    response = website.client.get("/api/ollama/library")
    assert response.status_code == 502
    assert reason in response.json()["detail"]


@pytest.fixture
def downloads(client, monkeypatch):
    """A stand-in for the download in Ollama: `steps` are its messages, and an error in it is raised."""
    made = SimpleNamespace(client=client[0], steps=[], asked=[], closed=False)

    class Ollama:
        def __init__(self, **options):
            pass

        async def pull(self, name, stream):
            made.asked.append(name)

            async def messages():
                try:
                    for step in made.steps:
                        if isinstance(step, Exception):
                            raise step
                        if step == "wait":
                            await asyncio.sleep(30)
                        else:
                            yield ollama.ProgressResponse(**step)
                finally:
                    made.closed = True
            return messages()

    monkeypatch.setattr(ollama_models.ollama, "AsyncClient", Ollama)
    monkeypatch.setattr(ollama_models, "download", Download())

    def until(state):
        deadline = time.monotonic() + 5
        while (status := made.client.get("/api/ollama/download").json())["state"] != state:
            assert time.monotonic() < deadline, status
            time.sleep(0.01)
        return status

    made.start = lambda name: made.client.post("/api/ollama/download", json={"name": name})
    made.until = until
    return made


def test_a_download_adds_up_all_its_parts(downloads):
    assert downloads.client.get("/api/ollama/download").json()["state"] == "idle"
    downloads.steps = [
        {"status": "pulling manifest"},
        {"status": "pulling a", "digest": "a", "total": 900},
        {"status": "pulling a", "digest": "a", "total": 900, "completed": 900},
        {"status": "pulling b", "digest": "b", "total": 100, "completed": 50},
        {"status": "success"},
    ]
    assert downloads.start(" good:8b ").status_code == 200
    status = downloads.until("finished")
    assert (status["name"], status["done"], status["total"]) == ("good:8b", 950, 1000)


def test_stopping_ends_the_download_in_ollama_and_another_can_start(downloads):
    downloads.steps = [{"status": "pulling a", "digest": "a", "total": 900, "completed": 10}, "wait"]
    downloads.start("good:8b")
    while downloads.until("running")["done"] != 10:
        time.sleep(0.01)
    busy = downloads.start("other:8b")
    assert (busy.status_code, busy.json()["detail"]) == (400, "good:8b is still being downloaded.")

    downloads.client.post("/api/ollama/download/stop")
    downloads.until("stopped")
    assert downloads.closed
    downloads.steps = [{"status": "success"}]
    downloads.start("other:8b")
    assert downloads.until("finished")["name"] == "other:8b"


def test_a_stopped_download_that_ends_badly_does_not_spoil_the_next_one(monkeypatch):
    class Client:
        def __init__(self, **_options):
            pass

        async def pull(self, name, stream):
            async def steps():
                try:
                    yield SimpleNamespace(digest="a", total=10, completed=1)
                    await asyncio.sleep(60)
                finally:
                    if name == "first:1b":
                        raise OSError("the connection couldn't be closed")
            return steps()

    async def stop_and_start_another():
        download = Download()
        download.start("first:1b")
        await asyncio.sleep(0.01)
        download.stop()
        await asyncio.sleep(0.01)
        after_stop = download.status()["state"]
        download.start("first:1b")
        await asyncio.sleep(0.01)
        download.stop()
        download.start("second:1b")
        await asyncio.sleep(0.01)
        after_next = download.status()
        download.stop()
        return after_stop, after_next["name"], after_next["state"]

    monkeypatch.setattr(ollama_models.ollama, "AsyncClient", Client)
    assert asyncio.run(stop_and_start_another()) == ("stopped", "second:1b", "running")


@pytest.mark.parametrize("name", ["", "two words", "../../secret", "https://example.com/x", "a:b:c", "gpt-oss:120b-cloud", "x:cloud"])
def test_wrong_names_and_cloud_models_are_refused(downloads, name):
    response = downloads.start(name)
    assert response.status_code == 400
    assert ("leave this computer" in response.json()["detail"]) == name.endswith("cloud")
    assert downloads.asked == []


@pytest.mark.parametrize("error, reason", [
    (ConnectionError(), "Ollama isn't running"),
    (httpx.ConnectError(""), "Ollama isn't running"),
    (httpx.ReadError(""), "continues where it stopped"),
    (ollama.ResponseError("pull model manifest: file does not exist"), "doesn't have a model with this name"),
    (ollama.ResponseError("this model requires a newer version of Ollama"), "Update Ollama first"),
    (ollama.ResponseError("no space left"), "Ollama couldn't download it: no space left"),
])
def test_a_failed_download_gives_a_clear_reason(downloads, error, reason):
    downloads.steps = [error]
    downloads.start("good:8b")
    assert reason in downloads.until("failed")["problem"]
