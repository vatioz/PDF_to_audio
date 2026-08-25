"""Tests for audio download, inline playback, and text download endpoints."""
from __future__ import annotations

from unittest.mock import patch
import pytest
import main

_AUDIO = b"\xff\xfb\x90\x00" * 64  # fake MP3 header bytes


def _seed(job_id="j1", status="done", filename="book.mp3", blob_url=None, audio_size=None):
    main.jobs[job_id] = {
        "status": status, "filename": filename, "blob_url": blob_url, "error": None,
    }
    if audio_size is not None:
        main.jobs[job_id]["audio_size"] = audio_size


class TestDownloadAudio:
    def test_404_unknown_job(self, client):
        assert client.get("/download/nope").status_code == 404

    def test_400_when_job_not_done(self, client):
        _seed(status="synthesizing")
        resp = client.get("/download/j1")
        assert resp.status_code == 400
        assert "not ready" in resp.json()["detail"]

    def test_500_when_blob_url_missing(self, client):
        _seed(status="done", blob_url=None)
        resp = client.get("/download/j1")
        assert resp.status_code == 500

    def test_streams_blob_bytes(self, client):
        _seed(status="done", blob_url="https://fake.blob/j1.mp3")
        with patch("main._blob_download", return_value=_AUDIO):
            resp = client.get("/download/j1")
        assert resp.status_code == 200
        assert resp.content == _AUDIO

    def test_mp3_media_type(self, client):
        _seed(status="done", blob_url="https://fake.blob/j1.mp3")
        with patch("main._blob_download", return_value=_AUDIO):
            resp = client.get("/download/j1")
        assert "audio" in resp.headers["content-type"]

    def test_content_disposition_contains_filename(self, client):
        _seed(status="done", filename="mybook.mp3", blob_url="https://fake.blob/j1.mp3")
        with patch("main._blob_download", return_value=_AUDIO):
            resp = client.get("/download/j1")
        assert "mybook.mp3" in resp.headers["content-disposition"]
        assert resp.headers["content-disposition"].startswith("attachment")

    def test_download_preserves_filename_media_type(self, client, monkeypatch):
        _seed(status="done", filename="mybook.wav", blob_url="https://fake.blob/j1.wav")
        monkeypatch.setattr(main, "TTS_OUTPUT_FORMAT", "audio-24khz-96kbitrate-mono-mp3")
        with patch("main._blob_download", return_value=_AUDIO) as mock_download:
            resp = client.get("/download/j1")
        assert resp.headers["content-type"].startswith("audio/wav")
        assert mock_download.call_args.args[2] == "j1.wav"

    def test_blob_error_raises_500(self, client):
        _seed(status="done", blob_url="https://fake.blob/j1.mp3")
        with patch("main._blob_download", side_effect=Exception("network error")):
            resp = client.get("/download/j1")
        assert resp.status_code == 500
        assert "network error" in resp.json()["detail"]


