"""
Tests for TTS polling state transitions and ZIP audio extraction.

Pure unit tests — no HTTP calls, all Azure HTTP mocked via FakeHttpClient.
"""
from __future__ import annotations

import io
import json
import zipfile
from unittest.mock import MagicMock, patch

import pytest
import main
from tests.conftest import FakeHttpClient, fake_http_response, make_zip


# ── Helpers ───────────────────────────────────────────────────────────────────

def _seed(job_id="j1"):
    main.jobs[job_id] = {
        "status": "synthesizing",
        "filename": "book.mp3",
        "blob_url": None,
        "error": None,
        "voice_id": "en-US-Ava:DragonHDLatestNeural",
    }


async def _run_poll(job_id: str, *http_responses):
    """
    Run _poll_tts_job with:
    - FakeHttpClient providing sequential responses to .get() calls
    - _blob_upload stubbed to avoid real storage calls
    - run_in_threadpool replaced with a direct synchronous call
    """
    async def fake_run_in_threadpool(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    client = FakeHttpClient(*http_responses)

    with patch("main.httpx.AsyncClient", return_value=client):
        with patch("main._blob_upload", return_value="https://blob/result"):
            with patch("main.run_in_threadpool", side_effect=fake_run_in_threadpool):
                return await main._poll_tts_job(job_id)


# ── State-transition tests ────────────────────────────────────────────────────

class TestPollTTSJobStateTransitions:
    async def test_running_leaves_status_as_synthesizing(self):
        _seed()
        running_resp = fake_http_response(200, {"status": "Running"})
        await _run_poll("j1", running_resp)
        assert main.jobs["j1"]["status"] == "synthesizing"

    async def test_failed_sets_status_to_failed(self):
        _seed()
        failed_resp = fake_http_response(200, {
            "status": "Failed",
            "properties": {"error": "Codec not supported"},
        })
        await _run_poll("j1", failed_resp)
        assert main.jobs["j1"]["status"] == "failed"
        assert "Codec not supported" in str(main.jobs["j1"]["error"])

    async def test_failed_with_no_error_property(self):
        _seed()
        failed_resp = fake_http_response(200, {"status": "Failed"})
        await _run_poll("j1", failed_resp)
        assert main.jobs["j1"]["status"] == "failed"

    async def test_404_raises_runtime_error(self):
        _seed()
        not_found = fake_http_response(404, {"error": "job not found"})
        not_found.status_code = 404

        # Override .get() to return 404
        class FakeClientWith404:
            async def __aenter__(self): return self
            async def __aexit__(self, *_): pass
            async def get(self, url, **kw): return not_found

        with patch("main.httpx.AsyncClient", return_value=FakeClientWith404()):
            with pytest.raises(RuntimeError, match="expired"):
                await main._poll_tts_job("j1")

    async def test_succeeded_sets_status_to_done(self):
        _seed()
        audio_zip = make_zip(("0001.mp3", b"AUDIO_DATA"))

        # First GET: status check → Succeeded
        status_resp = fake_http_response(200, {
            "status": "Succeeded",
            "outputs": {"result": "https://fake-zip-url"},
        })
        # Second GET: ZIP download
        zip_resp = fake_http_response(200, content=audio_zip)

        await _run_poll("j1", status_resp, zip_resp)
        assert main.jobs["j1"]["status"] == "done"
        assert main.jobs["j1"]["blob_url"] == "https://blob/result"
        assert main.jobs["j1"]["audio_size"] == len(b"AUDIO_DATA")

    async def test_succeeded_uploads_audio_bytes(self):
        _seed()
        audio_data = b"REAL_AUDIO_BYTES"
        audio_zip = make_zip(("0001.mp3", audio_data))

        status_resp = fake_http_response(200, {
            "status": "Succeeded",
            "outputs": {"result": "https://fake-zip-url"},
        })
        zip_resp = fake_http_response(200, content=audio_zip)

        captured = {}

        def fake_blob_upload(conn, container, blob_name, data):
            captured["data"] = data
            return "https://blob/result"

        async def fake_run_in_threadpool(fn, *args, **kwargs):
            return fn(*args, **kwargs)

        client = FakeHttpClient(status_resp, zip_resp)
        with patch("main.httpx.AsyncClient", return_value=client):
            with patch("main._blob_upload", side_effect=fake_blob_upload):
                with patch("main.run_in_threadpool", side_effect=fake_run_in_threadpool):
                    await main._poll_tts_job("j1")

        assert captured["data"] == audio_data


# ── ZIP extraction unit tests (pure Python, no async) ────────────────────────

class TestZIPExtraction:
    def test_sorted_picks_first_audio_file(self):
        """When multiple audio files exist, sorted order picks the first."""
        zip_bytes = make_zip(("0002.mp3", b"SECOND"), ("0001.mp3", b"FIRST"))
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            audio_names = sorted(
                n for n in zf.namelist()
                if n.lower().endswith((".mp3", ".wav"))
                and not n.startswith("__MACOSX")
            )
        assert audio_names[0] == "0001.mp3"

    def test_macosx_entries_filtered(self):
        zip_bytes = make_zip(("__MACOSX/0001.mp3", b"JUNK"), ("0001.mp3", b"REAL"))
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            audio_names = [
                n for n in zf.namelist()
                if n.lower().endswith((".mp3", ".wav"))
                and not n.startswith("__MACOSX")
            ]
        assert audio_names == ["0001.mp3"]

    def test_no_audio_in_zip_yields_empty_list(self):
        """Guard condition: if no audio found, list is empty → RuntimeError expected."""
        zip_bytes = make_zip(("summary.json", b"{}"), ("notes.txt", b"text"))
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            audio_names = [
                n for n in zf.namelist()
                if n.lower().endswith((".mp3", ".wav"))
            ]
        assert audio_names == []

    def test_wav_files_also_accepted(self):
        zip_bytes = make_zip(("output.wav", b"WAV_DATA"))
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            audio_names = [
                n for n in zf.namelist()
                if n.lower().endswith((".mp3", ".wav"))
                and not n.startswith("__MACOSX")
            ]
        assert "output.wav" in audio_names


class TestOutputFormatExtension:
    def test_mp3_format_yields_mp3_ext(self, monkeypatch):
        monkeypatch.setattr(main, "TTS_OUTPUT_FORMAT", "audio-24khz-96kbitrate-mono-mp3")
        ext = "mp3" if "mp3" in main.TTS_OUTPUT_FORMAT.lower() else "wav"
        assert ext == "mp3"

    def test_wav_format_yields_wav_ext(self, monkeypatch):
        monkeypatch.setattr(main, "TTS_OUTPUT_FORMAT", "riff-24khz-16bit-mono-pcm")
        ext = "mp3" if "mp3" in main.TTS_OUTPUT_FORMAT.lower() else "wav"
        assert ext == "wav"
