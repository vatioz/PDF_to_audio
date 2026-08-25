# PDF to Audio Serving Pipeline

A local high-fidelity FastAPI web application that converts PDF books and documents into clean, natural audiobooks (MP3 format) using the Microsoft Azure AI stack.

This repository features a robust extraction-pipeline designed to completely strip away PDF artifacts (like page numbers, headers, and footers), clean up textual quirks with GPT, and synthesize natural narrative audio using High-Definition (Dragon HD) neural voices in parallel batches.

---

## 🚀 System Architecture

The pipeline processes files locally through safe, staging-isolated background workers:

```mermaid
graph TD
    User([User Client]) -->|1. Upload PDF| API[FastAPI Web Server]
    API -->|2. Queue Job| Worker[Async Background Task]
    
    subgraph Pipeline Workers
        Worker -->|3. OCR & Layout| DI[Azure Document Intelligence]
        DI -->|Raw Text| LLM[Azure OpenAI GPT-4o]
        LLM -->|Clean & Format| TTS[Azure Speech Batch Synthesis]
        TTS -->|Download ZIP| Finalizer[Extract Audio & Finalize]
    end

    Finalizer -->|Upload| Blob[(Azure Blob Storage)]
    Finalizer -->|Persist state| DB[(jobs.json Local Cache)]
    
    User -->|Polling Status| API
    User -->|Download MP3| API
    API -->|Fetch Blob| Blob
```

1. **Extraction (Azure Document Intelligence):** Employs the `prebuilt-read` layout analysis model. Specifically isolates body paragraphs, safely bypassing running margins, headers/footers, and page numbers to prevent narrator annoyance.
2. **Text Normalization (Azure OpenAI):** Feeds extracted spans through GPT to sanitize OCR artifacts, correct non-standard whitespace, convert structural text components (like tables or math equations) into flowing, descriptive narration phrases, and preserve pure textual coherence.
3. **High-Definition Synthesis (Azure Speech Batch Synthesis API):** Splices cleaned script batches onto Azure's brand new **Dragon HD** neural voices via asynchronous Batch Synthesis. Fetches, unzips, and checks audio continuity automatically.
4. **Staging Storage (Azure Blob Storage):** Directs final MP3 results straight into a staging container, ready to stream or download on demand.

---

## 🎨 User Interface (Tabs)

The application mounts a clean, modern single-page dashboard featuring three dedicated CSS-driven utility tabs:

* **Convert:** Drag-and-drop file upload area, voice selection menu exposing all 6 Dragon HD narrators, toggle options to skip the LLM cleaning stage completely for fast-track processing, and a native current player with an explicit download action for the latest completed conversion.
* **History:** Dynamic log of past operations complete with filename stamps, status indicators, original creation dates, quick-access audio download buttons, and a clip button to copy internal Job IDs to clipboard instantly.
* **Debug:** Detailed side-by-side diagnostic interface displaying counts, character metrics, and 200-character snippet comparisons between Raw OCR transcripts and clean LLM results.

Our voice library features:
* `en-US-Ava:DragonHDLatestNeural` (Default)
* `en-US-Andrew:DragonHDLatestNeural`
* `en-US-Adam:DragonHDLatestNeural`
* `en-US-Alloy:DragonHDLatestNeural`
* `en-US-Aria:DragonHDLatestNeural`
* `en-US-Nova:DragonHDLatestNeural`

---

## 📂 Project Directory Structure

```
PDF_to_audio/
├── main.py                  # API endpoints, pipeline routines, background loops
├── requirements.txt         # Production library dependencies
├── requirements-dev.txt     # Developer testing dependencies
├── Dockerfile               # Runtime-only container image definition
├── .dockerignore            # Keeps development files and credentials out of builds
├── scripts/
│   └── docker-smoke.ps1     # Builds and smoke-tests the local Docker image
├── pytest.ini               # Test configuration runner rules
├── jobs.json                # (Generated) Local metadata persistence cache
├── data/                    # (Generated) Host-mounted metadata and text directory
├── static/                  # Single-page client dashboard frontend
│   └── index.html           # Document layout, styles, and controller actions
└── tests/                   # 104 unit and mock integration test suites
    ├── conftest.py          # Shared fixtures (env, client, mocks)
    ├── test_api_*.py        # Endpoints validation, download streaming, and list jobs
    ├── test_di_extract.py   # OCR structure mapping and role filtration tests
    ├── test_llm_clean.py    # Formatting, guards, and low-temperature parameters
    └── test_tts.py          # State-machine transition rules and ZIP extraction
```

---

## ⚙️ Quick Start Setup

### Prerequisites
* Python 3.10 to 3.14
* Access credentials for Azure resources (Document Intelligence, speech resource, OpenAI service endpoint, and storage account)

### 1. Installation

Clone this repository and spin up a Python virtual environment:

```powershell
# Create & activate .venv
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install runtime dependencies
pip install -r requirements.txt

# Install development/test suite requirements
pip install -r requirements-dev.txt
```

### 2. Configure Environment

Create a secure `.env` file in the root directory:

```env
AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT="https://<your-di>.cognitiveservices.azure.com/"
AZURE_DOCUMENT_INTELLIGENCE_KEY="your-di-key"

AZURE_OPENAI_ENDPOINT="https://<your-openai>.openai.azure.com/"
AZURE_OPENAI_KEY="your-openai-key"
AZURE_OPENAI_DEPLOYMENT="gpt-4o"  # deployment name matching gpt-4o / gpt-4-32k

AZURE_SPEECH_RESOURCE_NAME="your-speech-resource-name"
AZURE_SPEECH_KEY="your-speech-key"

AZURE_STORAGE_CONNECTION_STRING="DefaultEndpointsProtocol=https;AccountName=..."
AZURE_STORAGE_CONTAINER="audio"
```

### 3. Launching Server

Fire up the FastAPI development web service using `uvicorn`:

```powershell
uvicorn main:app --reload
```

Open up your browser to **`http://localhost:8000`** to access the web editor.

### 4. Run with Docker

The image contains only the application and production dependencies. Azure
settings are injected when the container starts, so credentials are never
copied into the image. Create a local data directory once, then build and run
the image from PowerShell:

```powershell
New-Item -ItemType Directory -Force .\data
docker build -t pdf-to-audio .
docker run --rm --name pdf-to-audio `
  --env-file .env `
  --publish 127.0.0.1:8000:8000 `
  --volume "${PWD}\data:/app/data" `
  pdf-to-audio
```

Open **`http://localhost:8000`** after the container starts. The host binding
keeps the personal app reachable only from the local PC. The mounted `data`
directory stores `jobs.json` and extracted text, while generated audio remains
in the existing private Azure Blob container. If the container is replaced,
active conversion jobs are marked failed and can be manually re-submitted.

To repeat the build/start smoke check (it uses dummy settings when `.env` is
not present), run:

```powershell
.\scripts\docker-smoke.ps1
```

---

## 🧪 Running the Test Suite

The pipeline holds a high-coverage suite containing **104 unit and mock-integration tests** targeting error boundaries, pipeline safety, background runner status updates, raw paragraph extraction filters, and private audio playback.

To run tests with automated async resolution:

```powershell
pytest -v
```

---

## 📝 License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
