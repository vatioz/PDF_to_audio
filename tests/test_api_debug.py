"""Tests for GET /debug/{job_id}."""
from __future__ import annotations

import pytest
import main

_BASE_JOB = {
    "status": "done",
    "voice_id": "en-US-Ava:DragonHDLatestNeural",
    "skip_llm_cleaning": False,
    "blob_url": None,
    "error": None,
}


class TestDebugEndpoint:
    def test_404_for_unknown_job(self, client):
        assert client.get("/debug/no-such-id").status_code == 404

    def test_no_text_files_returns_false_exists(self, client, tmp_path, monkeypatch):
        main.jobs["j1"] = dict(_BASE_JOB)
        monkeypatch.chdir(tmp_path)
        data = client.get("/debug/j1").json()
        assert data["raw_text"]["file_exists"] is False
        assert data["clean_text"]["file_exists"] is False

    def test_raw_file_stats(self, client, tmp_path, monkeypatch):
        job_id = "j1"
        main.jobs[job_id] = dict(_BASE_JOB)
        raw_text = "Hello world\n\nSecond paragraph\n\nThird"
        (tmp_path / f"{job_id}_text.txt").write_text(raw_text, encoding="utf-8")
        monkeypatch.chdir(tmp_path)

        data = client.get(f"/debug/{job_id}").json()
        raw = data["raw_text"]
        assert raw["file_exists"] is True
        assert raw["char_count"] == len(raw_text)
        assert raw["paragraph_count"] == 3
        assert raw["preview"].startswith("Hello world")

    def test_clean_file_stats(self, client, tmp_path, monkeypatch):
        job_id = "j1"
        main.jobs[job_id] = dict(_BASE_JOB)
        (tmp_path / f"{job_id}_text.txt").write_text("raw", encoding="utf-8")
        (tmp_path / f"{job_id}_text_clean.txt").write_text("clean text", encoding="utf-8")
        monkeypatch.chdir(tmp_path)

        data = client.get(f"/debug/{job_id}").json()
        assert data["clean_text"]["file_exists"] is True
        assert data["clean_text"]["char_count"] == len("clean text")

    def test_preview_truncated_at_200_chars(self, client, tmp_path, monkeypatch):
        job_id = "j1"
        main.jobs[job_id] = dict(_BASE_JOB)
        long_text = "A" * 500
        (tmp_path / f"{job_id}_text.txt").write_text(long_text, encoding="utf-8")
        monkeypatch.chdir(tmp_path)

        data = client.get(f"/debug/{job_id}").json()
        assert len(data["raw_text"]["preview"]) <= 200

    def test_voice_and_skip_llm_reflected(self, client):
        main.jobs["j1"] = {
            **_BASE_JOB,
            "voice_id": "en-US-Nova:DragonHDLatestNeural",
            "skip_llm_cleaning": True,
        }
        data = client.get("/debug/j1").json()
        assert data["voice_id"] == "en-US-Nova:DragonHDLatestNeural"
        assert data["skip_llm_cleaning"] is True

    def test_blob_url_is_not_exposed(self, client):
        main.jobs["j1"] = {**_BASE_JOB, "blob_url": "https://private.blob/j1.mp3"}
        data = client.get("/debug/j1").json()
        assert "blob_url" not in data

    def test_paragraph_count_zero_for_empty_file(self, client, tmp_path, monkeypatch):
        job_id = "j1"
        main.jobs[job_id] = dict(_BASE_JOB)
        (tmp_path / f"{job_id}_text.txt").write_text("", encoding="utf-8")
        monkeypatch.chdir(tmp_path)

        data = client.get(f"/debug/{job_id}").json()
        assert data["raw_text"]["paragraph_count"] == 0
