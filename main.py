"""
PDF to Audio — local web app
PDF → Azure Document Intelligence (text) → Azure Speech Batch Synthesis → MP3

Run with:  uvicorn main:app --reload
"""
from __future__ import annotations

import io
import html
import ipaddress
import json
import logging
import os
import re
import socket
import uuid
import zipfile
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.core.credentials import AzureKeyCredential
from azure.storage.blob import BlobServiceClient
from dotenv import load_dotenv
from openai import OpenAI
from fastapi import BackgroundTasks, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

load_dotenv()

# ── Logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

# ── Config ────────────────────────────────────────────────────────────────────


_MISSING_CONFIGURATION: list[str] = []


def _require(name: str) -> str:
    val = os.getenv(name, "").strip()
    if not val:
        _MISSING_CONFIGURATION.append(name)
    return val


DI_ENDPOINT = _require("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT")
DI_KEY = _require("AZURE_DOCUMENT_INTELLIGENCE_KEY")
SPEECH_RESOURCE_NAME = _require("AZURE_SPEECH_RESOURCE_NAME")
SPEECH_KEY = _require("AZURE_SPEECH_KEY")
STORAGE_CONN_STR = _require("AZURE_STORAGE_CONNECTION_STRING")
STORAGE_CONTAINER = _require("AZURE_STORAGE_CONTAINER")

TTS_VOICE_ID = os.getenv("TTS_VOICE_ID", "en-US-Ava:DragonHDLatestNeural")
TTS_VOICE_IDS: list[str] = [
    "en-US-Ava:DragonHDLatestNeural",
    "en-US-Andrew:DragonHDLatestNeural",
    "en-US-Adam:DragonHDLatestNeural",
    "en-US-Alloy:DragonHDLatestNeural",
    "en-US-Aria:DragonHDLatestNeural",
    "en-US-Nova:DragonHDLatestNeural",
]
TTS_OUTPUT_FORMAT = os.getenv("TTS_OUTPUT_FORMAT", "audio-24khz-96kbitrate-mono-mp3")

# Azure OpenAI — optional; if not set, LLM text cleaning is skipped
AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT", "").strip()
AZURE_OPENAI_KEY = os.getenv("AZURE_OPENAI_KEY", "").strip()
AZURE_OPENAI_DEPLOYMENT = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o").strip()
LLM_CLEANING_ENABLED = bool(AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_KEY)


def _ensure_configured() -> None:
    if _MISSING_CONFIGURATION:
        names = ", ".join(_MISSING_CONFIGURATION)
        raise RuntimeError(f"Azure configuration is incomplete. Set these environment variables in .env: {names}")

SPEECH_API_BASE = (
    f"https://{SPEECH_RESOURCE_NAME}.cognitiveservices.azure.com"
    "/texttospeech/batchsyntheses"
)
SPEECH_API_VERSION = "2024-04-01"

DATA_DIR = Path(os.getenv("DATA_DIR", "."))
JOBS_FILE = DATA_DIR / "jobs.json"
RAW_TEXT_SUFFIX = "_text.txt"
CLEAN_TEXT_SUFFIX = "_text_clean.txt"
WEB_FETCH_TIMEOUT = 15.0
WEB_MAX_BYTES = 2_000_000
WEB_MAX_REDIRECTS = 3
WEB_MIN_ARTICLE_CHARS = 200
_PAYWALL_MARKERS = (
    "subscribe to continue",
    "subscription required",
    "sign in to continue",
    "log in to continue",
    "this article is for subscribers",
)

# ── State ─────────────────────────────────────────────────────────────────────

# Persisted to jobs.json:
#   status   : "extracting" | "cleaning" | "synthesizing" | "done" | "failed"
#   blob_url : str | null   — Azure Blob URL of the final audio file
#   filename : str          — suggested download filename
#   error    : str | null
jobs: dict[str, dict] = {}


