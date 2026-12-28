# Changelog

All notable changes to VisionIngest will be documented in this file.

## [1.1.0] - 2026-12-27

### Changed

- **GLM-OCR reads the documents now, instead of DeepSeek-OCR-2.** It works together with PP-DocLayoutV3, which finds the parts of each page. In a test with 24 made-up pages it read 23 without a mistake (DeepSeek-OCR-2: 17), took about a third of the time, and used 3 GB of graphics memory instead of 13 GB
- Tables in the text are HTML now, so merged and empty cells keep their place
- A document without any text gives a clear message, so the AI step can't make something up
- Earlier results stay when you start a new run. The page asks before it drops changes you haven't saved
- **Get more AI models** on the page shows popular Ollama models, says which ones fit your graphics card, and downloads them
- The page starts on the Resume type
- The whole page works with only a keyboard
- **Context Window** is the real window of the AI model now, for the document and the answer. The default is 8K. This needs Ollama 0.12.6 or newer
- **Python doesn't have to be installed any more.** `start.bat` downloads Python 3.14.11 into the project folder and checks the file. Every Python package has one exact version, listed in `requirements.lock`
- The page works as soon as the server runs, while the OCR model is still loading. You can already choose files and press Start
- PDFs are read with pypdfium2 instead of PyMuPDF, whose licence didn't fit this project. A PDF that is cut off is refused now. Before, a page could silently miss a part

### Fixed

- The menus no longer stay empty when the server or the OCR model takes long to start. The page also notices when the server was closed and started again
- Long documents are no longer cut off silently. If one doesn't fit, the page says which context window to choose
- Batch and Low VRAM mode no longer keep both models in graphics memory from the second document or run on
- Removing a card during a run no longer moves data to the wrong file
- A stopped Batch or Low VRAM run no longer carries on in the background
- **Save JSON** writes exactly what the editor shows. Before, it removed line breaks and changed `°`
- Numbers with more than 15 digits, such as account numbers, keep all their digits. They are text in the JSON now
- The time on a card no longer includes waiting for other files
- Zooming a picture with the mouse wheel no longer scrolls the page
- Pictures can be read when the project is in a folder with letters such as `ü` in its name

### Security

- Only your own computer can reach the app. Before, other devices on the network could too
- The server packages with known problems are updated. A crafted upload could tie up the server, and a crafted picture could write outside OpenCV's memory
- Python 3.14 and PyTorch 2.14 replace versions that have known problems or get no more updates. This needs NVIDIA driver 580 or newer
- The screen uses Vite 8 now, with 76 packages fewer and without the known problems of the old ones
- Only real PNG, JPEG and WebP pictures are opened. Before, other formats got past the size limit if their name ended in `.jpg`

### Removed

- **OCR Quality Presets**: they made no real difference

## [1.0.0] - 2026-01-15

### Added

- **DeepSeek-OCR-2 Integration**: State-of-the-art vision model with Visual Causal Flow architecture for accurate document OCR
- **Local LLM Parsing**: Integration with Ollama for 100% local JSON extraction (gpt-oss, llama3, mistral, etc.)
- **Multi-Document Templates**: Support for resumes, invoices, receipts, contracts, business cards, and more
- **Processing Modes**:
  - Performance Mode: Both models in VRAM for maximum speed
  - Batch Mode: OCR all files first, then parse all
  - Low VRAM Mode: Unload OCR after each file (works on 8GB GPUs)
- **OCR Quality Presets**: Tiny (512px), Small (640px), Base (1024px), Large (1280px)
- **Modern Web UI**:
  - Drag-and-drop file upload
  - Real-time GPU/VRAM monitoring
  - Side-by-side document preview and JSON output
  - Editable JSON with live validation
- **REST API**: Full FastAPI backend with OpenAPI documentation
- **One-Click Startup**: `start.bat` handles environment setup, dependencies, and service launch
- **Auto Browser Launch**: Opens UI automatically on startup with loading indicator while backend initializes

### Technical

- Python 3.11+ with FastAPI backend
- React 18 + TypeScript + Vite frontend
- CUDA 12.8 support with optional Flash Attention 2
- uv package manager for fast dependency installation
- Async processing with thread pool for non-blocking GPU operations
