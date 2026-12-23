import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from backend.main import Validator
from backend.network import Retriever

EMPLOYER = "https://job-boards.greenhouse.io/example/jobs/998"
INDEED = "https://in.indeed.com/job/developer-abcd1234abcd1234"
NAUKRI = "https://www.naukri.com/cloudgateway-apply/apply-services/v0/apply/saveCompanyApply?file=123456789012"
INSTA = "https://www.instahyre.com/job-123-engineer-at-bank-of-america-mumbai/"


def make_engine(link, body, missing=False):
    def serve(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if req.headers["host"] == "www.instahyre.com":
            return httpx.Response(403)
        if req.url.path == "/sitemap_main.xml":
            return httpx.Response(200, text="<urlset><loc>https://careers.bankofamerica.com/en-us/job-detail/123/engineer-mumbai</loc></urlset>")
        assert req.headers["host"] in ("job-boards.greenhouse.io", "careers.bankofamerica.com")
        if missing:
            return httpx.Response(404)
        data = json.dumps({"@type":"JobPosting","title":"Engineer","sameAs":link})
        return httpx.Response(200, text=f'<script type="application/ld+json">{data}</script><h1>Engineer</h1>{body}')
    return Validator(Retriever(httpx.MockTransport(serve), AsyncMock(return_value="192.0.2.1")))


@pytest.mark.parametrize("url", [NAUKRI, INDEED, INSTA])
def test_search_requires_link(url):
    engine = make_engine(url, "<p>Applications closed</p>")
    engine.discovery.key = "mock"
    engine.discovery.search = AsyncMock(return_value=[EMPLOYER] if url != INSTA else [])
    result = asyncio.run(engine.check(url))
    assert result["status"] == "Expired" and result["method"] == "Cross-check"


def test_batch_preserves_order():
    engine = make_engine(INDEED, "<button>Apply</button>")
    first, second = asyncio.run(engine.batch([INDEED, EMPLOYER]))
    assert first["url"] == INDEED and first["status"] == "Active"
    assert second["url"] == EMPLOYER


@pytest.mark.parametrize("missing", [True, False])
def test_similar_role_or_404_never_closes_original(missing):
    engine = make_engine(INSTA.replace("123-", "987-"), "Applications closed", missing)
    result = asyncio.run(engine.check(INSTA))
    assert result["status"] == "Unverified"
    assert any("1 possible" in e for e in result["evidence"])
