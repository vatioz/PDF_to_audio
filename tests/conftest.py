"""
Shared fixtures for the test suite.

The fake-env block MUST execute before `import main`, because main calls
_require() at module level.  conftest.py is loaded by pytest before any
test module is imported, so placing setdefault() here guarantees ordering.
"""
from __future__ import annotations

import io
import os
import zipfile

import pytest

# ── Patch env vars BEFORE main is imported ────────────────────────────────────
_FAKE_ENV = {
    "AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT": "https://fake-di.cognitiveservices.azure.com",
    "AZURE_DOCUMENT_INTELLIGENCE_KEY":      "fake-di-key",
    "AZURE_SPEECH_RESOURCE_NAME":           "fake-speech",
    "AZURE_SPEECH_KEY":                     "fake-speech-key",
    "AZURE_STORAGE_CONNECTION_STRING": (
        "DefaultEndpointsProtocol=https;AccountName=fake;"
        "AccountKey=Zm9v;EndpointSuffix=core.windows.net"
    ),
    "AZURE_STORAGE_CONTAINER": "audio",
}
for _k, _v in _FAKE_ENV.items():
    os.environ.setdefault(_k, _v)

# ── Safe to import now ────────────────────────────────────────────────────────
import main  # noqa: E402
from fastapi.testclient import TestClient


# ── Job-isolation fixtures ────────────────────────────────────────────────────

@pytest.fixture()
def tmp_jobs_file(tmp_path, monkeypatch):
    """Redirect JOBS_FILE to a per-test temp directory."""
    jobs_file = tmp_path / "jobs.json"
    monkeypatch.setattr(main, "JOBS_FILE", jobs_file)
    return jobs_file


@pytest.fixture(autouse=True)
def clear_jobs(tmp_jobs_file):  # depends on tmp_jobs_file so JOBS_FILE is redirected first
    """Clear the in-memory jobs dict before and after every test."""
    main.jobs.clear()
    yield
    main.jobs.clear()


# ── HTTP test client ──────────────────────────────────────────────────────────

@pytest.fixture()
def client(tmp_jobs_file):
    """
    FastAPI TestClient.  The lifespan runs _load_jobs(); since tmp_jobs_file
    doesn't exist yet, it sets jobs = {} which is exactly what we want.
    """
    with TestClient(app=main.app, raise_server_exceptions=True) as c:
        yield c


# ── Helpers shared across test modules ───────────────────────────────────────

def make_zip(*entries: tuple[str, bytes]) -> bytes:
    """Build an in-memory ZIP containing the given (name, data) pairs."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


class FakeHttpClient:
    """Minimal async context-manager HTTP client for mocking httpx."""

    def __init__(self, *responses):
        self._responses = list(responses)
        self._call = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    def _next(self):
        resp = self._responses[self._call]
        self._call += 1
        return resp

    async def get(self, url, **kw):
        return self._next()

    async def put(self, url, **kw):
        return self._next()


def fake_http_response(status: int, body=None, *, content: bytes = b""):
    """Build a minimal mock HTTP response."""
    from unittest.mock import MagicMock
    r = MagicMock()
    r.status_code = status
    r.json.return_value = body or {}
    r.content = content
    if status >= 400:
        r.raise_for_status.side_effect = Exception(f"HTTP {status}")
    else:
        r.raise_for_status.return_value = None
    return r
