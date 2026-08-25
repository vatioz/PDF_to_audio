"""Tests for _load_jobs() migration logic — pure Python, no HTTP."""
from __future__ import annotations

import json
import pytest
import main


def _write(path, data: dict) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


class TestLoadJobsEmpty:
    def test_empty_when_no_file(self, tmp_jobs_file):
        assert not tmp_jobs_file.exists()
        main._load_jobs()
        assert main.jobs == {}


class TestStatusMigration:
    def test_extracting_marked_failed(self, tmp_jobs_file):
        _write(tmp_jobs_file, {"a": {"status": "extracting", "created_at": "2026-01-01T00:00:00"}})
        main._load_jobs()
        assert main.jobs["a"]["status"] == "failed"
        assert "submit the PDF source" in main.jobs["a"]["error"]

    def test_cleaning_marked_failed(self, tmp_jobs_file):
        _write(tmp_jobs_file, {"a": {"status": "cleaning", "created_at": "2026-01-01T00:00:00"}})
        main._load_jobs()
        assert main.jobs["a"]["status"] == "failed"

    def test_synthesizing_marked_failed(self, tmp_jobs_file):
        _write(tmp_jobs_file, {"a": {"status": "synthesizing", "created_at": "2026-01-01T00:00:00"}})
        main._load_jobs()
        assert main.jobs["a"]["status"] == "failed"

    def test_done_left_intact(self, tmp_jobs_file):
        _write(tmp_jobs_file, {"a": {"status": "done", "created_at": "2026-01-01T00:00:00"}})
        main._load_jobs()
        assert main.jobs["a"]["status"] == "done"

    def test_failed_error_preserved(self, tmp_jobs_file):
        _write(tmp_jobs_file, {"a": {"status": "failed", "error": "boom", "created_at": "2026-01-01T00:00:00"}})
        main._load_jobs()
        assert main.jobs["a"]["error"] == "boom"

    def test_multiple_jobs_migrated_independently(self, tmp_jobs_file):
        _write(tmp_jobs_file, {
            "a": {"status": "extracting", "created_at": "2026-01-01T00:00:00"},
            "b": {"status": "done",       "created_at": "2026-01-01T00:00:00"},
            "c": {"status": "cleaning",   "created_at": "2026-01-01T00:00:00"},
        })
        main._load_jobs()
        assert main.jobs["a"]["status"] == "failed"
        assert main.jobs["b"]["status"] == "done"
        assert main.jobs["c"]["status"] == "failed"


class TestCreatedAtMigration:
    def test_backfilled_when_missing(self, tmp_jobs_file):
        _write(tmp_jobs_file, {"a": {"status": "done"}})
        main._load_jobs()
        assert main.jobs["a"].get("created_at") == "2026-06-30T09:00:00"

    def test_existing_value_preserved(self, tmp_jobs_file):
        _write(tmp_jobs_file, {"a": {"status": "done", "created_at": "2025-03-15T08:00:00"}})
        main._load_jobs()
        assert main.jobs["a"]["created_at"] == "2025-03-15T08:00:00"


class TestPersistence:
    def test_saves_file_after_migration(self, tmp_jobs_file):
        _write(tmp_jobs_file, {"a": {"status": "extracting"}})
        main._load_jobs()
        saved = json.loads(tmp_jobs_file.read_text())
        assert saved["a"]["status"] == "failed"
        assert saved["a"]["error"] == (
            "Server restarted during processing. Please submit the PDF source again."
        )

    def test_no_save_when_nothing_changed(self, tmp_jobs_file, monkeypatch):
        _write(tmp_jobs_file, {"a": {"status": "done", "created_at": "2026-01-01T00:00:00"}})
        calls = []
        monkeypatch.setattr(main, "_save_jobs", lambda: calls.append(1))
        main._load_jobs()
        assert calls == []
