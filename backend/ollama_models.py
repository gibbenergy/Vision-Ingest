"""Lets you choose an AI model from Ollama's website and download it into Ollama."""
import asyncio
import html
import re
import time
from datetime import datetime, timedelta, timezone

import httpx
import ollama
from loguru import logger

from logs import log_failure

LIBRARY = "https://ollama.com/library?sort=popular"
MANIFEST = "https://registry.ollama.ai/v2/library/{}/manifests/{}"

MODEL_NAME = re.compile(r"\w[\w.-]*(/\w[\w.-]*){0,2}(:\w[\w.-]*)?", re.ASCII)
SIZE = re.compile(r"e?\d+(\.\d+)?[bm]|\d+x\d+b")  # such as 8b, 270m, e4b or 8x7b

GB = 1024 ** 3
OCR_MODEL = 4 * GB  # graphics memory it uses while it's loaded, measured
OTHER_PROGRAMS = 3 * GB  # Windows, the browser and so on


class ModelError(Exception):
    """The list or the download failed. The message is shown to the user."""


def read_library(page: str, now: datetime) -> list[dict]:
    """The models on Ollama's page that suit this app and are current, the most popular one first."""
    models = []
    for item in re.findall(r"<li\b.*?</li>", page, re.DOTALL):
        name = re.search(r'href="/library/([\w.-]+)"', item)
        updated = re.search(r'title="(\w{3} \d{1,2}, \d{4}) [^"]*UTC"', item)
        if not name or not updated:
            continue
        updated = datetime.strptime(updated[1], "%b %d, %Y").replace(tzinfo=timezone.utc)
        labels = [html.unescape(text).strip() for text in re.findall(r"<span[^>]*>([^<]*)</span>", item)]
        sizes = [label for label in labels if SIZE.fullmatch(label)]
        # Embedding models only compare texts. Without a size it's a special or a cloud model.
        if not sizes or "embedding" in labels or now - updated > timedelta(days=365):
            continue
        about = re.search(r"<p\b[^>]*>([^<]*)</p>", item)
        models.append({
            "name": name[1],
            "about": html.unescape(about[1]).strip() if about else "",
            "downloads": labels[labels.index("Pulls") - 1] if "Pulls" in labels else "",
            "updated": updated.strftime("%b %Y"),
            "sizes": sizes,
        })
    return models


class Library:
    """Ollama's list of models. Only asked for when you open it, and then kept for an hour."""

    def __init__(self):
        self._models: list[dict] = []
        self._read_at = float("-inf")

    async def models(self) -> list[dict]:
        if time.monotonic() - self._read_at > 3600:
            async with httpx.AsyncClient(timeout=15, follow_redirects=True) as web:
                try:
                    page = await web.get(LIBRARY)
                    page.raise_for_status()
                except httpx.HTTPError as e:
                    log_failure("Ollama's list of models couldn't be opened", e)
                    raise ModelError("Ollama's list of models can't be reached. Are you online?")
                models = read_library(page.text, datetime.now(timezone.utc))[:30]
                if not models:
                    logger.error("Ollama's list of models has a different layout now")
                    raise ModelError("Ollama's list of models can't be read any more. You can still type a name below.")
                await self._add_download_sizes(web, models)
            self._models, self._read_at = models, time.monotonic()
        return self._models

    async def _add_download_sizes(self, web: httpx.AsyncClient, models: list[dict]):
        few_at_once = asyncio.Semaphore(8)

        async def look_up(name: str, size: str) -> dict:
            async with few_at_once:
                try:
                    manifest = (await web.get(MANIFEST.format(name, size))).raise_for_status().json()
                    total = sum(layer["size"] for layer in manifest["layers"])
                except (httpx.HTTPError, KeyError, ValueError):
                    total = None  # shown without a size
            return {"name": f"{name}:{size}", "label": size, "bytes": total}

        for model in models:
            model["sizes"] = [asyncio.create_task(look_up(model["name"], size)) for size in model["sizes"]]
        for model in models:
            model["sizes"] = [await task for task in model["sizes"]]


def fit(size: int | None, graphics_memory: int, memory: int) -> str | None:
    """How well a model runs here: in 'every' mode, in 'batch' and Low VRAM mode, 'slow', or 'no'."""
    if not size or not graphics_memory:
        return None
    needed = size * 1.1 + GB  # the model, and room for your document
    if needed <= graphics_memory - OTHER_PROGRAMS - OCR_MODEL:
        return "every"
    if needed <= graphics_memory - OTHER_PROGRAMS:
        return "batch"
    return "slow" if needed <= (graphics_memory + memory) * 0.8 else "no"


class Download:
    """Downloads one model at a time. It goes on when you close or reload the page."""

    def __init__(self):
        self.name = ""
        self.state = "idle"  # idle, running, finished, failed or stopped
        self.problem = ""
        self._parts: dict[str, tuple[int, int]] = {}
        self._task: asyncio.Task | None = None

    def status(self) -> dict:
        return {
            "name": self.name,
            "state": self.state,
            "problem": self.problem,
            "done": sum(done for done, _ in self._parts.values()),
            "total": sum(total for _, total in self._parts.values()),
        }

    def start(self, name: str):
        if self.state == "running":
            raise ModelError(f"{self.name} is still being downloaded.")
        if not MODEL_NAME.fullmatch(name):
            raise ModelError("This isn't the name of a model. An example is gpt-oss:20b")
        if name.lower().endswith("cloud"):
            raise ModelError("Cloud models run on Ollama's servers. Your documents would leave this computer.")
        self.name, self.state, self.problem, self._parts = name, "running", "", {}
        self._task = asyncio.create_task(self._run())

    def stop(self):
        if self.state == "running":
            self.state = "stopped"
            self._task.cancel()  # Ollama keeps what it has, so the next time it continues from there

    async def _run(self):
        try:
            client = ollama.AsyncClient(timeout=httpx.Timeout(600, connect=5))
            async for step in await client.pull(self.name, stream=True):
                if step.digest and step.total:
                    self._parts[step.digest] = (step.completed or 0, step.total)
            self.state = "finished"
        except Exception as e:
            if self.state != "running" or self._task is not asyncio.current_task():
                return  # it was stopped, and only closing the connection failed
            log_failure("The AI model couldn't be downloaded", e)
            self.state, self.problem = "failed", self._explain(e)

    @staticmethod
    def _explain(error: Exception) -> str:
        if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout, ConnectionError)):
            return "Ollama isn't running. Start it first."
        if isinstance(error, ollama.ResponseError):
            if "newer version" in error.error:
                return "This model needs a newer version of Ollama. Update Ollama first."
            if "does not exist" in error.error or "not found" in error.error:
                return "Ollama doesn't have a model with this name."
            return f"Ollama couldn't download it: {error.error}"
        return "The download was interrupted. Try again, and it continues where it stopped."


library = Library()
download = Download()