def _load_jobs() -> None:
    global jobs
    if JOBS_FILE.exists():
        with JOBS_FILE.open() as f:
            jobs = json.load(f)
        # Processing jobs cannot be fully resumed after restart, so the user
        # can submit the source again instead of duplicating work.
        _non_resumable = {"extracting", "cleaning", "synthesizing"}
        changed = False
        for job in jobs.values():
            if job["status"] in _non_resumable:
                job["status"] = "failed"
                job["error"] = (
                    "Server restarted during processing. "
                    "Please submit the source again."
                )
                changed = True
            if "created_at" not in job:
                job["created_at"] = "2026-06-30T09:00:00"
                changed = True
        if changed:
            _save_jobs()
    else:
        jobs = {}


def _save_jobs() -> None:
    JOBS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with JOBS_FILE.open("w") as f:
        json.dump(jobs, f, indent=2)


def _data_path(filename: str) -> Path:
    return DATA_DIR / filename


def _text_path(job_id: str, *, cleaned: bool = False) -> Path:
    suffix = CLEAN_TEXT_SUFFIX if cleaned else RAW_TEXT_SUFFIX
    return _data_path(f"{job_id}{suffix}")


# ── App lifecycle ─────────────────────────────────────────────────────────────


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _load_jobs()
    logger.info("Loaded %d job(s) from %s", len(jobs), JOBS_FILE)
    yield


