"""Runs the OCR step: opens a document, and has its pages read one at a time."""
import asyncio
import gc
import math
import struct
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional
import torch
from loguru import logger
import cv2
import numpy as np
import pypdfium2 as pdfium
from pypdfium2.raw import FPDF_ERR_PASSWORD

from config import OCR_MODELS, settings
from logs import log_failure
from models import OCRMetadata, PDFAnalysis
from preprocessor import preprocess_image_memory


# Pages of a PDF become pictures with twice as many pixels as they have points, about 144 per inch
PDF_SCALE = 2.0

# All PDF work happens on this one thread, because the PDF package can't handle several at once
_pdf_thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pdf")


async def in_background(work, *args):
    """Do slow PDF work without keeping the server from answering other requests."""
    return await asyncio.get_running_loop().run_in_executor(_pdf_thread, work, *args)


class InvalidDocumentError(ValueError):
    """Raised when an uploaded PDF/image is damaged, empty, locked, or exceeds limits."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _read_image_dimensions(image_path: Path) -> Optional[tuple[int, int]]:
    """Read (width, height) from PNG, JPEG, or WebP headers without decoding pixel data."""
    with open(image_path, "rb") as f:
        header = f.read(30)
        if len(header) >= 24 and header[:8] == b"\x89PNG\r\n\x1a\n" and header[12:16] == b"IHDR":
            w, h = struct.unpack(">II", header[16:24])
            return w, h

        if len(header) >= 30 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
            chunk = header[12:16]
            if chunk == b"VP8X":
                w = int.from_bytes(header[24:27], "little") + 1
                h = int.from_bytes(header[27:30], "little") + 1
                return w, h
            if chunk == b"VP8 " and header[23:26] == b"\x9d\x01\x2a":
                w, h = struct.unpack("<HH", header[26:30])
                return w & 0x3FFF, h & 0x3FFF
            if chunk == b"VP8L" and header[20:21] == b"\x2f":
                bits = struct.unpack("<I", header[21:25])[0]
                return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1

        if header[:2] == b"\xff\xd8":
            f.seek(2)
            while True:
                b = f.read(1)
                if not b:
                    break
                while b != b"\xff":
                    b = f.read(1)
                    if not b:
                        return None
                while b == b"\xff":
                    b = f.read(1)
                    if not b:
                        return None
                marker = b[0]
                if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                    continue
                seg_len_bytes = f.read(2)
                if len(seg_len_bytes) < 2:
                    break
                seg_len = struct.unpack(">H", seg_len_bytes)[0]
                if seg_len < 2:
                    break
                if (0xC0 <= marker <= 0xCF) and marker not in (0xC4, 0xC8, 0xCC):
                    sof = f.read(5)
                    if len(sof) < 5:
                        break
                    h, w = struct.unpack(">HH", sof[1:5])
                    return w, h
                f.seek(seg_len - 2, 1)
    return None


def _read_image(image_path: Path) -> Optional[np.ndarray]:
    """Like cv2.imread, which can't open a file in a folder with letters such as "ü" in its name."""
    return cv2.imdecode(np.fromfile(image_path, dtype=np.uint8), cv2.IMREAD_COLOR)


def _open_pdf(pdf_path: Path) -> pdfium.PdfDocument:
    """Open a PDF and raise InvalidDocumentError for damaged, locked, empty, or oversized files."""
    try:
        doc = pdfium.PdfDocument(pdf_path)
        doc.init_forms()  # otherwise what was typed into a form is missing on the pages
    except pdfium.PdfiumError as e:
        if e.err_code == FPDF_ERR_PASSWORD:
            raise InvalidDocumentError(
                "This PDF is password-protected. Please unlock it before uploading.",
                status_code=400,
            ) from e
        log_failure("A PDF couldn't be opened", e)
        raise InvalidDocumentError("This PDF is damaged or empty.", status_code=400) from e

    page_count = len(doc)
    if page_count == 0:
        doc.close()
        raise InvalidDocumentError("This PDF is damaged or empty.", status_code=400)

    if page_count > settings.max_pages:
        doc.close()
        raise InvalidDocumentError(
            f"This PDF has {page_count} pages. The limit is {settings.max_pages} pages.",
            status_code=413,
        )

    return doc


class ModelUnavailableError(RuntimeError):
    """Raised when the OCR model cannot be loaded."""


class JobCancelledError(RuntimeError):
    """Raised when the client disconnects or cancels an active OCR job."""


