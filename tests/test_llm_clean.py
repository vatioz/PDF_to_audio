"""Tests for _llm_clean_sync — Azure OpenAI client is fully mocked."""
from __future__ import annotations

from unittest.mock import MagicMock, patch
import pytest
import main


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_response(content: str | None) -> MagicMock:
    resp = MagicMock()
    resp.output_text = content
    resp.usage = MagicMock()
    return resp


def _run(response: MagicMock) -> str:
    mock_client = MagicMock()
    mock_client.responses.create.return_value = response
    with patch("main.AzureOpenAI", return_value=mock_client):
        return main._llm_clean_sync("some input text for cleaning")


# ── Return-value behaviour ────────────────────────────────────────────────────

class TestLLMCleanOutput:
    def test_returns_cleaned_text(self):
        assert _run(_make_response("Cleaned result.")) == "Cleaned result."

    def test_strips_leading_trailing_whitespace(self):
        result = _run(_make_response("  cleaned  "))
        assert result == "cleaned"

    def test_raises_on_empty_string(self):
        with pytest.raises(ValueError, match="empty"):
            _run(_make_response(""))

    def test_raises_on_none_content(self):
        with pytest.raises(ValueError, match="empty"):
            _run(_make_response(None))

    def test_raises_on_whitespace_only(self):
        with pytest.raises(ValueError, match="empty"):
            _run(_make_response("   \n\t  "))


# ── Call parameters ───────────────────────────────────────────────────────────

class TestLLMCleanCallArgs:
    def _capture_call(self):
        mock_client = MagicMock()
        mock_client.responses.create.return_value = _make_response("ok output")
        with patch("main.AzureOpenAI", return_value=mock_client):
            main._llm_clean_sync("input text")
        return mock_client.responses.create.call_args

    def test_system_prompt_mentions_tts(self):
        call = self._capture_call()
        assert "TTS" in call.kwargs["instructions"]

    def test_input_contains_source_text(self):
        call = self._capture_call()
        assert call.kwargs["input"] == "input text"

    def test_user_message_contains_input_text(self):
        mock_client = MagicMock()
        mock_client.responses.create.return_value = _make_response("ok")
        with patch("main.AzureOpenAI", return_value=mock_client):
            main._llm_clean_sync("my special input")
        call = mock_client.responses.create.call_args
        assert call.kwargs["input"] == "my special input"
