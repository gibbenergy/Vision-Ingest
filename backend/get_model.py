"""Downloads the OCR models, or the rest of them. start.bat runs this every time."""
import sys

from config import OCR_MODELS, settings


def get_models():
    for folder, (name, version) in OCR_MODELS.items():
        folder = settings.models_dir / folder
        finished = folder / "complete.txt"  # written last, so an interrupted download is continued
        if finished.exists() and finished.read_text(encoding="utf-8") == version:
            continue

        from huggingface_hub import snapshot_download
        try:
            snapshot_download(name, revision=version, local_dir=folder)
        except Exception as e:
            sys.exit(f"[ERROR] The OCR model couldn't be downloaded: {e}")
        finished.write_text(version, encoding="utf-8")


if __name__ == "__main__":
    get_models()
