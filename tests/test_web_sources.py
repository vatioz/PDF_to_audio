from __future__ import annotations

from unittest.mock import AsyncMock, patch

import main


def _web(client, url="https://example.com/article", voice_id=None):
    data = {"url": url}
    if voice_id:
        data["voice_id"] = voice_id
    return client.post("/web-page", data=data)


class TestWebPageValidation:
    def test_rejects_non_http_addresses(self, client):
        response = _web(client, "file:///etc/passwd")
        assert response.status_code == 400

    def test_rejects_private_addresses(self, client):
        response = _web(client, "http://127.0.0.1/article")
        assert response.status_code == 400

    def test_creates_distinct_jobs_for_repeated_url(self, client):
        with patch("main._process_web_page", new=AsyncMock()):
            first = _web(client).json()["job_id"]
            second = _web(client).json()["job_id"]
        assert first != second
        assert main.jobs[first]["source_url"] == main.jobs[second]["source_url"]


def test_article_parser_ignores_navigation_and_keeps_main_content():
    parser = main._ArticleParser()
    parser.feed(
        "<title>Readable title</title><div class='header'>Ignore this</div>"
        "<nav>Ignore nav</nav><main><p>First article paragraph.</p>"
        "<p>Second article paragraph with enough readable content.</p></main>"
    )
    assert parser.article_paragraphs == [
        "First article paragraph.",
        "Second article paragraph with enough readable content.",
    ]
    assert "Ignore" not in " ".join(parser.article_paragraphs)
    assert parser.title_parts == ["Readable title"]


def test_web_page_fetch_rejects_oversized_stream():
    class Response:
        status_code = 200
        headers = {"content-type": "text/html"}
        encoding = "utf-8"

        def raise_for_status(self):
            return None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def aiter_bytes(self):
            yield b"x" * (main.WEB_MAX_BYTES + 1)

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        def stream(self, *args, **kwargs):
            return Response()

    with patch("main.httpx.AsyncClient", return_value=Client()):
        import asyncio
        import pytest

        with pytest.raises(ValueError, match="too large"):
            asyncio.run(main._fetch_web_page("https://example.com/article"))
