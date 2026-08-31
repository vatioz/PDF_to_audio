# PDF to Audio Serving Pipeline

A local high-fidelity FastAPI web application that converts PDF books, documents, and public web-page articles into clean, natural audiobooks (MP3 format) using the Microsoft Azure AI stack.

This repository features a robust extraction-pipeline designed to completely strip away layout artifacts (like page numbers, headers, footers, navigation, and advertising), clean up textual quirks with GPT, and synthesize natural narrative audio using High-Definition (Dragon HD) neural voices in parallel batches.

> [!WARNING]
> **This application is designed to run locally and has no authentication whatsoever.**
> Every endpoint — including `/jobs`, `/debug/{job_id}`, `/download/{job_id}`, and
> `/stream/{job_id}` — is open to anyone who can reach the port, so any client can list,
> read, and download every conversion job on the instance. There is also no rate limiting,
> and each conversion spends real money on your Azure subscription.
>
> Bind it to `127.0.0.1` only. Do **not** expose it to the internet or to a shared network
> without putting your own authentication and rate limiting in front of it.

---

## 🚀 System Architecture

The pipeline processes sources locally through safe, staging-isolated background workers:

```mermaid
graph TD
    User([User Client]) -->|1a. Upload PDF| API[FastAPI Web Server]
    User -->|1b. Submit web-page address| API
    API -->|2. Queue Job| Worker[Async Background Task]

    subgraph Pipeline Workers
        Worker -->|3a. OCR & Layout| DI[Azure Document Intelligence]
        Worker -->|3b. Fetch & extract article| Web[Web Page Reader]
        DI -->|Raw Text| LLM[Azure OpenAI GPT-4o]
        Web -->|Raw Text| LLM
        LLM -->|Clean & Format| TTS[Azure Speech Batch Synthesis]
        TTS -->|Download ZIP| Finalizer[Extract Audio & Finalize]
    end

    Finalizer -->|Upload| Blob[(Azure Blob Storage)]
    Finalizer -->|Persist state| DB[(jobs.json Local Cache)]
    
    User -->|Polling Status| API
    User -->|Download MP3| API
    API -->|Fetch Blob| Blob
```

1. **Extraction — PDF (Azure Document Intelligence):** Employs the `prebuilt-read` layout analysis model. Specifically isolates body paragraphs, safely bypassing running margins, headers/footers, and page numbers to prevent narrator annoyance.
2. **Extraction — web page (built-in reader):** Fetches a public HTTP/HTTPS address and pulls out the article body, discarding navigation, advertising, sidebars, and cookie banners. No third-party scraping dependency is used.
3. **Text Normalization (Azure OpenAI):** Feeds extracted spans through GPT to sanitize OCR artifacts, correct non-standard whitespace, convert structural text components (like tables or math equations) into flowing, descriptive narration phrases, and preserve pure textual coherence.
4. **High-Definition Synthesis (Azure Speech Batch Synthesis API):** Splices cleaned script batches onto Azure's brand new **Dragon HD** neural voices via asynchronous Batch Synthesis. Fetches, unzips, and checks audio continuity automatically.
5. **Staging Storage (Azure Blob Storage):** Directs final MP3 results straight into a staging container, ready to stream or download on demand.

---

## 🌐 Web Page Sources

Alongside PDF uploads, the Convert tab accepts a public web-page address and narrates the
article body. Submissions go to `POST /web-page` and are validated before any request
leaves the process:

* Only `http` and `https` schemes on ports 80/443, with no embedded credentials.
* The hostname is resolved and rejected if it maps to a loopback, private, link-local, or
  reserved address — so the endpoint cannot be used to reach your local network or a cloud
  metadata service. Redirects (up to 3) are re-validated at every hop.
* Responses must be HTML and are capped at 2 MB.
* Pages that return `401`/`402`/`403` or contain paywall markers are rejected rather than
  narrated — the reader does not attempt to bypass access controls. Please respect the
  terms of service and copyright of any site you convert.

---

## 🎨 User Interface (Tabs)

The application mounts a clean, modern single-page dashboard featuring three dedicated CSS-driven utility tabs:

* **Convert:** Drag-and-drop file upload area or a public web-page address field, voice selection menu exposing all 6 Dragon HD narrators, toggle options to skip the LLM cleaning stage completely for fast-track processing, and a native current player with an explicit download action for the latest completed conversion.
* **History:** Dynamic log of past operations complete with filename or web-page title stamps, status indicators, original creation dates, quick-access audio download buttons, and a clip button to copy internal Job IDs to clipboard instantly.
* **Debug:** Detailed side-by-side diagnostic interface displaying counts, character metrics, source type, and 200-character snippet comparisons between Raw extracted transcripts and clean LLM results.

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
├── LICENSE                  # MIT license terms
├── scripts/
│   └── docker-smoke.ps1     # Builds and smoke-tests the local Docker image
├── pytest.ini               # Test configuration runner rules
├── jobs.json                # (Generated) Local metadata persistence cache
├── data/                    # (Generated) Host-mounted metadata and text directory
├── static/                  # Single-page client dashboard frontend
│   └── index.html           # Document layout, styles, and controller actions
└── tests/                   # 113 unit and mock integration test suites
    ├── conftest.py          # Shared fixtures (env, client, mocks)
    ├── test_api_*.py        # Endpoints validation, download streaming, and list jobs
    ├── test_di_extract.py   # OCR structure mapping and role filtration tests
    ├── test_llm_clean.py    # Formatting, guards, and output parameters
    ├── test_web_sources.py  # Web-page address validation and article extraction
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

By default `uvicorn` binds to `127.0.0.1`, which is what you want — the app has no
authentication, so do not add `--host 0.0.0.0` unless you have put your own access control
in front of it.

### 4. Run with Docker

From the repository folder, create the persistent data directory, build the
image, and launch the container:

```powershell
New-Item -ItemType Directory -Force .\data
docker build -t pdf-to-audio:latest .
docker run --rm --name pdf-to-audio `
  --env-file .env `
  --publish 127.0.0.1:8000:8000 `
  --volume "${PWD}\data:/app/data" `
  pdf-to-audio:latest
```

Open **`http://localhost:8000`**. The `.env` file supplies Azure settings at
startup, and `.\data` preserves job history and extracted text. The publish flag
deliberately binds the port to `127.0.0.1` so the container is not reachable from
other machines on your network.

To run the Docker smoke check:

```powershell
.\scripts\docker-smoke.ps1
```

---

## 🧪 Running the Test Suite

The pipeline holds a high-coverage suite containing **113 unit and mock-integration tests** targeting error boundaries, pipeline safety, background runner status updates, raw paragraph extraction filters, web-page address validation, and private audio playback. The suite never calls Azure — every external collaborator is mocked.

To run tests with automated async resolution:

```powershell
pytest -v
```

---

## 📝 License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
