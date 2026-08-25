# Copilot instructions for PDF_to_audio

## Project shape and architecture

- This is a Python 3.10–3.14 FastAPI application. The backend and pipeline orchestration live in `main.py`; the browser UI is the single self-contained `static/index.html`.
- The conversion flow is asynchronous from the HTTP client's perspective: `POST /upload` creates a UUID job, persists it to `jobs.json`, and schedules `_process_pdf` as a FastAPI background task. The worker runs Azure Document Intelligence extraction, optional Azure OpenAI cleanup, and Azure Speech Batch Synthesis in sequence.
- Azure Document Intelligence uses `prebuilt-read`. Paragraphs with roles `pageNumber`, `pageHeader`, and `pageFooter` are excluded; if no usable paragraphs exist, extraction falls back to page lines. Raw and cleaned text are written as `<job_id>_text.txt` and `<job_id>_text_clean.txt` in the current working directory for diagnostics and text downloads.
- Speech synthesis is submitted and polled through the asynchronous Batch Synthesis REST API. A successful result is read from the returned ZIP, the first sorted `.mp3`/`.wav` entry is uploaded to Azure Blob Storage, and the final audio is fetched from Blob Storage through the private download and inline playback endpoints.
- Job metadata is an in-memory `jobs` dictionary persisted to `jobs.json`. Valid states are `extracting`, `cleaning`, `synthesizing`, `done`, and `failed`. On startup, `extracting` and `cleaning` jobs are marked failed because they cannot be resumed safely; older records missing `created_at` are migrated.
- The UI is framework-free vanilla HTML/CSS/JavaScript. It has Convert, History, and Debug tabs, polls `/status/{job_id}` every five seconds, stores the active or completed current job ID in `localStorage` for reload recovery, and uses `/jobs`, `/debug/{job_id}`, `/stream/{job_id}`, and the download endpoints for history, playback, and diagnostics.

## Setup and commands

Create and activate a virtual environment, then install runtime and development dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -r requirements-dev.txt
```

Copy `.env.example` to `.env` and provide the required Document Intelligence, Speech, Blob Storage, and container settings. Azure OpenAI settings are optional; when both `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_KEY` are set, LLM cleaning is enabled unless an upload opts out with `skip_llm_cleaning`. `TTS_VOICE_ID` and `TTS_OUTPUT_FORMAT` control the default voice and output format.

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

- `main.py` validates required environment variables at import time via `_require`. Tests must establish fake Azure environment variables before importing `main`; preserve that ordering when adding fixtures or modules.
- Keep blocking Azure SDK and Blob Storage operations in synchronous helpers and call them through `run_in_threadpool`. Keep asynchronous Speech HTTP calls in `async` helpers using `httpx.AsyncClient`.
- Update the persisted job record and call `_save_jobs()` at each meaningful state or metadata transition. Preserve the existing status semantics because the frontend maps these exact strings to progress badges.
- Treat Azure OpenAI cleaning as a faithful cleanup stage, not summarization. `_llm_clean_sync` uses the module-level system prompt and low temperature; preserve the empty-output guard. New per-upload options should be validated in `/upload`, stored in the job record, and surfaced by `/debug`/`/jobs` when relevant.
- Keep audio format handling derived from `TTS_OUTPUT_FORMAT`; do not introduce `.mp3`-only fallbacks. The stored filename extension, Blob object name, media type, and ZIP extraction behavior must remain consistent for MP3 and WAV.
- Endpoints return `HTTPException` for invalid input or missing jobs/resources. Status polling intentionally catches Azure polling errors and returns the last known job state with a status-check error rather than turning the polling request into a server error.
- Relative paths are intentional: `jobs.json` and per-job text files are resolved from the process working directory. Avoid changing this without updating the test isolation strategy and operational setup.

## Frontend conventions

- Keep the frontend dependency-free and within `static/index.html`; use the existing tab/panel structure and `fetch` calls rather than introducing a framework or bundler.
- Keep the five-second status polling and `localStorage` resume behavior coherent with backend job states. Reset and failed terminal states must stop polling and clear the saved job ID; completed current jobs retain it until reset or replacement.
- Dynamic values inserted into HTML templates must pass through `escHtml`; prefer `textContent` for plain text.
- Keep the voice selector synchronized with `TTS_VOICE_IDS` in `main.py`, and preserve the `skip_llm_cleaning` form field and history/debug indicators when changing upload UI.

## Testing conventions

- Tests are unit and mock-integration tests; they must not call Azure. Shared fixtures in `tests/conftest.py` provide fake environment variables, a `TestClient` with the FastAPI lifespan, temporary `jobs.json`, and `FakeHttpClient`.
- Patch collaborators where `main.py` looks them up, such as `main.DocumentIntelligenceClient`, `main.AzureOpenAI`, `main.httpx.AsyncClient`, and `main._process_pdf`. Use `AsyncMock` for background async tasks and preserve the existing temporary-directory isolation for filesystem assertions.
- Keep coverage organized by behavior: `test_api_*.py` for HTTP contracts, `test_di_extract.py` for paragraph/line extraction, `test_llm_clean.py` for prompt/call/output guards, `test_tts.py` for batch state transitions and ZIP/format handling, and `test_load_jobs.py` for persistence migration.
