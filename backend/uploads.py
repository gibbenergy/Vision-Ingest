"""Safe upload handling with isolated per-job temporary folders."""
from contextlib import contextmanager
from pathlib import Path
import shutil
import tempfile
from typing import Iterable, Iterator

from fastapi import HTTPException, UploadFile

from config import settings

CHUNK_SIZE = 64 * 1024  # 64 KB
JOB_DIR_PREFIX = "visioningest_job_"


def clear_temp_dir(temp_dir: Path | None = None) -> None:
    """Remove leftover VisionIngest job folders from `temp_dir`, leaving other files untouched."""
    target = temp_dir or settings.temp_dir
    if not target.exists():
        target.mkdir(parents=True, exist_ok=True)
        return
    for entry in target.iterdir():
        if entry.is_dir() and entry.name.startswith(JOB_DIR_PREFIX):
            shutil.rmtree(entry, ignore_errors=True)


def _validate_extension(filename: str | None, allowed_extensions: Iterable[str]) -> str:
    allowed = {ext.lower() for ext in allowed_extensions}
    ext = Path(filename or "").suffix.lower()
    if ext not in allowed:
        if allowed == {".pdf"}:
            raise HTTPException(status_code=400, detail="Only PDF files allowed")
        raise HTTPException(
            status_code=400,
            detail=f"Only PDF and image files allowed: {', '.join(sorted(allowed))}",
        )
    return ext


@contextmanager
def save_upload_to_job_dir(
    file: UploadFile,
    allowed_extensions: Iterable[str] | None = None,
) -> Iterator[tuple[Path, Path]]:
    """
    Validate an uploaded file, save it under a fixed name in a dedicated temporary
    folder under `settings.temp_dir`, and always delete that folder on exit.

    Yields `(upload_path, job_dir)`.
    """
    allowed = allowed_extensions if allowed_extensions is not None else settings.allowed_extensions
    ext = _validate_extension(file.filename, allowed)

    limit_bytes = settings.max_file_size
    limit_mb = limit_bytes // (1024 * 1024)
    if file.size is not None and file.size > limit_bytes:
        raise HTTPException(413, f"This file is too large. The limit is {limit_mb} MB.")

    settings.temp_dir.mkdir(parents=True, exist_ok=True)
    job_dir = Path(tempfile.mkdtemp(prefix=JOB_DIR_PREFIX, dir=settings.temp_dir))
    upload_path = job_dir / f"upload{ext}"

    try:
        written = 0
        file.file.seek(0)
        with open(upload_path, "wb") as out:
            while True:
                chunk = file.file.read(CHUNK_SIZE)
                if not chunk:
                    break
                written += len(chunk)
                if written > limit_bytes:
                    raise HTTPException(413, f"This file is too large. The limit is {limit_mb} MB.")
                out.write(chunk)
        yield upload_path, job_dir
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)
