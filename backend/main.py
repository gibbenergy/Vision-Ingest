"""Main FastAPI application."""
from contextlib import asynccontextmanager
import asyncio
from fastapi import FastAPI, UploadFile, File, HTTPException, Query, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
import torch
from loguru import logger

from pydantic import BaseModel, Field
from config import HOST, MAX_CONTEXT_WINDOW, PORTS, settings, list_templates, list_templates_by_category
from models import (
    PDFAnalysis,
    OCRResult
)


class ParseRequest(BaseModel):
    markdown: str
    filename: str = "document"
    llm_model: str = "gpt-oss:latest"
    template: str = "resume"
    context_window: int = Field(settings.context_window, ge=1024, le=MAX_CONTEXT_WINDOW)
from ocr_adapter import InvalidDocumentError, JobCancelledError, ModelUnavailableError, get_ocr_adapter
from llm_parser import LLMError, check_template, get_llm_parser
from logs import job_numbers, log_failure
import ollama_models
from security import BlockOtherWebsites
from uploads import clear_temp_dir, save_upload_to_job_dir


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifecycle."""
    logger.info("Starting VisionIngest application")
    logger.info(f"CUDA available: {torch.cuda.is_available()}")
    clear_temp_dir()
    
    ocr = get_ocr_adapter()
    logger.info("Loading the OCR model...")
    # In the background, so the page works at once. It shows this, and also if it fails
    loading = asyncio.create_task(ocr.load_model_async())

    yield

    logger.info("Shutting down application")
    await loading
    await ocr.unload_model_async()
    clear_temp_dir()


app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    lifespan=lifespan
)


OWN_NAMES = ["localhost", HOST]

app.add_middleware(
    BlockOtherWebsites,
    own_pages={f"http://{name}:{port}" for name in OWN_NAMES for port in PORTS.values()},
)
# Refuse other names for this computer, so a website can't pose as the app's own address
app.add_middleware(TrustedHostMiddleware, allowed_hosts=OWN_NAMES)


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": settings.app_name,
        "version": settings.version,
        "docs": "/docs"
    }


def hardware_info() -> dict:
    """LIVE GPU and RAM info, in MB."""
    import psutil

    gpu_info = {}
    if torch.cuda.is_available():
        try:
            import pynvml
            pynvml.nvmlInit()
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            mem_info = pynvml.nvmlDeviceGetMemoryInfo(handle)
            gpu_name = pynvml.nvmlDeviceGetName(handle)
            if isinstance(gpu_name, bytes):
                gpu_name = gpu_name.decode('utf-8')
            gpu_info = {
                "gpu_name": gpu_name,
                "vram_total": mem_info.total // (1024 * 1024),
                "vram_used": mem_info.used // (1024 * 1024)
            }
            pynvml.nvmlShutdown()
        except Exception as e:
            logger.warning(f"pynvml failed, using torch fallback: {e}")
            gpu_info = {
                "gpu_name": torch.cuda.get_device_name(0),
                "vram_total": torch.cuda.get_device_properties(0).total_memory // (1024 * 1024),
                "vram_used": torch.cuda.memory_allocated(0) // (1024 * 1024)
            }
    
    # RAM info
    ram = psutil.virtual_memory()
    ram_info = {
        "ram_total": ram.total // (1024 * 1024),
        "ram_used": ram.used // (1024 * 1024)
    }
    
    return {**gpu_info, **ram_info}


@app.get("/api/health")
async def health_check():
    """Health check endpoint with LIVE GPU and RAM info."""
    ocr = get_ocr_adapter()
    
    return {
        "status": "healthy",
        "cuda_available": torch.cuda.is_available(),
        "model_loaded": ocr.is_loaded(),
        "ocr_model": ocr.state,
        **hardware_info()
    }


@app.get("/api/templates")
async def get_templates():
    """List available document templates organized by category."""
    templates = list_templates()
    by_category = list_templates_by_category()
    return {
        "status": "success",
        "templates": templates,
        "categories": by_category,
        "count": len(templates)
    }


@app.get("/api/ollama/models")
async def list_ollama_models():
    """List available Ollama models."""
    try:
        import ollama
        response = await ollama.AsyncClient(timeout=5).list()
        
        model_list = []
        if hasattr(response, 'models'):
            for model in response.models:
                model_list.append({
                    'name': model.model,
                    'size': model.size,
                    'modified': str(model.modified_at) if hasattr(model, 'modified_at') else ''
                })
        
        return {
            "status": "success",
            "models": model_list,
            "count": len(model_list)
        }
    except Exception as e:
        log_failure("The AI models couldn't be listed", e)
        return {
            "status": "error",
            "models": [],
            "count": 0,
            "error": "Ollama isn't running."
        }


@app.get("/api/ollama/library")
async def list_downloadable_models():
    """Popular, current models on Ollama's website that can run on this computer."""
    try:
        models = await ollama_models.library.models()
    except ollama_models.ModelError as e:
        raise HTTPException(status_code=502, detail=str(e))

    hardware = hardware_info()
    memory = [hardware.get(key, 0) * 1024 * 1024 for key in ("vram_total", "ram_total")]
    result = []
    for model in models:
        sizes = [{**size, "fit": ollama_models.fit(size["bytes"], *memory)} for size in model["sizes"]]
        sizes = [size for size in sizes if size["fit"] != "no"]
        if sizes:
            result.append({**model, "sizes": sizes})
    return {"models": result}