class OCRAdapter:
    """The "Eyes" step: from a PDF or picture to its text. page_reader.py has the models."""

    def __init__(self):
        """Initialize the OCR adapter."""
        self.reader = None
        self._loading = False
        self._failed = False
        self.device = settings.device if torch.cuda.is_available() else "cpu"
        self._lock: Optional[asyncio.Lock] = None
        self._lock_loop: Optional[asyncio.AbstractEventLoop] = None
        self._cancel_generation = 0
        self._active_tasks: set[asyncio.Task] = set()
        logger.info(f"The OCR model will run on: {self.device}")

    def _get_lock(self) -> asyncio.Lock:
        """Return the asyncio.Lock for the currently running event loop."""
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock = asyncio.Lock()
            self._lock_loop = loop
        return self._lock

    @property
    def cancel_generation(self) -> int:
        """Monotonic counter incremented on every /api/ocr/cancel request."""
        return self._cancel_generation

    def register_cancellable_task(self, task: asyncio.Task) -> None:
        """Track an active async step (such as Ollama chat) so Stop can cancel it immediately."""
        self._active_tasks.add(task)
        task.add_done_callback(self._active_tasks.discard)

    def request_cancel(self) -> None:
        """Cancel all running and queued OCR/LLM jobs started before this Stop."""
        self._cancel_generation += 1
        for task in list(self._active_tasks):
            if not task.done():
                task.cancel()
        
    def load_model(self) -> bool:
        """Load the OCR model. If that fails, the server window shows why."""
        # complete.txt is written after the whole download, see get_model.py
        missing = [name for name in OCR_MODELS if not (settings.models_dir / name / "complete.txt").exists()]
        if missing:
            logger.error(f"Not completely downloaded: {', '.join(missing)}. Run start.bat, which downloads the rest.")
            return False
        try:
            from page_reader import PageReader  # takes seconds, so only when it's needed
            self.reader = PageReader(settings.models_dir, self.device)
        except Exception:
            logger.exception("The OCR model couldn't be loaded")
            return False
        logger.info(f"The OCR model is loaded on {self.device}")
        return True
    
    def is_loaded(self) -> bool:
        """Check if model is loaded."""
        return self.reader is not None
    
    @property
    def state(self) -> str:
        """For the page: ready, loading, failed, or away while the AI model needs the graphics memory."""
        if self.is_loaded():
            return "ready"
        return "loading" if self._loading else "failed" if self._failed else "away"
    
    async def _load(self) -> bool:
        """Load the OCR model in a worker thread, so the server keeps answering."""
        self._loading = True
        try:
            self._failed = not await asyncio.to_thread(self.load_model)
        finally:
            self._loading = False
        return not self._failed
    
    def _render_page(self, doc: pdfium.PdfDocument, page_num: int) -> np.ndarray:
        """Turn one PDF page into a cleaned-up picture, no larger than max_page_pixels."""
        try:
            page = doc[page_num]
            width, height = page.get_size()
            scale = PDF_SCALE
            if width * height > 0:
                scale = min(scale, math.sqrt(settings.max_page_pixels / (width * height)))
            bitmap = page.render(scale=scale)
        except pdfium.PdfiumError as e:
            log_failure("A page of a PDF couldn't be opened", e)
            raise InvalidDocumentError(f"Page {page_num + 1} of this PDF is damaged.", status_code=400) from e
        img = bitmap.to_numpy().copy()  # the package reuses its own memory. The colours are BGR, like in OpenCV
        # Closed here and not later by Python itself, because that could happen on another thread
        bitmap.close()
        page.close()
        return preprocess_image_memory(img)
    
    async def analyze_pdf(self, pdf_path: Path) -> PDFAnalysis:
        """Analyze PDF to determine if OCR is needed."""
        return await in_background(self._analyze_pdf, pdf_path)
    
    def _analyze_pdf(self, pdf_path: Path) -> PDFAnalysis:
        doc = _open_pdf(pdf_path)
        try:
            page_count = len(doc)
            text = doc[0].get_textpage().get_text_bounded()
            text_length = len(text.strip())
            extractability_score = min(1.0, text_length / 1000)
            requires_ocr = extractability_score < 0.3
            pdf_type = "scanned" if requires_ocr else "text"
            estimated_time = page_count * (8000 if requires_ocr else 500)

            return PDFAnalysis(
                pdf_type=pdf_type,
                requires_ocr=requires_ocr,
                page_count=page_count,
                estimated_time_ms=estimated_time,
                text_extractability_score=extractability_score
            )
        except InvalidDocumentError:
            raise
        except Exception as e:
            log_failure("A PDF couldn't be checked", e)
            raise InvalidDocumentError("This PDF is damaged or empty.", status_code=400) from e
        finally:
            doc.close()
    
    async def ensure_loaded(self) -> None:
        """Load the OCR model if it isn't already loaded."""
        if not self.is_loaded():
            logger.info("Loading the OCR model...")
            if not await self._load():
                raise ModelUnavailableError(
                    "The OCR model couldn't be loaded. Check that it is downloaded and there is enough memory."
                )

    async def load_model_async(self) -> bool:
        """Load the OCR model under the shared lock, so a document that comes early waits for it."""
        async with self._get_lock():
            return await self._load()

    async def unload_model_async(self) -> None:
        """Unload the OCR model under the shared lock so it can't interrupt an active job."""
        async with self._get_lock():
            await asyncio.to_thread(self.unload_model)

    async def extract_markdown(
        self,
        file_path: Path,
        is_cancelled=None,
        cancel_generation: Optional[int] = None,
    ) -> tuple[str, OCRMetadata]:
        """
        Read the text of a PDF or picture. Tables are HTML in it, and titles have a # in front.
        This is the "Eyes" step - just OCR, no parsing.
        
        Args:
            file_path: Path to PDF or image file
            is_cancelled: Optional async callable returning True if the caller disconnected
            cancel_generation: Generation snapshot taken when the request arrived
        """
        my_gen = self._cancel_generation if cancel_generation is None else cancel_generation

        def stopped() -> bool:
            return self._cancel_generation != my_gen

        async def _check_cancelled() -> None:
            if stopped() or (is_cancelled is not None and await is_cancelled()):
                raise JobCancelledError("Job cancelled")

        async def read_page(page: np.ndarray) -> str:
            await _check_cancelled()
            text = await asyncio.to_thread(self.reader.read, page, stopped)
            await _check_cancelled()
            return text

        async with self._get_lock():
            await _check_cancelled()
            start_time = time.time()
            await self.ensure_loaded()
            
            all_markdown = []
            file_ext = file_path.suffix.lower()
            
            # Check if it's an image or PDF
            if file_ext in ['.png', '.jpg', '.jpeg', '.webp']:
                # Direct image processing
                logger.info("Processing image file directly")
                page_count = 1
                
                # OpenCV goes by the content, not the name, and would open other formats too
                dims = _read_image_dimensions(file_path)
                if dims is None:
                    raise InvalidDocumentError(
                        "This image is damaged, or it isn't really a PNG, JPEG or WebP image.", status_code=400
                    )
                if dims[0] * dims[1] > settings.max_page_pixels:
                    raise InvalidDocumentError(
                        "This image is too large to process safely.",
                        status_code=413,
                    )
                
                img = await asyncio.to_thread(_read_image, file_path)
                if img is None:
                    raise InvalidDocumentError("This image appears to be damaged or unreadable.", status_code=400)
                if img.shape[0] * img.shape[1] > settings.max_page_pixels:
                    raise InvalidDocumentError(
                        "This image is too large to process safely.",
                        status_code=413,
                    )
                
                img = await asyncio.to_thread(preprocess_image_memory, img)
                all_markdown.append(await read_page(img))
            else:
                # PDF - render one page at a time, scaling down oversized pages to fit max_page_pixels
                doc = await in_background(_open_pdf, file_path)
                try:
                    page_count = len(doc)
                    logger.info(f"PDF has {page_count} pages")
                    
                    for page_num in range(page_count):
                        await _check_cancelled()
                        img = await in_background(self._render_page, doc, page_num)
                        logger.info(f"Processing page {page_num + 1}/{page_count}")
                        page_markdown = await read_page(img)
                        if page_markdown and page_count > 1:
                            page_markdown = f"--- Page {page_num + 1} ---\n{page_markdown}"
                        all_markdown.append(page_markdown)
                finally:
                    await in_background(doc.close)
            
            markdown = '\n\n'.join(text for text in all_markdown if text)
            if not markdown:  # the AI step would make something up
                raise InvalidDocumentError("No text was found in this document.", status_code=422)
            
            processing_time = int((time.time() - start_time) * 1000)
            
            metadata = OCRMetadata(
                method="glm-ocr",
                processing_time_ms=processing_time,
                page_count=page_count,
                gpu_used=self.device == "cuda",
                model_version="@".join(OCR_MODELS["glm-ocr"])
            )

            logger.info(f"The OCR step took {processing_time}ms and read {len(markdown)} characters")
            return markdown, metadata
    
    def unload_model(self):
        """Temporarily unload the model to free graphics memory."""
        if self.reader is not None:
            self.reader = None
            gc.collect()  # parts of the model refer to each other, so it would stay in memory for a while
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            logger.info("The OCR model is unloaded, and its graphics memory is free")
    
    def cleanup(self):
        """Cleanup model resources."""
        self.unload_model()


# Global instance
ocr_adapter: Optional[OCRAdapter] = None


def get_ocr_adapter() -> OCRAdapter:
    """Get the global OCR adapter instance."""
    global ocr_adapter
    if ocr_adapter is None:
        ocr_adapter = OCRAdapter()
    return ocr_adapter