app = FastAPI(title="PDF to Audio", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/", include_in_schema=False)
async def root() -> FileResponse:
    return FileResponse("static/index.html")


# ── Azure: Document Intelligence ──────────────────────────────────────────────

_SKIP_ROLES = {"pageNumber", "pageHeader", "pageFooter"}


def _di_extract_sync(pdf_bytes: bytes) -> str:
    """
    Synchronous Document Intelligence call — runs in a thread pool.
    Returns clean plain text suitable for TTS.
    """
    client = DocumentIntelligenceClient(DI_ENDPOINT, AzureKeyCredential(DI_KEY))
    poller = client.begin_analyze_document(
        "prebuilt-read",
        body=io.BytesIO(pdf_bytes),
        content_type="application/octet-stream",
    )
    result = poller.result()

    # ── Diagnostic: log role distribution so we can see what's being filtered ──
    if result.paragraphs:
        role_counts: dict[str, int] = {}
        for para in result.paragraphs:
            role = getattr(para, "role", None) or "body"
            role_counts[role] = role_counts.get(role, 0) + 1
        logger.info("[DI] %d paragraphs found. Roles: %s", len(result.paragraphs), role_counts)
    page_count = len(result.pages) if result.pages else 0
    logger.info("[DI] Pages detected by Document Intelligence: %d", page_count)

    parts: list[str] = []

    if result.paragraphs:
        skipped = 0
        for para in result.paragraphs:
            role = getattr(para, "role", None)
            if role in _SKIP_ROLES:
                skipped += 1
                continue
            text = (para.content or "").strip()
            if len(text) > 3:
                parts.append(text)
        if skipped:
            logger.info("[DI] Skipped %d paragraph(s) with roles: %s", skipped, _SKIP_ROLES)

    if not parts and result.pages:
        # Fallback: extract line-by-line (e.g. for scanned PDFs without paragraph structure)
        logger.info("[DI] No paragraphs found — falling back to line-by-line extraction")
        for page in result.pages:
            if page.lines:
                for line in page.lines:
                    text = (line.content or "").strip()
                    if len(text) > 3:
                        parts.append(text)

    logger.info("[DI] Final extracted text: %d parts, %d total chars",
                len(parts), sum(len(p) for p in parts))
    return "\n\n".join(parts)


# ── Azure: Speech Batch Synthesis ─────────────────────────────────────────────


async def _submit_tts_job(job_id: str, text: str, voice_id: str) -> None:
    """Submit a new batch synthesis job to Azure Speech Service."""
    url = f"{SPEECH_API_BASE}/{job_id}?api-version={SPEECH_API_VERSION}"
    payload = {
        "inputKind": "PlainText",
        "inputs": [{"content": text}],
        "synthesisConfig": {"voice": voice_id},
        "properties": {
            "outputFormat": TTS_OUTPUT_FORMAT,
            "concatenateResult": True,  # Azure stitches all chunks into one file
        },
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.put(
            url,
            json=payload,
            headers={"Ocp-Apim-Subscription-Key": SPEECH_KEY},
        )
    if resp.status_code not in (200, 201):
        raise RuntimeError(f"Speech API error {resp.status_code}: {resp.text[:400]}")
    logger.info("[%s] TTS batch job submitted (%d chars)", job_id, len(text))


async def _poll_tts_job(job_id: str) -> dict:
    """
    Query Azure Speech batch status for job_id.
    If Succeeded: downloads the result ZIP, extracts the audio, uploads to blob.
    Returns the updated job dict.
    """
    url = f"{SPEECH_API_BASE}/{job_id}?api-version={SPEECH_API_VERSION}"
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(url, headers={"Ocp-Apim-Subscription-Key": SPEECH_KEY})

    if resp.status_code == 404:
        raise RuntimeError("Azure batch job not found — it may have expired (7-day TTL).")
    resp.raise_for_status()

    data = resp.json()
    azure_status: str = data.get("status", "")
    logger.info("[%s] Azure TTS status: %s", job_id, azure_status)

    job = jobs[job_id]

    if azure_status == "Succeeded":
        zip_url: str = data["outputs"]["result"]

        # Download result ZIP (allow up to 3 minutes for large files)
        async with httpx.AsyncClient(timeout=180.0) as client:
            zip_resp = await client.get(
                zip_url,
                headers={"Ocp-Apim-Subscription-Key": SPEECH_KEY},
                follow_redirects=True,
            )
        zip_resp.raise_for_status()

        # Extract audio file — sorted so 0001.mp3 comes first
        with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
            all_names = zf.namelist()
            logger.info("[%s] ZIP contents: %s", job_id,
                        [(n, zf.getinfo(n).file_size) for n in all_names])
            audio_names = sorted(
                n
                for n in all_names
                if n.lower().endswith((".mp3", ".wav")) and not n.startswith("__MACOSX")
            )
            if not audio_names:
                raise RuntimeError("No audio file found in result ZIP.")
            audio_bytes = zf.read(audio_names[0])
            logger.info("[%s] Extracted %s (%d bytes)", job_id, audio_names[0], len(audio_bytes))

        # Determine output extension from format name
        ext = _audio_extension()
        blob_name = f"{job_id}.{ext}"

        # Upload to blob
        blob_url: str | None = None
        try:
            blob_url = await run_in_threadpool(
                _blob_upload, STORAGE_CONN_STR, STORAGE_CONTAINER, blob_name, audio_bytes
            )
            logger.info("[%s] Uploaded to blob: %s", job_id, blob_name)
        except Exception as e:
            logger.warning("[%s] Blob upload failed: %s", job_id, e)

        job["status"] = "done"
        job["blob_url"] = blob_url
        job["audio_size"] = len(audio_bytes)
        # Keep the original PDF-derived filename; only update the extension
        original_stem = Path(job["filename"]).stem
        job["filename"] = f"{original_stem}.{ext}"
        _save_jobs()

    elif azure_status == "Failed":
        err_detail = data.get("properties", {}).get("error", "Azure TTS job failed.")
        job["status"] = "failed"
        job["error"] = str(err_detail)
        _save_jobs()
        logger.error("[%s] TTS job failed: %s", job_id, err_detail)

    # "Running" / "NotStarted" → no state change, return current job
    return job


# ── Azure OpenAI: LLM text cleaning ────────────────────────────────────────────

_LLM_SYSTEM_PROMPT = """\
You are preparing text that was extracted from a PDF for text-to-speech (TTS) audio conversion.
The extraction process often leaves behind layout artifacts that make the audio sound broken.

Fix the text by doing ALL of the following:
1. Remove page headers and footers: these are short repeated lines (document title, chapter name,
   date, page number) that appear mid-paragraph and interrupt the sentence flow.
2. Remove any table of contents section entirely.
3. Convert data tables and structured lists into natural, flowing prose that conveys the same
   information as complete sentences.
4. Rejoin words that were hyphenated across a line or page break
   (e.g. "program-\nming" → "programming").
5. Preserve ALL meaningful content — do NOT summarise, paraphrase, or shorten the text.

Output ONLY the cleaned text. No commentary, no explanation, no markdown formatting.
"""


def _llm_clean_sync(text: str) -> str:
    """Synchronous Azure OpenAI call — run via run_in_threadpool."""
    endpoint = AZURE_OPENAI_ENDPOINT.rstrip("/")
    if endpoint.endswith("/openai/v1"):
        base_url = f"{endpoint}/"
    else:
        base_url = f"{endpoint}/openai/v1/"
    client = OpenAI(
        base_url=base_url,
        api_key=AZURE_OPENAI_KEY,
    )
    response = client.responses.create(
        model=AZURE_OPENAI_DEPLOYMENT,
        instructions=_LLM_SYSTEM_PROMPT,
        input=text,
    )
    result = response.output_text or ""
    if not result.strip():
        raise ValueError("LLM cleaning returned empty text — aborting to avoid submitting blank audio.")
    result = result.strip()
    logger.info(
        "LLM cleaning: %d chars in → %d chars out (tokens: %s)",
        len(text), len(result), response.usage,
    )
    return result


# ── Azure: Blob Storage helpers ────────────────────────────────────────────


def _blob_upload(conn_str: str, container: str, blob_name: str, data: bytes) -> str:
    svc = BlobServiceClient.from_connection_string(conn_str)
    client = svc.get_blob_client(container, blob_name)
    client.upload_blob(data, overwrite=True)
    return client.url


def _blob_download(
    conn_str: str,
    container: str,
    blob_name: str,
    *,
    offset: int | None = None,
    length: int | None = None,
) -> bytes:
    svc = BlobServiceClient.from_connection_string(conn_str)
    client = svc.get_blob_client(container, blob_name)
    if offset is None and length is None:
        return client.download_blob().readall()
    return client.download_blob(offset=offset, length=length).readall()


def _blob_size(conn_str: str, container: str, blob_name: str) -> int:
    svc = BlobServiceClient.from_connection_string(conn_str)
    client = svc.get_blob_client(container, blob_name)
    return client.get_blob_properties().size


def _audio_extension() -> str:
    return "mp3" if "mp3" in TTS_OUTPUT_FORMAT.lower() else "wav"


def _audio_media_type(extension: str) -> str:
    return "audio/mpeg" if extension == "mp3" else "audio/wav"


def _validate_web_url(value: str) -> str:
    url = value.strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only public HTTP or HTTPS web-page addresses are accepted.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Web-page addresses must use a valid port.") from exc
    if parsed.username or parsed.password or port not in (None, 80, 443):
        raise ValueError("Web-page addresses must not contain authentication or unsafe ports.")
    host = parsed.hostname.lower().rstrip(".")
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise ValueError("Local and private web-page addresses are not allowed.")
    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            addresses = {ipaddress.ip_address(info[4][0]) for info in socket.getaddrinfo(host, None)}
        except OSError as exc:
            raise ValueError("The web-page host could not be resolved.") from exc
    if any(address.is_private or address.is_loopback or address.is_link_local or address.is_reserved for address in addresses):
        raise ValueError("Local and private web-page addresses are not allowed.")
    return url


class _ArticleParser(HTMLParser):
    _SKIP_TAGS = {"script", "style", "nav", "header", "footer", "aside", "form", "noscript"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self._title_depth = 0
        self._skip_elements: list[str] = []
        self._article_depth = 0
        self._current: list[str] | None = None
        self.paragraphs: list[str] = []
        self.article_paragraphs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attrs_dict = dict(attrs)
        classes = (attrs_dict.get("class") or "").lower()
        if tag == "title":
            self._title_depth += 1
        if tag in self._SKIP_TAGS or any(word in classes for word in ("nav", "advert", "sidebar", "cookie", "footer", "header")):
            self._skip_elements.append(tag)
        if tag in {"article", "main"}:
            self._article_depth += 1
        if tag in {"p", "h1", "h2", "h3", "li"} and not self._skip_elements:
            self._current = []

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "title" and self._title_depth:
            self._title_depth -= 1
        if tag in {"p", "h1", "h2", "h3", "li"} and self._current is not None and not self._skip_elements:
            text = re.sub(r"\s+", " ", html.unescape("".join(self._current))).strip()
            if text:
                self.paragraphs.append(text)
                if self._article_depth:
                    self.article_paragraphs.append(text)
            self._current = None
        if tag in {"article", "main"} and self._article_depth:
            self._article_depth -= 1
        if self._skip_elements and self._skip_elements[-1] == tag:
            self._skip_elements.pop()

    def handle_data(self, data: str) -> None:
        if self._title_depth:
            self.title_parts.append(data)
        if self._current is not None and not self._skip_elements:
            self._current.append(data)


async def _fetch_web_page(url: str) -> tuple[str, str]:
    current = _validate_web_url(url)
    async with httpx.AsyncClient(timeout=WEB_FETCH_TIMEOUT, follow_redirects=False) as client:
        for redirect_count in range(WEB_MAX_REDIRECTS + 1):
            _validate_web_url(current)
            async with client.stream("GET", current, headers={"User-Agent": "PDF-to-audio/1.0"}) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location or redirect_count == WEB_MAX_REDIRECTS:
                        raise ValueError("The web page redirected too many times.")
                    current = _validate_web_url(urljoin(current, location))
                    continue
                if response.status_code in {401, 402, 403}:
                    raise ValueError("The web page requires authentication or a subscription.")
                response.raise_for_status()
                if int(response.headers.get("content-length", "0") or 0) > WEB_MAX_BYTES:
                    raise ValueError("The web page is too large to process.")
                if "html" not in response.headers.get("content-type", "").lower():
                    raise ValueError("The address did not return an HTML web page.")
                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > WEB_MAX_BYTES:
                        raise ValueError("The web page is too large to process.")
                    chunks.append(chunk)
                content = b"".join(chunks)
            parser = _ArticleParser()
            decoded = content.decode(response.encoding or "utf-8", errors="replace")
            if any(marker in decoded.lower() for marker in _PAYWALL_MARKERS):
                raise ValueError("The web page requires authentication or a subscription.")
            parser.feed(decoded)
            paragraphs = parser.article_paragraphs or parser.paragraphs
            text = "\n\n".join(paragraphs)
            if len(text) < WEB_MIN_ARTICLE_CHARS:
                raise ValueError("No credible article body could be extracted from the web page.")
            title = re.sub(r"\s+", " ", html.unescape("".join(parser.title_parts))).strip()
            return text, title or urlparse(current).netloc
    raise ValueError("The web page could not be fetched.")


@dataclass(frozen=True)
class _AudioArtifact:
    extension: str
    blob_name: str


def _audio_artifact_details(job_id: str, job: dict) -> _AudioArtifact:
    filename = job.get("filename", "")
    suffix = Path(filename).suffix.lower() if isinstance(filename, str) else ""
    extension = suffix[1:] if suffix in {".mp3", ".wav"} else _audio_extension()
    return _AudioArtifact(extension, f"{job_id}.{extension}")


def _require_completed_audio_job(job_id: str) -> dict:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job["status"] != "done":
        raise HTTPException(
            status_code=400, detail=f"Audio not ready (status: {job['status']})."
        )
    if not job.get("blob_url"):
        raise HTTPException(status_code=500, detail="Audio unavailable — no blob URL stored.")

    return job


async def _download_audio(
    blob_name: str,
    *,
    offset: int | None = None,
    length: int | None = None,
) -> bytes:
    try:
        if offset is None and length is None:
            return await run_in_threadpool(
                _blob_download, STORAGE_CONN_STR, STORAGE_CONTAINER, blob_name
            )
        return await run_in_threadpool(
            _blob_download,
            STORAGE_CONN_STR,
            STORAGE_CONTAINER,
            blob_name,
            offset=offset,
            length=length,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to retrieve audio from blob storage: {exc}"
        )


async def _get_audio_size(blob_name: str) -> int:
    try:
        return await run_in_threadpool(
            _blob_size, STORAGE_CONN_STR, STORAGE_CONTAINER, blob_name
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to retrieve audio metadata from blob storage: {exc}",
        )


def _parse_byte_range(range_header: str | None, total: int) -> tuple[int, int] | None:
    if not range_header:
        return None
    if total <= 0:
        raise ValueError("No bytes are available.")

    unit, separator, value = range_header.partition("=")
    if separator != "=" or unit.strip().lower() != "bytes" or "," in value:
        raise ValueError("Only one byte range is supported.")

    start_text, separator, end_text = value.strip().partition("-")
    if separator != "-":
        raise ValueError("Invalid byte range.")

    try:
        if not start_text:
            suffix_length = int(end_text)
            if suffix_length <= 0:
                raise ValueError("Invalid byte range.")
            start = max(total - suffix_length, 0)
            end = total - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text else total - 1
            if start < 0 or start >= total or end < start:
                raise ValueError("Invalid byte range.")
            end = min(end, total - 1)
    except ValueError as exc:
        raise ValueError("Invalid byte range.") from exc

    return start, end


# ── Background processing task ────────────────────────────────────────────────


async def _process_source(job_id: str, source: bytes | str, source_type: str, voice_id: str, skip_llm: bool) -> None:
    """
    Background task: extract text from PDF then submit the TTS batch job.
    Updates jobs[job_id] state throughout.
    """
    try:
        _ensure_configured()
        if source_type == "pdf":
            logger.info("[%s] Starting DI extraction (%d bytes)", job_id, len(source))
            text = await run_in_threadpool(_di_extract_sync, source)
        else:
            logger.info("[%s] Starting web-page extraction", job_id)
            text, title = await _fetch_web_page(source)
            jobs[job_id]["display_title"] = title

        if not text.strip():
            raise ValueError("No readable text could be extracted from the source.")

        logger.info("[%s] Extracted %d chars.", job_id, len(text))

        # ── Save raw extracted text to disk for inspection ─────────────────
        _text_path(job_id).write_text(text, encoding="utf-8")

        jobs[job_id]["char_count"] = len(text)
        _save_jobs()

        # ── LLM text cleaning (optional) ─────────────────────────────
        if LLM_CLEANING_ENABLED and not skip_llm:
            jobs[job_id]["status"] = "cleaning"
            _save_jobs()
            logger.info("[%s] Running LLM text cleanup...", job_id)
            text = await run_in_threadpool(_llm_clean_sync, text)
            _text_path(job_id, cleaned=True).write_text(text, encoding="utf-8")
            logger.info("[%s] LLM-cleaned text: %d chars.", job_id, len(text))
            jobs[job_id]["char_count"] = len(text)
            _save_jobs()
        elif skip_llm:
            logger.info("[%s] LLM cleaning skipped (per-request toggle).", job_id)
        else:
            logger.info("[%s] LLM cleaning skipped (AZURE_OPENAI_ENDPOINT not set).", job_id)

        # ── Submit TTS batch job ───────────────────────────────────
        logger.info("[%s] Submitting TTS job (%d chars).", job_id, len(text))
        await _submit_tts_job(job_id, text, voice_id)

        jobs[job_id]["status"] = "synthesizing"
        _save_jobs()

    except Exception as exc:
        logger.exception("[%s] Processing failed", job_id)
        jobs[job_id]["status"] = "failed"
        jobs[job_id]["error"] = str(exc)
        _save_jobs()


async def _process_pdf(job_id: str, pdf_bytes: bytes, voice_id: str, skip_llm: bool) -> None:
    await _process_source(job_id, pdf_bytes, "pdf", voice_id, skip_llm)


async def _process_web_page(job_id: str, url: str, voice_id: str, skip_llm: bool) -> None:
    await _process_source(job_id, url, "web_page", voice_id, skip_llm)


# ── Endpoints ─────────────────────────────────────────────────────────────────


@app.post("/upload")
async def upload(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    voice_id: str | None = Form(default=None),
    skip_llm_cleaning: bool = Form(False),
):
    content_type = file.content_type or ""
    filename = file.filename or "document.pdf"

    if "pdf" not in content_type.lower() and not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted.")

    pdf_bytes = await file.read()
    if len(pdf_bytes) < 100:
        raise HTTPException(status_code=400, detail="Uploaded file appears to be empty.")

    if voice_id is None:
        voice_id = TTS_VOICE_ID
    if voice_id not in TTS_VOICE_IDS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid voice_id '{voice_id}'. Valid options: {TTS_VOICE_IDS}",
        )

    job_id = str(uuid.uuid4())
    stem = Path(filename).stem

    jobs[job_id] = {
        "status": "extracting",
        "blob_url": None,
        "filename": f"{stem}.{_audio_extension()}",
        "error": None,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
        "voice_id": voice_id,
        "skip_llm_cleaning": skip_llm_cleaning,
    }
    _save_jobs()

    background_tasks.add_task(_process_pdf, job_id, pdf_bytes, voice_id, skip_llm_cleaning)
    logger.info("[%s] Job created for '%s' (voice=%s, skip_llm=%s)", job_id, filename, voice_id, skip_llm_cleaning)
    return {"job_id": job_id}


@app.post("/web-page")
async def upload_web_page(
    background_tasks: BackgroundTasks,
    url: str = Form(...),
    voice_id: str | None = Form(default=None),
    skip_llm_cleaning: bool = Form(False),
):
    try:
        url = _validate_web_url(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if voice_id is None:
        voice_id = TTS_VOICE_ID
    if voice_id not in TTS_VOICE_IDS:
        raise HTTPException(status_code=400, detail=f"Invalid voice_id '{voice_id}'. Valid options: {TTS_VOICE_IDS}")
    job_id = str(uuid.uuid4())
    host = urlparse(url).hostname or "web-page"
    jobs[job_id] = {
        "status": "extracting", "blob_url": None, "filename": f"{host}.{_audio_extension()}", "error": None,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
        "voice_id": voice_id, "skip_llm_cleaning": skip_llm_cleaning,
        "source_type": "web_page", "source_url": url, "display_title": host,
    }
    _save_jobs()
    background_tasks.add_task(_process_web_page, job_id, url, voice_id, skip_llm_cleaning)
    return {"job_id": job_id}


@app.get("/status/{job_id}")
async def get_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    # Actively poll Azure only when we're waiting on the TTS job
    if job["status"] == "synthesizing":
        try:
            job = await _poll_tts_job(job_id)
        except Exception as exc:
            logger.error("[%s] Status poll failed: %s", job_id, exc)
            # Return current known state rather than a 500
            return {
                "status": job["status"],
                "filename": job.get("filename"),
                "error": f"Status check error: {exc}",
            }

    return {
        "status": job["status"],
        "filename": job.get("filename"),
        "voice_id": job.get("voice_id"),
        "source_type": job.get("source_type", "pdf"),
        "display_title": job.get("display_title"),
        "source_url": job.get("source_url"),
        "error": job.get("error"),
    }


@app.get("/config-status")
async def config_status():
    return {
        "configured": not _MISSING_CONFIGURATION,
        "missing": list(_MISSING_CONFIGURATION),
    }


@app.get("/jobs")
async def list_jobs():
    """Return all jobs, newest first."""
    result = [
        {
            "job_id": jid,
            **{key: value for key, value in job.items() if key != "blob_url"},
        }
        for jid, job in jobs.items()
    ]
    result.sort(key=lambda j: j.get("created_at", ""), reverse=True)
    return result


@app.get("/debug/{job_id}")
async def debug_job(job_id: str):
    """Diagnostic endpoint — shows text stats and preview for raw and cleaned text."""
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    def _file_stats(path: Path) -> dict:
        if not path.exists():
            return {"file_exists": False}
        content = path.read_text(encoding="utf-8")
        paragraphs = [p for p in content.split("\n\n") if p.strip()]
        return {
            "file_exists": True,
            "char_count": len(content),
            "paragraph_count": len(paragraphs),
            "preview": content[:200],
        }

    return {
        "job_id": job_id,
        "status": job["status"],
        "voice_id": job.get("voice_id"),
        "skip_llm_cleaning": job.get("skip_llm_cleaning"),
        "source_type": job.get("source_type", "pdf"),
        "display_title": job.get("display_title"),
        "source_url": job.get("source_url"),
        "raw_text": _file_stats(_text_path(job_id)),
        "clean_text": _file_stats(_text_path(job_id, cleaned=True)),
        "error": job.get("error"),
    }


@app.get("/download/{job_id}")
async def download(job_id: str):
    job = _require_completed_audio_job(job_id)
    artifact = _audio_artifact_details(job_id, job)
    audio = await _download_audio(artifact.blob_name)

    filename = job.get("filename", f"{job_id}.mp3")
    media_type = _audio_media_type(artifact.extension)

    return StreamingResponse(
        io.BytesIO(audio),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/stream/{job_id}")
async def stream_audio(
    job_id: str,
    range_header: str | None = Header(default=None, alias="Range"),
):
    job = _require_completed_audio_job(job_id)
    artifact = _audio_artifact_details(job_id, job)
    extension = artifact.extension
    blob_name = artifact.blob_name
    stored_size = job.get("audio_size")
    total = stored_size if isinstance(stored_size, int) and stored_size >= 0 else None
    audio: bytes | None = None
    if total is None and range_header:
        total = await _get_audio_size(blob_name)
    if total is None:
        audio = await _download_audio(blob_name)
        total = len(audio)
    filename = job.get("filename", f"{job_id}.{extension}")
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": f'inline; filename="{filename}"',
    }

    try:
        byte_range = _parse_byte_range(range_header, total)
    except ValueError as exc:
        raise HTTPException(
            status_code=416,
            detail="Requested byte range is not satisfiable.",
            headers={"Content-Range": f"bytes */{total}"},
        ) from exc

    status_code = 200
    if byte_range is None:
        if audio is None:
            audio = await _download_audio(blob_name)
        payload = audio
        headers["Content-Length"] = str(len(payload))
    else:
        start, end = byte_range
        if audio is None:
            audio = await _download_audio(
                blob_name, offset=start, length=end - start + 1
            )
            expected_length = end - start + 1
            if len(audio) == total and expected_length != total:
                payload = audio[start:end + 1]
            elif len(audio) == expected_length:
                payload = audio
            else:
                raise HTTPException(
                    status_code=500,
                    detail="Audio range returned an unexpected number of bytes.",
                )
        else:
            payload = audio[start:end + 1]
        status_code = 206
        headers.update({
            "Content-Length": str(len(payload)),
            "Content-Range": f"bytes {start}-{end}/{total}",
        })

    return StreamingResponse(
        io.BytesIO(payload),
        status_code=status_code,
        media_type=_audio_media_type(extension),
        headers=headers,
    )


@app.get("/download/{job_id}/text")
async def download_text(job_id: str):
    """Download cleaned text (falls back to raw) as a plain-text file."""
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found.")

    clean_file = _text_path(job_id, cleaned=True)
    raw_file = _text_path(job_id)

    if clean_file.exists():
        text_path, label = clean_file, "clean"
    elif raw_file.exists():
        text_path, label = raw_file, "raw"
    else:
        raise HTTPException(status_code=404, detail="No text file available for this job.")

    stem = Path(jobs[job_id].get("filename", job_id)).stem
    return StreamingResponse(
        io.BytesIO(text_path.read_bytes()),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{stem}_{label}.txt"'},
    )