class ModelRequest(BaseModel):
    name: str


@app.get("/api/ollama/download")
async def model_download_status():
    """How far the download of an AI model is."""
    return ollama_models.download.status()


@app.post("/api/ollama/download")
async def start_model_download(request: ModelRequest):
    """Download an AI model into Ollama, in the background."""
    try:
        ollama_models.download.start(request.name.strip())
    except ollama_models.ModelError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return ollama_models.download.status()


@app.post("/api/ollama/download/stop")
async def stop_model_download():
    """Stop the download. Ollama keeps the part it has."""
    ollama_models.download.stop()
    return ollama_models.download.status()


@app.post("/api/ocr/analyze", response_model=PDFAnalysis)
async def analyze_pdf(file: UploadFile = File(...)):
    """Analyze PDF to determine if OCR is needed."""
    try:
        with save_upload_to_job_dir(file, allowed_extensions=[".pdf"]) as (temp_path, _job_dir):
            ocr = get_ocr_adapter()
            return await ocr.analyze_pdf(temp_path)
    except HTTPException:
        raise
    except InvalidDocumentError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))
    except Exception as e:
        log_failure("A PDF couldn't be checked", e)
        raise HTTPException(status_code=500, detail="Something went wrong with this document. The server window shows where.")


@app.post("/api/ocr/extract")
async def extract_only(
    request: Request,
    file: UploadFile = File(...)
):
    """
    Extract markdown only (no LLM parsing).
    Used in Batch and Low VRAM mode.
    """
    job = next(job_numbers)
    ocr = get_ocr_adapter()
    my_gen = ocr.cancel_generation
    try:
        with save_upload_to_job_dir(file) as (temp_path, _job_dir):
            logger.info(f"Job {job}: reading {file.size} bytes")
            
            markdown, metadata = await ocr.extract_markdown(
                temp_path,
                is_cancelled=request.is_disconnected,
                cancel_generation=my_gen,
            )
            
            return {
                "status": "success",
                "filename": file.filename,
                "markdown": markdown,
                "metadata": metadata.model_dump()
            }
    except HTTPException:
        raise
    except InvalidDocumentError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))
    except ModelUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except JobCancelledError:
        logger.info(f"Job {job}: stopped before finishing")
        raise HTTPException(status_code=499, detail="Job cancelled")
    except Exception as e:
        log_failure(f"Job {job}, reading", e)
        raise HTTPException(status_code=500, detail="Something went wrong with this document. The server window shows where.")


@app.post("/api/ocr/cancel")
async def cancel_ocr():
    """Ask the currently running OCR job to stop before its next page."""
    ocr = get_ocr_adapter()
    ocr.request_cancel()
    return {"status": "success"}


@app.post("/api/ocr/unload")
async def unload_ocr():
    """Unload the OCR model to free VRAM."""
    ocr = get_ocr_adapter()
    await ocr.unload_model_async()
    return {"status": "success", "message": "OCR model unloaded, VRAM freed"}


@app.post("/api/llm/unload")
async def unload_llm():
    """Take the AI models this app used out of VRAM. Models of other programs stay."""
    await get_llm_parser().unload_models()
    return {"status": "success"}


