# Copilot instructions for PDF_to_audio

## Project shape and architecture

- This is a Python 3.10–3.14 FastAPI application. The backend and pipeline orchestration live in `main.py`; the browser UI is the single self-contained `static/index.html`.
- The conversion flow is asynchronous from the HTTP client's perspective. `POST /upload` (PDF) and `POST /web-page` (public web-page address) each create a UUID job, persist it to `jobs.json`, and schedule `_process_pdf` or `_process_web_page` as a FastAPI background task. Both delegate to the shared `_process_source` worker, which runs extraction, optional Azure OpenAI cleanup, and Azure Speech Batch Synthesis in sequence.
- Azure Document Intelligence uses `prebuilt-read`. Paragraphs with roles `pageNumber`, `pageHeader`, and `pageFooter` are excluded; if no usable paragraphs exist, extraction falls back to page lines. Raw and cleaned text are written as `<job_id>_text.txt` and `<job_id>_text_clean.txt` under `DATA_DIR` for diagnostics and text downloads.
- Web-page sources are fetched by `_fetch_web_page` using the standard-library `HTMLParser` — no scraping dependency. `_validate_web_url` is the security boundary: it enforces http/https on ports 80/443, rejects embedded credentials, resolves the hostname and refuses loopback/private/link-local/reserved addresses, and is re-applied at every redirect hop. Responses must be HTML, are capped at `WEB_MAX_BYTES`, and paywalled or `401`/`402`/`403` pages are rejected. Treat any change here as security-sensitive and keep `tests/test_web_sources.py` in step.
- Speech synthesis is submitted and polled through the asynchronous Batch Synthesis REST API. A successful result is read from the returned ZIP, the first sorted `.mp3`/`.wav` entry is uploaded to Azure Blob Storage, and the final audio is fetched from Blob Storage through the private download and inline playback endpoints.
- Job metadata is an in-memory `jobs` dictionary persisted to `jobs.json`. Valid states are `extracting`, `cleaning`, `synthesizing`, `done`, and `failed`. On startup, `extracting`, `cleaning`, and `synthesizing` jobs are marked failed because they cannot be resumed safely; older records missing `created_at` are migrated. Web-page jobs additionally carry `source_type`, `source_url`, and `display_title`.
- The UI is framework-free vanilla HTML/CSS/JavaScript. It has Convert, History, and Debug tabs, polls `/status/{job_id}` every five seconds, stores the active or completed current job ID in `localStorage` for reload recovery, and uses `/jobs`, `/config-status`, `/debug/{job_id}`, `/stream/{job_id}`, and the download endpoints for history, configuration hints, playback, and diagnostics.
- The application has no authentication or rate limiting by design — it is a local single-user tool. Do not add features that assume a trusted multi-user deployment, and keep the README's local-only warning accurate.

## Setup and commands

Create and activate a virtual environment, then install runtime and development dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -r requirements-dev.txt
```

Copy `.env.example` to `.env` and provide the required Document Intelligence, Speech, Blob Storage, and container settings. Azure OpenAI settings are optional; when both `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_KEY` are set, LLM cleaning is enabled unless a submission opts out with `skip_llm_cleaning`. `TTS_VOICE_ID` and `TTS_OUTPUT_FORMAT` control the default voice and output format, and `DATA_DIR` (default `.`) controls where `jobs.json` and per-job text files are written.

Run the development server from the repository root:

```powershell
uvicorn main:app --reload
```

Run the full test suite:

```powershell
pytest -v
```

Run one test module or one test:

```powershell
pytest tests/test_api_upload.py -v
pytest tests/test_api_upload.py::TestJobCreation::test_job_stored_with_extracting_status -v
```

`pytest.ini` sets `testpaths = tests`, `asyncio_mode = auto`, and adds the repository root to `PYTHONPATH`.

## Backend conventions

- `main.py` collects missing required environment variables at import time via `_require` instead of raising, so the app can boot and serve `/config-status` while unconfigured. `_ensure_configured` raises inside `_process_source`, turning misconfiguration into a failed job rather than an import error. Tests must establish fake Azure environment variables before importing `main`; preserve that ordering when adding fixtures or modules.
- Keep blocking Azure SDK and Blob Storage operations in synchronous helpers and call them through `run_in_threadpool`. Keep asynchronous Speech and web-page HTTP calls in `async` helpers using `httpx.AsyncClient`.
- Update the persisted job record and call `_save_jobs()` at each meaningful state or metadata transition. Preserve the existing status semantics because the frontend maps these exact strings to progress badges.
- Treat Azure OpenAI cleaning as a faithful cleanup stage, not summarization. `_llm_clean_sync` targets the Azure OpenAI **Responses API** through the `openai` `OpenAI` client pointed at the resource's `/openai/v1/` base URL, and sends `_LLM_SYSTEM_PROMPT` as `instructions`; preserve the empty-output guard. New per-submission options should be validated in `/upload` and `/web-page`, stored in the job record, and surfaced by `/debug`/`/jobs` when relevant.
- Keep audio format handling derived from `TTS_OUTPUT_FORMAT`; do not introduce `.mp3`-only fallbacks. The stored filename extension, Blob object name, media type, and ZIP extraction behavior must remain consistent for MP3 and WAV.
- Endpoints return `HTTPException` for invalid input or missing jobs/resources. Status polling intentionally catches Azure polling errors and returns the last known job state with a status-check error rather than turning the polling request into a server error.
- Paths resolve from `DATA_DIR`, which defaults to the process working directory so local runs behave as before and the Docker image can mount `/app/data`. Avoid hardcoding paths outside `_data_path`/`_text_path`.

## Frontend conventions

- Keep the frontend dependency-free and within `static/index.html`; use the existing tab/panel structure and `fetch` calls rather than introducing a framework or bundler. No CDN or third-party asset references.
- Keep the five-second status polling and `localStorage` resume behavior coherent with backend job states. Reset and failed terminal states must stop polling and clear the saved job ID; completed current jobs retain it until reset or replacement.
- Dynamic values inserted into HTML templates must pass through `escHtml`; prefer `textContent` for plain text.
- Keep the voice selector synchronized with `TTS_VOICE_IDS` in `main.py`, and preserve the `skip_llm_cleaning` form field, the PDF/web-page source switch, and history/debug indicators when changing submission UI.

## Testing conventions

- Tests are unit and mock-integration tests; they must not call Azure or issue real HTTP requests. Shared fixtures in `tests/conftest.py` provide fake environment variables, a `TestClient` with the FastAPI lifespan, temporary `jobs.json`, and `FakeHttpClient`. Note that `_validate_web_url` performs a real DNS lookup, so web-source tests use resolvable public hostnames such as `example.com`; patch `main.socket.getaddrinfo` if you need to assert on resolution behavior.
- Patch collaborators where `main.py` looks them up, such as `main.DocumentIntelligenceClient`, `main.OpenAI`, `main.httpx.AsyncClient`, `main._process_pdf`, and `main._process_web_page`. Use `AsyncMock` for background async tasks and preserve the existing temporary-directory isolation for filesystem assertions.
- Keep coverage organized by behavior: `test_api_*.py` for HTTP contracts, `test_di_extract.py` for paragraph/line extraction, `test_llm_clean.py` for prompt/call/output guards, `test_web_sources.py` for web-page address validation and article extraction, `test_tts.py` for batch state transitions and ZIP/format handling, and `test_load_jobs.py` for persistence migration.
