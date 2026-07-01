"""Tests for _di_extract_sync — Azure DI client is fully mocked."""
from __future__ import annotations

from unittest.mock import MagicMock, patch
import main


# ── Helpers ───────────────────────────────────────────────────────────────────

def _para(content: str, role: str | None = None) -> MagicMock:
    p = MagicMock()
    p.content = content
    p.role = role
    return p


def _line(content: str) -> MagicMock:
    ln = MagicMock()
    ln.content = content
    return ln


def _page(lines: list[str]) -> MagicMock:
    pg = MagicMock()
    pg.lines = [_line(l) for l in lines]
    return pg


def _run(paragraphs=None, pages=None) -> str:
    result = MagicMock()
    result.paragraphs = paragraphs
    result.pages = pages

    mock_poller = MagicMock()
    mock_poller.result.return_value = result
    mock_client = MagicMock()
    mock_client.begin_analyze_document.return_value = mock_poller

    with patch("main.DocumentIntelligenceClient", return_value=mock_client):
        return main._di_extract_sync(b"fake-pdf-bytes")


# ── Paragraph filtering ───────────────────────────────────────────────────────

class TestDIParagraphFiltering:
    def test_body_paragraph_included(self):
        assert "Hello" in _run(paragraphs=[_para("Hello world", role=None)])

    def test_header_role_skipped(self):
        text = _run(paragraphs=[
            _para("CHAPTER HEADER", role="pageHeader"),
            _para("Real body text", role=None),
        ])
        assert "CHAPTER HEADER" not in text
        assert "Real body text" in text

    def test_footer_role_skipped(self):
        text = _run(paragraphs=[
            _para("Page 12", role="pageFooter"),
            _para("Content", role=None),
        ])
        assert "Page 12" not in text
        assert "Content" in text

    def test_page_number_role_skipped(self):
        text = _run(paragraphs=[
            _para("42", role="pageNumber"),
            _para("Meaningful text", role=None),
        ])
        assert "Meaningful text" in text

    def test_short_content_skipped(self):
        # ≤ 3 characters
        text = _run(paragraphs=[
            _para("Hi", role=None),
            _para("Long enough paragraph here", role=None),
        ])
        assert "Hi" not in text
        assert "Long enough" in text

    def test_exact_3_chars_skipped(self):
        text = _run(paragraphs=[
            _para("Yes", role=None),
            _para("Longer text present", role=None),
        ])
        assert "Longer text present" in text

    def test_none_content_does_not_crash(self):
        text = _run(paragraphs=[
            _para(None, role=None),
            _para("Good paragraph", role=None),
        ])
        assert "Good paragraph" in text

    def test_paragraphs_joined_with_double_newline(self):
        text = _run(paragraphs=[
            _para("First paragraph", role=None),
            _para("Second paragraph", role=None),
        ])
        assert text == "First paragraph\n\nSecond paragraph"


# ── Line fallback ─────────────────────────────────────────────────────────────

class TestDILineFallback:
    def test_falls_back_to_lines_when_no_paragraphs(self):
        text = _run(paragraphs=None, pages=[_page(["Line A", "Line B"])])
        assert "Line A" in text
        assert "Line B" in text

    def test_empty_result_when_no_paragraphs_and_no_pages(self):
        assert _run(paragraphs=None, pages=None) == ""

    def test_empty_result_when_paragraphs_all_filtered(self):
        text = _run(paragraphs=[
            _para("Hi", role=None),  # too short
            _para("HH", role=None),  # too short
        ])
        assert text.strip() == ""