async def _run_cancellable_parse(
    request: Request,
    ocr,
    my_gen: int,
    parse_coro,
):
    """Run the LLM parse step, aborting immediately if Stop was pressed or the client disconnected."""
    if ocr.cancel_generation != my_gen or await request.is_disconnected():
        parse_coro.close()
        raise JobCancelledError("Job cancelled")

    parse_task = asyncio.create_task(parse_coro)
    ocr.register_cancellable_task(parse_task)

    async def _watch_disconnect():
        while not parse_task.done():
            if ocr.cancel_generation != my_gen or await request.is_disconnected():
                parse_task.cancel()
                return
            await asyncio.sleep(0.1)

    watcher = asyncio.create_task(_watch_disconnect())
    try:
        return await parse_task
    except asyncio.CancelledError:
        raise JobCancelledError("Job cancelled")
    finally:
        watcher.cancel()
        try:
            await watcher
        except asyncio.CancelledError:
            pass


@app.post("/api/llm/parse")
async def parse_markdown_only(http_request: Request, request: ParseRequest):
    """
    Parse markdown to JSON (no OCR).
    Used in Low VRAM mode after batch OCR.
    """
    job = next(job_numbers)
    ocr = get_ocr_adapter()
    my_gen = ocr.cancel_generation
    try:
        logger.info(f"Job {job}: AI step for {len(request.markdown)} characters")
        parser = get_llm_parser()
        parsed_data = await _run_cancellable_parse(
            http_request,
            ocr,
            my_gen,
            parser.parse_markdown(
                request.markdown,
                model=request.llm_model,
                template=request.template,
                context_window=request.context_window,
            ),
        )
        
        return {
            "status": "success",
            "filename": request.filename,
            "parsed_data": parsed_data
        }
        
    except HTTPException:
        raise
    except JobCancelledError:
        logger.info(f"Job {job}: stopped before finishing")
        raise HTTPException(status_code=499, detail="Job cancelled")
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        log_failure(f"Job {job}, AI step", e)
        raise HTTPException(status_code=500, detail="Something went wrong with this document. The server window shows where.")


@app.post("/api/ocr/process", response_model=OCRResult)
async def process_file(
    request: Request,
    file: UploadFile = File(...),
    llm_model: str = "gpt-oss:latest",
    template: str = "resume",
    context_window: int = Query(settings.context_window, ge=1024, le=MAX_CONTEXT_WINDOW)
):
    """
    Process PDF or image with two-step pipeline:
    1. GLM-OCR (Eyes) - Extract markdown from file
    2. LLM/Ollama (Brain) - Parse markdown into JSON using selected template
    
    Args:
        file: PDF or image file to process
        llm_model: Ollama model to use for parsing (e.g., "gpt-oss:latest")
        template: Document template to use (e.g., "resume", "receipt")
        context_window: Tokens the AI model can hold at once: the document and the answer
    """
    check_template(template)  # before the slow OCR step
    job = next(job_numbers)
    ocr = get_ocr_adapter()
    my_gen = ocr.cancel_generation
    
    try:
        with save_upload_to_job_dir(file) as (temp_path, _job_dir):
            logger.info(f"Job {job}: {file.size} bytes, template: {template}, LLM: {llm_model}")
            
            # Step 1: Eyes - Extract markdown with GLM-OCR
            markdown, metadata = await ocr.extract_markdown(
                temp_path,
                is_cancelled=request.is_disconnected,
                cancel_generation=my_gen,
            )
            
            logger.info(f"Job {job}: read {len(markdown)} characters")
            
            # Step 2: Brain - Parse markdown with LLM using selected template
            parser = get_llm_parser()
            parsed_data = await _run_cancellable_parse(
                request,
                ocr,
                my_gen,
                parser.parse_markdown(
                    markdown, 
                    model=llm_model, 
                    template=template,
                    context_window=context_window
                ),
            )
            
            logger.info(f"Job {job}: the AI found {len(parsed_data)} fields")
            
            result = OCRResult(
                status="success",
                raw_output=markdown,
                parsed_data=parsed_data,
                metadata=metadata,
                warnings=[f"Nothing found for: {field}" for field in parser.empty_fields(template, parsed_data)]
            )
            
            logger.info(f"Job {job}: done")
            return result
            
    except HTTPException:
        raise
    except InvalidDocumentError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))
    except ModelUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except JobCancelledError:
        logger.info(f"Job {job}: stopped before finishing")
        raise HTTPException(status_code=499, detail="Job cancelled")
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        log_failure(f"Job {job}", e)
        raise HTTPException(status_code=500, detail="Something went wrong with this document. The server window shows where.")
