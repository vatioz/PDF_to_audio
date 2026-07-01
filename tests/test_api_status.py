"""Tests for GET /status/{job_id}."""
from __future__ import annotations

from unittest.mock import patch
import main


def _seed(job_id="j1", status="done", filename="x.mp3", error=None, blob_url=None):
    main.jobs[job_id] = {
        "status": status, "filename": filename, "error": error, "blob_url": blob_url,
    }


class TestStatusEndpoint:
    def test_404_for_unknown_job(self, client):
        assert client.get("/status/no-such-id").status_code == 404

    def test_returns_extracting(self, client):
        _seed(status="extracting")
        data = client.get("/status/j1").json()
        assert data["status"] == "extracting"

    def test_returns_cleaning(self, client):
        _seed(status="cleaning")
        data = client.get("/status/j1").json()
        assert data["status"] == "cleaning"

    def test_returns_done_with_filename(self, client):
        _seed(status="done", filename="book.mp3", blob_url="https://blob/x")
        data = client.get("/status/j1").json()
        assert data["status"] == "done"
        assert data["filename"] == "book.mp3"

    def test_returns_failed_with_error(self, client):
        _seed(status="failed", error="Something broke")
        data = client.get("/status/j1").json()
        assert data["status"] == "failed"
        assert data["error"] == "Something broke"

    def test_synthesizing_triggers_poll(self, client):
        _seed(status="synthesizing")

        async def fake_poll(job_id):
            main.jobs[job_id]["status"] = "done"
            main.jobs[job_id]["blob_url"] = "https://blob/result"
            return main.jobs[job_id]

        with patch("main._poll_tts_job", side_effect=fake_poll):
            data = client.get("/status/j1").json()
        assert data["status"] == "done"

    def test_non_synthesizing_does_not_call_poll(self, client):
        _seed(status="cleaning")
        with patch("main._poll_tts_job") as mock_poll:
            client.get("/status/j1")
        mock_poll.assert_not_called()

    def test_poll_error_returns_current_state_not_500(self, client):
        _seed(status="synthesizing")

        async def bad_poll(job_id):
            raise RuntimeError("Azure unreachable")

        with patch("main._poll_tts_job", side_effect=bad_poll):
            resp = client.get("/status/j1")
        # Must return 200 with last known state, not 500
        assert resp.status_code == 200
        assert resp.json()["status"] == "synthesizing"
