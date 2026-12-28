<p align="center">
  <img src="assets/logo.jpg" alt="VisionIngest Logo" width="400"/>
</p>

<h1 align="center">VisionIngest</h1>

<p align="center">
  <strong>Turn PDFs, scans and photos into structured JSON, entirely on your own computer.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.14-blue?logo=python" alt="Python"/>
  <img src="https://img.shields.io/badge/CUDA-13.0-green?logo=nvidia" alt="CUDA"/>
  <img src="https://img.shields.io/badge/React-18-61DAFB?logo=react" alt="React"/>
  <img src="https://img.shields.io/badge/FastAPI-0.168-009688?logo=fastapi" alt="FastAPI"/>
  <img src="https://img.shields.io/badge/License-BSL--1.1-orange" alt="License"/>
</p>

1. **Read:** PP-DocLayoutV3 finds the parts of each page, such as titles, text and tables, and GLM-OCR reads them.
2. **Understand:** a local LLM in Ollama fills in the fields for the document type you chose.
3. **Check:** you see the result next to the original, correct it if needed, and save it as JSON.

Your documents never leave your computer.

<p align="center">
  <img src="assets/app_1.jpg" alt="Choosing the document type, AI model and processing mode" width="53%"/>
  <img src="assets/app_2.jpg" alt="The original document next to the editable JSON" width="44%"/>
</p>

## What's new in 1.1

- **Better and lighter OCR:** GLM-OCR replaces DeepSeek-OCR-2. In a test with 24 made-up pages, it read 23 without a mistake instead of 17, in about a third of the time and with 3 GB of graphics memory instead of 13 GB.
- **Easier setup:** only Ollama has to be installed. `start.bat` gets everything else, in the versions the app was tested with.
- **AI models on the page:** browse and download Ollama models, and see which ones fit your graphics card.
- **Long documents:** nothing is cut off silently any more. If a document doesn't fit, the page says what to change.
- **Your work stays:** results and edits are kept when you start a new run.
- **Safer:** only your own computer can reach the app, and packages with known security problems are updated.

See the [changelog](CHANGELOG.md) for the details.

## Quick start

You need Windows, about 20 GB of free space, and an NVIDIA graphics card (GTX 16 series, RTX 20 series or newer) with driver 580 or newer.

1. Install [Ollama](https://ollama.com) 0.12.6 or newer: `winget install Ollama.Ollama`
2. Run `start.bat`. The first time, it downloads about 5 GB into this folder. If it's interrupted, run it again.
3. The browser opens by itself. Click **Get more AI models** and choose one, for example `gpt-oss:20b`.

The page runs at `http://127.0.0.1:27462`. You can change the ports in `ports.json`.

## Processing modes

| Mode | How it works | Graphics memory |
|------|--------------|-----------------|
| **Performance** | Keeps both models loaded. Fastest. | The AI model and 4 GB for OCR |
| **Batch** | Reads all files first, then fills in the fields. | The larger of the two |
| **Low VRAM** | Swaps the models for every file. Slowest. | The larger of the two |

`gpt-oss:20b` uses about 12 GB, so Performance mode needs about 16 GB with it.

**Context Window** has to hold the whole document and the answer. The default of 8K tokens is enough for a few pages. A larger one needs more graphics memory.

## Document types

These 24 types are in the **Document Type** menu:

- **Business**: Resume/CV, Receipt, Invoice, Purchase Order, Business Card, Contract
- **Identity**: ID Card / Driver's License, Passport, Visa
- **Financial**: Bank Statement, Tax Form (W-2/1099), Pay Stub
- **Medical**: Medical Bill, Prescription, Lab Results
- **Education**: Academic Transcript, Diploma/Certificate, Report Card
- **Shipping**: Shipping Label, Bill of Lading, Customs Declaration
- **Real Estate**: Lease Agreement
- **Hospitality**: Restaurant Menu, Restaurant Bill

To add your own, copy a pair of files in `backend/templates`: the `.json` file has the fields, and the `.txt` file has the instructions for the AI model. After a restart, your type is in the menu under **Other**.

## For developers

FastAPI server in `backend`, React and TypeScript page in `frontend`. The REST API is described at `http://127.0.0.1:27461/docs`. `run_tests.bat` runs all tests, without a graphics card or Ollama.

Models: [GLM-OCR](https://huggingface.co/zai-org/GLM-OCR) (MIT) and [PP-DocLayoutV3](https://huggingface.co/PaddlePaddle/PP-DocLayoutV3_safetensors) (Apache 2.0).

## License

[Business Source License 1.1](LICENSE): non-commercial use only. It becomes Apache 2.0 on 2029-01-01.