class TestStreamAudio:
    def test_404_unknown_job(self, client):
        assert client.get("/stream/nope").status_code == 404

    def test_400_when_job_not_done(self, client):
        _seed(status="synthesizing", blob_url="https://fake.blob/j1.mp3")
        resp = client.get("/stream/j1")
        assert resp.status_code == 400
        assert "not ready" in resp.json()["detail"]

    def test_500_when_blob_url_missing(self, client):
        _seed(status="done", blob_url=None)
        resp = client.get("/stream/j1")
        assert resp.status_code == 500
        assert "no blob URL" in resp.json()["detail"]

    def test_streams_blob_bytes_inline(self, client):
        _seed(status="done", filename="book.mp3", blob_url="https://fake.blob/j1.mp3")
        with patch("main._blob_download", return_value=_AUDIO):
            resp = client.get("/stream/j1")
        assert resp.status_code == 200
        assert resp.content == _AUDIO
        assert resp.headers["content-type"].startswith("audio/mpeg")
        assert resp.headers["content-disposition"].startswith("inline")

    def test_supports_byte_ranges_for_seeking(self, client):
        _seed(status="done", blob_url="https://fake.blob/j1.mp3", audio_size=len(_AUDIO))
        with patch("main._blob_download", return_value=_AUDIO[4:8]):
            resp = client.get("/stream/j1", headers={"Range": "bytes=4-7"})
        assert resp.status_code == 206
        assert resp.content == _AUDIO[4:8]
        assert resp.headers["accept-ranges"] == "bytes"
        assert resp.headers["content-range"] == f"bytes 4-7/{len(_AUDIO)}"
        assert resp.headers["content-length"] == "4"

    def test_fetches_only_requested_range_when_size_is_persisted(self, client):
        _seed(status="done", blob_url="https://fake.blob/j1.mp3", audio_size=len(_AUDIO))
        with patch("main._blob_download", return_value=_AUDIO[4:8]) as mock_download:
            resp = client.get("/stream/j1", headers={"Range": "bytes=4-7"})
        assert resp.status_code == 206
        assert resp.content == _AUDIO[4:8]
        assert mock_download.call_args.kwargs == {"offset": 4, "length": 4}

    def test_supports_suffix_byte_ranges(self, client):
        _seed(status="done", blob_url="https://fake.blob/j1.mp3", audio_size=len(_AUDIO))
        with patch("main._blob_download", return_value=_AUDIO[-4:]):
            resp = client.get("/stream/j1", headers={"Range": "bytes=-4"})
        assert resp.status_code == 206
        assert resp.content == _AUDIO[-4:]
        assert resp.headers["content-range"] == f"bytes {len(_AUDIO) - 4}-{len(_AUDIO) - 1}/{len(_AUDIO)}"

    def test_rejects_unsatisfiable_byte_ranges(self, client):
        _seed(status="done", blob_url="https://fake.blob/j1.mp3", audio_size=len(_AUDIO))
        with patch("main._blob_download", return_value=_AUDIO):
            resp = client.get("/stream/j1", headers={"Range": f"bytes={len(_AUDIO)}-"})
        assert resp.status_code == 416
        assert resp.headers["content-range"] == f"bytes */{len(_AUDIO)}"

    def test_fetches_blob_size_for_legacy_range_requests(self, client):
        _seed(status="done", blob_url="https://fake.blob/j1.mp3")
        with patch("main._blob_size", return_value=len(_AUDIO)) as mock_size:
            with patch("main._blob_download", return_value=_AUDIO[4:8]) as mock_download:
                resp = client.get("/stream/j1", headers={"Range": "bytes=4-7"})
        assert resp.status_code == 206
        assert resp.content == _AUDIO[4:8]
        mock_size.assert_called_once()
        assert mock_download.call_args.kwargs == {"offset": 4, "length": 4}

    def test_wav_media_type(self, client, monkeypatch):
        _seed(status="done", filename="book.wav", blob_url="https://fake.blob/j1.wav")
        monkeypatch.setattr(main, "TTS_OUTPUT_FORMAT", "audio-24khz-96kbitrate-mono-mp3")
        with patch("main._blob_download", return_value=b"WAV") as mock_download:
            resp = client.get("/stream/j1")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("audio/wav")
        assert mock_download.call_args.args[2] == "j1.wav"

    def test_blob_error_raises_500(self, client):
        _seed(status="done", blob_url="https://fake.blob/j1.mp3")
        with patch("main._blob_download", side_effect=Exception("network error")):
            resp = client.get("/stream/j1")
        assert resp.status_code == 500
        assert "network error" in resp.json()["detail"]


class TestDownloadText:
    def test_404_unknown_job(self, client):
        assert client.get("/download/nope/text").status_code == 404

    def test_404_when_no_text_files(self, client, tmp_path, monkeypatch):
        _seed()
        monkeypatch.chdir(tmp_path)
        resp = client.get("/download/j1/text")
        assert resp.status_code == 404
        assert "No text file" in resp.json()["detail"]

    def test_serves_clean_over_raw(self, client, tmp_path, monkeypatch):
        _seed(filename="mybook.mp3")
        monkeypatch.chdir(tmp_path)
        (tmp_path / "j1_text.txt").write_text("raw content", encoding="utf-8")
        (tmp_path / "j1_text_clean.txt").write_text("clean content", encoding="utf-8")

        resp = client.get("/download/j1/text")
        assert resp.status_code == 200
        assert resp.text == "clean content"

    def test_falls_back_to_raw_when_no_clean_file(self, client, tmp_path, monkeypatch):
        _seed(filename="mybook.mp3")
        monkeypatch.chdir(tmp_path)
        (tmp_path / "j1_text.txt").write_text("raw only", encoding="utf-8")

        resp = client.get("/download/j1/text")
        assert resp.status_code == 200
        assert resp.text == "raw only"

    def test_content_disposition_mentions_stem(self, client, tmp_path, monkeypatch):
        _seed(filename="mybook.mp3")
        monkeypatch.chdir(tmp_path)
        (tmp_path / "j1_text_clean.txt").write_text("text", encoding="utf-8")

        resp = client.get("/download/j1/text")
        assert "mybook" in resp.headers["content-disposition"]

    def test_text_plain_content_type(self, client, tmp_path, monkeypatch):
        _seed()
        monkeypatch.chdir(tmp_path)
        (tmp_path / "j1_text.txt").write_text("hello", encoding="utf-8")

        resp = client.get("/download/j1/text")
        assert "text/plain" in resp.headers["content-type"]
