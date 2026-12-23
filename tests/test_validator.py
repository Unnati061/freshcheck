import asyncio
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import Validator, app
from backend.network import Retriever, public

URL = "https://jobs.lever.co/sample/123"
OPEN = '<h1>Engineer</h1><a href="/apply">Apply for this job</a>'
PAST = '''<script type="application/ld+json">
{"@graph":[{"@type":"JobPosting","title":"Engineer","validThrough":"2001-01-01"}]}
</script>'''


def run(handler, url=URL):
    resolver = AsyncMock(return_value="192.0.2.3")
    validator = Validator(Retriever(httpx.MockTransport(handler), resolver))
    return asyncio.run(validator.check(url))


@pytest.mark.parametrize("code,body,status", [
    (200, OPEN, "Active"),
    (200, "<h1>Job</h1><form id='application_form'><input></form>", "Active"),
    (200, "Applications closed", "Expired"),
    (200, "This position has been filled.", "Expired"),
    (200, "This job is no longer available.", "Expired"),
    (200, "Application deadline: 2000-02-01", "Expired"),
    (200, PAST, "Expired"),
    (404, "", "Expired"), (410, "", "Expired"),
    (404, "Access denied", "Unverified"),
    (429, "", "Unverified"), (403, "Applications closed", "Unverified"),
    (200, "Verify you are human", "Unverified"),
    (200, "<h1>CAPTCHA required</h1><p>Applications closed</p>", "Unverified"),
    (200, "Last year's application deadline: 2001-01-01", "Unverified"),
    (404, "Request blocked", "Unverified"),
    (200, '<input type=password>Applications closed', "Unverified"),
    (200, OPEN + PAST, "Unverified"),
    (200, OPEN + "<p>Applications closed</p>", "Unverified"),
    (200, "<h1>Engineer</h1>", "Unverified"),
    (200, "We review applications until the position is filled.", "Unverified"),
    (200, "Applications closed last year for other jobs", "Unverified"),
    (200, "<aside>Applications closed</aside>" + OPEN, "Active"),
    (200, '<h1>Role</h1><button disabled>Apply</button>', "Unverified"),
    (200, PAST.replace("2001", "2099"), "Unverified"),
    (200, "Temporarily unavailable", "Unverified"),
])
def test_signals(code, body, status):
    result = run(lambda req: httpx.Response(code, text=body))
    assert result["status"] == status, result
    assert (result["decision"] == "Remove") == (status == "Expired")


def test_redirect():
    def handler(request):
        assert request.url.host == "192.0.2.3"
        assert request.headers["host"] == request.extensions["sni_hostname"] == "jobs.lever.co"
        if request.url.path == "/sample":
            return httpx.Response(200, text=OPEN)
        return httpx.Response(302, headers={"Location": "/sample"})
    item = run(handler)
    assert item["final_url"].endswith("/sample")
    assert item["status"] == "Unverified"


def test_retry_timeout():
    handler = AsyncMock(side_effect=httpx.ReadTimeout("timeout"))
    assert "timed out" in run(handler)["reason"]
    assert handler.await_count == 2


@pytest.mark.parametrize("url", ["file:///secret", "http://localhost/", "http://a@b/",
                                 "https://example.org:8080/", "bad url"])
def test_bad_urls(url):
    assert "Expected" in run(lambda r: pytest.fail(), url)["reason"]


@pytest.mark.parametrize("ip", ["::1", "10.0.0.1", "127.0.0.1", "169.254.169.254",
                                "::ffff:127.0.0.1", "224.0.0.1", "192.168.1.1"])
def test_private(ip):
    assert not public(ip)


def test_redirect_dns():
    handler = AsyncMock(return_value=httpx.Response(302, headers={"location": "https://evil.example"}))
    resolver = AsyncMock(side_effect=[[(0,0,0,"",("8.8.8.8",443))],
                                      [(0,0,0,"",("127.0.0.1",443))]])
    async def check():
        with patch.object(asyncio.get_running_loop(), "getaddrinfo", resolver):
            return await Validator(Retriever(httpx.MockTransport(handler))).check(URL)
    assert "Unsafe" in asyncio.run(check())["reason"]
    assert handler.await_count == 1


def test_cache():
    async def check():
        engine = Validator(Retriever(httpx.MockTransport(lambda r: httpx.Response(200, text=OPEN)),
                                     AsyncMock(return_value="192.0.2.1")))
        first, = await engine.batch([URL, URL])
        second = await engine.check(URL)
        assert second == dict(first, cached=True)
    asyncio.run(check())


def test_cooldown():
    async def check():
        handler = AsyncMock(return_value=httpx.Response(429, headers={"Retry-After": "120"}))
        engine = Validator(Retriever(httpx.MockTransport(handler),
                                     AsyncMock(return_value="192.0.2.1")))
        first, second = await engine.batch([URL, URL + "4"])
        assert first["status"] == second["status"] == "Unverified"
        assert handler.await_count == 1
    asyncio.run(check())


def test_api():
    with TestClient(app) as client:
        assert client.post("/api/validate", json={"urls":[]}).status_code == 422
        assert all(row["simulated"] for row in client.get("/api/demo").json())
