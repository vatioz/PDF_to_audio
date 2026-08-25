"""Tests for GET /jobs."""
from __future__ import annotations

import main


def _seed(**jobs):
    for jid, data in jobs.items():
        main.jobs[jid] = data


class TestListJobs:
    def test_empty_returns_empty_list(self, client):
        assert client.get("/jobs").json() == []

    def test_includes_all_jobs(self, client):
        _seed(
            a={"status": "done",   "created_at": "2026-01-02T10:00:00"},
            b={"status": "failed", "created_at": "2026-01-01T10:00:00"},
        )
        assert len(client.get("/jobs").json()) == 2

    def test_sorted_newest_first(self, client):
        _seed(
            older={"status": "done", "created_at": "2026-01-01T08:00:00"},
            newer={"status": "done", "created_at": "2026-01-02T08:00:00"},
        )
        items = client.get("/jobs").json()
        assert items[0]["job_id"] == "newer"
        assert items[1]["job_id"] == "older"

    def test_job_id_present_in_each_item(self, client):
        _seed(myjob={"status": "done", "created_at": "2026-01-01T00:00:00"})
        items = client.get("/jobs").json()
        assert items[0]["job_id"] == "myjob"

    def test_all_stored_fields_returned(self, client):
        _seed(j1={
            "status": "done",
            "filename": "book.mp3",
            "voice_id": "en-US-Ava:DragonHDLatestNeural",
            "skip_llm_cleaning": False,
            "created_at": "2026-01-01T00:00:00",
            "blob_url": "https://blob/j1.mp3",
            "error": None,
        })
        item = client.get("/jobs").json()[0]
        for field in ("status", "filename", "voice_id", "skip_llm_cleaning",
                      "created_at", "error", "job_id"):
            assert field in item, f"Missing field: {field}"
        assert "blob_url" not in item

    def test_missing_created_at_sorts_to_end(self, client):
        _seed(
            with_date={"status": "done", "created_at": "2026-01-01T00:00:00"},
            no_date={"status": "done"},  # no created_at
        )
        items = client.get("/jobs").json()
        job_ids = [i["job_id"] for i in items]
        # "with_date" has a non-empty created_at, sorts after "" → appears first
        assert job_ids[0] == "with_date"
