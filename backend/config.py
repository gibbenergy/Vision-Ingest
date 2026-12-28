"""Settings of VisionIngest."""
import json
import os
from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path

# Only this computer can reach the server. Not a setting, so it can't be opened up by accident.
HOST = "127.0.0.1"

# Base directory for backend
BASE_DIR = Path(__file__).resolve().parent

# Keep what the download of the OCR models leaves behind in this folder as well
os.environ.setdefault("HF_HOME", str(BASE_DIR.parent / "env" / "cache" / "huggingface"))

# Both ports are set in ports.json, because the screen needs them too (frontend/vite.config.ts)
PORTS = json.loads((BASE_DIR.parent / "ports.json").read_text(encoding="utf-8"))

# Templates directory for document schemas and prompts
TEMPLATES_DIR = BASE_DIR / "templates"


MAX_CONTEXT_WINDOW = 131072  # the largest choice on the screen


class Settings(BaseSettings):
    """Application settings."""
    
    # App
    app_name: str = "VisionIngest"
    # The only place with the version is frontend/package.json, because the page shows it too
    version: str = json.loads((BASE_DIR.parent / "frontend" / "package.json").read_text(encoding="utf-8"))["version"]
    
    # The OCR models, see OCR_MODELS below
    models_dir: Path = BASE_DIR.parent / "models"
    device: str = "cuda"
    
    # File handling
    temp_dir: Path = BASE_DIR / "temp"
    max_file_size: int = 10 * 1024 * 1024
    allowed_extensions: list[str] = [".pdf", ".png", ".jpg", ".jpeg", ".webp"]
    
    # Processing
    max_pages: int = 50
    max_page_pixels: int = 50_000_000  # ~7071x7071 px guard against decompression bombs
    llm_timeout: float = 600  # seconds. The AI step can take minutes for a long document
    context_window: int = 8192  # tokens for the document and the answer. The screen starts with the same number
    
    # "ignore": a setting of an older version doesn't stop the app
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()

# Ensure directories exist
settings.temp_dir.mkdir(parents=True, exist_ok=True)
TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)


# What reads the pages: folder in models_dir, name on huggingface.co, and version.
# The versions are fixed, so the app keeps reading the way it was tested.
OCR_MODELS = {
    "glm-ocr": ("zai-org/GLM-OCR", "2e85a62840ccac27daa451df36c736c4636b8628"),
    "pp-doclayout-v3": ("PaddlePaddle/PP-DocLayoutV3_safetensors", "e4f489dc536556fc1be02b973ba06756e0d4a2ac"),
}


# Template category mapping
TEMPLATE_CATEGORIES = {
    # Business Documents
    "resume": ("Business", "Resume/CV"),
    "receipt": ("Business", "Receipt"),
    "invoice": ("Business", "Invoice"),
    "purchase_order": ("Business", "Purchase Order"),
    "business_card": ("Business", "Business Card"),
    "contract": ("Business", "Contract"),
    
    # Identity & Official
    "id_card": ("Identity", "ID Card / Driver's License"),
    "passport": ("Identity", "Passport"),
    "visa": ("Identity", "Visa"),
    
    # Financial
    "bank_statement": ("Financial", "Bank Statement"),
    "tax_form": ("Financial", "Tax Form (W-2/1099)"),
    "pay_stub": ("Financial", "Pay Stub"),
    
    # Medical
    "medical_bill": ("Medical", "Medical Bill"),
    "prescription": ("Medical", "Prescription"),
    "lab_results": ("Medical", "Lab Results"),
    
    # Education
    "transcript": ("Education", "Academic Transcript"),
    "diploma": ("Education", "Diploma/Certificate"),
    "report_card": ("Education", "Report Card"),
    
    # Shipping & Logistics
    "shipping_label": ("Shipping", "Shipping Label"),
    "bill_of_lading": ("Shipping", "Bill of Lading"),
    "customs_declaration": ("Shipping", "Customs Declaration"),
    
    # Real Estate & Hospitality
    "lease_agreement": ("Real Estate", "Lease Agreement"),
    "menu": ("Hospitality", "Restaurant Menu"),
    "restaurant_bill": ("Hospitality", "Restaurant Bill"),
}


def list_templates() -> list[dict]:
    """List available document templates with categories."""
    templates = []
    if TEMPLATES_DIR.exists():
        for json_file in TEMPLATES_DIR.glob("*.json"):
            template_id = json_file.stem
            if template_id in TEMPLATE_CATEGORIES:
                category, display_name = TEMPLATE_CATEGORIES[template_id]
            else:
                category = "Other"
                display_name = template_id.replace("_", " ").title()
            templates.append({
                "id": template_id, 
                "name": display_name,
                "category": category
            })
    return sorted(templates, key=lambda x: (x["category"], x["name"]))


def list_templates_by_category() -> dict[str, list[dict]]:
    """List templates organized by category."""
    templates = list_templates()
    by_category = {}
    for t in templates:
        cat = t["category"]
        if cat not in by_category:
            by_category[cat] = []
        by_category[cat].append({"id": t["id"], "name": t["name"]})
    return by_category
