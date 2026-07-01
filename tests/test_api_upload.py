"""Tests for POST /upload."""
from __future__ import annotations

import io
from unittest.mock import AsyncMock, patch

import pytest
import main

VALID_PDF = b"%PDF-1.4 " + b"x" * 200  # > 100 bytes, .pdf extension
AVA = "en-US-Ava:DragonHDLatestNeural"
ANDREW = "en-US-Andrew:DragonHDLatestNeural"
BAD_VOICE = "en-US-BadVoice:Fake"


def _upload(client, *, content=VALID_PDF, filename="doc.pdf",
            content_type="application/pdf", voice_id=None, skip_llm=None):
    data = {}
    if voice_id is not None:
        data["voice_id"] = voice_id
    if skip_llm is not None:
        data["skip_llm_cleaning"] = "true" if skip_llm else "false"
    return client.post(
        "/upload",
        files={"file": (filename, io.BytesIO(content), content_type)},
        data=data,
    )


class TestUploadValidation:
    def test_rejects_non_pdf_extension_and_content_type(self, client):
        resp = _upload(client, filename="doc.txt", content_type="text/plain")
        assert resp.status_code == 400
        assert "PDF" in resp.json()["detail"]

    def test_accepts_pdf_extension_with_octet_stream(self, client):
        with patch("main._process_pdf", new=AsyncMock()):
            resp = _upload(client, filename="doc.pdf", content_type="application/octet-stream")
        assert resp.status_code == 200

    def test_accepts_pdf_content_type_without_extension(self, client):
        with patch("main._process_pdf", new=AsyncMock()):
            resp = _upload(client, filename="upload", content_type="application/pdf")
        assert resp.status_code == 200

    def test_rejects_file_under_100_bytes(self, client):
        resp = _upload(client, content=b"%PDF " + b"x" * 10)
        assert resp.status_code == 400
        assert "empty" in resp.json()["detail"]

    def test_rejects_invalid_voice_id(self, client):
        with patch("main._process_pdf", new=AsyncMock()):
            resp = _upload(client, voice_id=BAD_VOICE)
        assert resp.status_code == 400
        assert "Invalid voice_id" in resp.json()["detail"]

    def test_accepts_every_valid_voice_id(self, client):
        for voice in main.TTS_VOICE_IDS:
            with patch("main._process_pdf", new=AsyncMock()):
                resp = _upload(client, voice_id=voice)
            assert resp.status_code == 200, f"Rejected valid voice: {voice}"


class TestJobCreation:
    def test_returns_job_id(self, client):
        with patch("main._process_pdf", new=AsyncMock()):
            resp = _upload(client)
        assert resp.status_code == 200
        assert "job_id" in resp.json()

    def test_job_stored_with_extracting_status(self, client):
        with patch("main._process_pdf", new=AsyncMock()):
            job_id = _upload(client).json()["job_id"]
        assert main.jobs[job_id]["status"] == "extracting"

    def test_filename_stem_used(self, client):
        with patch("main._process_pdf", new=AsyncMock()):
            job_id = _upload(client, filename="my_book.pdf").json()["job_id"]
        assert main.jobs[job_id]["filename"] == "my_book.mp3"

    def test_voice_id_stored(self, client):
        with patch("main._process_pdf", new=AsyncMock()):
            job_id = _upload(client, voice_id=ANDREW).json()["job_id"]
        assert main.jobs[job_id]["voice_id"] == ANDREW

    def test_skip_llm_cleaning_true_stored(self, client):
        with patch("main._process_pdf", new=AsyncMock()):
            job_id = _upload(client, skip_llm=True).json()["job_id"]
        assert main.jobs[job_id]["skip_llm_cleaning"] is True

    def test_skip_llm_cleaning_false_stored(self, client):
        with patch("main._process_pdf", new=AsyncMock()):
            job_id = _upload(client, skip_llm=False).json()["job_id"]
        assert main.jobs[job_id]["skip_llm_cleaning"] is False

    def test_created_at_is_set(self, client):
        with patch("main._process_pdf", new=AsyncMock()):
            job_id = _upload(client).json()["job_id"]
        created_at = main.jobs[job_id].get("created_at", "")
        assert "T" in created_at  # ISO format

    def test_default_voice_is_in_allowed_list(self, client):
        with patch("main._process_pdf", new=AsyncMock()):
            job_id = _upload(client).json()["job_id"]  # no voice_id provided
        assert main.jobs[job_id]["voice_id"] in main.TTS_VOICE_IDS

    def test_blob_url_initially_none(self, client):
        with patch("main._process_pdf", new=AsyncMock()):
            job_id = _upload(client).json()["job_id"]
        assert main.jobs[job_id]["blob_url"] is None
