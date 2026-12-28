"""Logging without anything from your documents."""
import itertools
import traceback
from pathlib import Path

from loguru import logger

job_numbers = itertools.count(1)


def log_failure(what: str, error: Exception):
    """Log what failed and where, but not the error's own text: it can contain parts of a document."""
    steps = traceback.extract_tb(error.__traceback__)
    where = " > ".join(f"{Path(step.filename).name}:{step.lineno}" for step in steps)
    logger.error(f"{what}: {type(error).__name__} at {where}")
