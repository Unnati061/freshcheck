import asyncio
import json
from unittest.mock import AsyncMock

import httpx

from backend.main import Validator
from backend.network import Retriever
from backend.public_search import PublicSearch

ACTION = "https://www.naukri.com/cloudgateway-apply/apply-services/v0/apply/saveCompanyApply?file=123456789012&private=example"
LISTING = "https://www.naukri.com/job-listings-engineer-example-123456789012"


def message(text):
    data = {"result": {"content": [{"type": "text", "text": text}]}}
    return httpx.Response(200, text="event: message\ndata: " + json.dumps(data) + "\n\n")


def test_limit_fallback_and_private_parameters(monkeypatch):
    monkeypatch.setenv("FRESHCHECK_PUBLIC_SEARCH", "1")
    hosts = []
    def handler(request):
        hosts.append(request.url.host)
        assert b"private" not in request.content and b"saveCompanyApply" not in request.content
        assert b"123456789012" in request.content
        if request.url.host == "mcp.exa.ai":
            return message("You've hit Exa's free MCP rate limit.")
        return message(json.dumps({"results": [{"title": "Apply now", "url": LISTING}]}))

    async def check():
        v = Validator(Retriever(httpx.MockTransport(lambda r: None), AsyncMock()))
        v.discovery.public = PublicSearch(httpx.MockTransport(handler))
        for _ in range(2):
            result = await v.check(ACTION, refresh=True)
            assert result["status"] == "Unverified"
            assert LISTING in result["evidence"]
            assert "Exa · rate limited" in result["evidence"]
        assert hosts == ["mcp.exa.ai", "puri.li", "puri.li"]
    asyncio.run(check())


def test_exa_search_cache():
    async def check():
        mock = AsyncMock(return_value=message("Title: Engineer\nURL: " + LISTING + "\nHighlights:\nApply"))
        search = PublicSearch(httpx.MockTransport(mock))
        key = ("Naukri", "123456789012")
        assert await search.query("Exa", key) == ([(LISTING, "Engineer")], "searched")
        assert (await search.query("Exa", key))[1] == "cached"
        assert mock.await_count == 1
    asyncio.run(check())
