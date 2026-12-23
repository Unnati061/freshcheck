import asyncio
import os
from unittest.mock import AsyncMock

import httpx
import pytest

from backend.main import Validator
from backend.network import Retriever
from backend.browser import render

URL = "https://jobs.example.org/jobs/42"


def engine(handler, page="<h1>Page not found</h1>", real=False):
    network = Retriever(httpx.MockTransport(handler), AsyncMock(return_value="192.0.2.1"))
    network.browser_hosts = {"jobs.example.org"}
    return Validator(network, render if real else AsyncMock(return_value=page))


def site(code, html):
    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(code, text=html)
    return handler


@pytest.mark.parametrize("code,html,expected", [
    (406, "", "Expired"), (200, "<div id='app'></div>", "Expired"),
    (200, "<h1>Page not found</h1>", "Expired"),
    (200, "<h1>404 - Page not found</h1><button>Apply</button>", "Unverified"),
    (200, "<h1>Engineer</h1><button>Apply</button>", "Active"),
    (403, "", "Unverified"), (429, "", "Unverified"),
    (406, "Access denied", "Unverified"), (200, "CAPTCHA", "Unverified"),
])
def test_browser_gate(code, html, expected):
    v = engine(site(code, html))
    r = asyncio.run(v.check(URL))
    assert r["status"] == expected, r
    assert v.renderer.await_count == int(html in ("", "<div id='app'></div>") and code in (406, 200))


@pytest.mark.parametrize("url,text,state", [
    ("https://www.workatastartup.com/jobs/42", "This job is no longer active", "Expired"),
    ("https://in.indeed.com/viewjob?jk=abcd", "This job has expired on Indeed", "Expired"),
    ("https://unstop.com/jobs/sample-42", "Registration Closed", "Expired"),
    ("https://unstop.com/jobs/sample-42", "Registration Deadline: 12 Jan 2020", "Expired"),
    ("https://unstop.com/jobs/sample-42", "<h1>Engineer</h1><button>Register Now</button>", "Active"),
    ("https://unstop.com/jobs", "Registration Closed", "Unverified"),
    ("https://unstop.com/jobs/designer-432/amp", "<span>Registration Closed</span>", "Expired"),
    ("https://unstop.com/internships/research-321/amp", "<h1>Research</h1><a href='/competitions/321/register'>Apply</a>", "Active"),
    ("https://unstop.com/internships/research-321/amp", "404 NOT FOUND", "Expired"),
    ("https://unstop.com/jobs/amp", "Registration Closed", "Unverified"),
    ("https://unstop.com/jobs/jobs-in-delhi", "Registration Closed", "Unverified"),
    ("https://unstop.com/jobs/research-123/amp", "<h1>Research</h1><button>Apply</button><span>Registration Closed</span>", "Unverified"),
])
def test_sources(url, text, state):
    v = engine(site(200, text))
    v.network.source_hosts.add(httpx.URL(url).host)
    result = asyncio.run(v.check(url))
    assert result["status"] == state, result


@pytest.mark.parametrize("board,identifier,title,expected", [
    ("sample", 42, "Designer", "Active"), ("other", 42, "Designer", "Unverified"),
    ("sample", 43, "Designer", "Unverified"), ("sample", 42, "Writer", "Unverified")])
def test_official(board, identifier, title, expected):
    def handler(req):
        if req.headers["host"] == "boards-api.greenhouse.io":
            return httpx.Response(200, json=dict(id=identifier, title=title, questions=[{}],
                absolute_url=f"https://boards.greenhouse.io/{board}/jobs/42"))
        return httpx.Response(200, text="<h1>Designer</h1>")
    v = engine(handler)
    result = asyncio.run(v.check("https://boards.greenhouse.io/sample/jobs/42"))
    assert result["method"] == "Public ATS"
    assert result["status"] == expected, result


@pytest.mark.parametrize("code,body,status", [
    (200, "<h1>Engineer</h1><span>Registration Closed</span>", "Expired"),
    (200, "<h1>Engineer</h1><a href='/apply'>Apply</a>", "Active"),
    (403, "Registration Closed", "Unverified"),
    (404, "", "Unverified"),
])
def test_unstop_public_representation(monkeypatch, code, body, status):
    monkeypatch.delenv("FRESHCHECK_SOURCE_HOSTS", raising=False)
    paths = []
    def handler(req):
        paths.append(req.url.raw_path)
        return site(code, body)(req)
    url = "https://unstop.com/internships/engineer-456/?utm_source=test"
    row = asyncio.run(engine(handler).check(url))
    assert paths == [b"/robots.txt", b"/internships/engineer-456/amp"]
    assert row["url"] == url and row["status"] == status


@pytest.mark.parametrize("blocked", ["/jobs/test-123$", "/jobs/test-123/amp"])
def test_unstop_checks_both_paths(monkeypatch, blocked):
    monkeypatch.delenv("FRESHCHECK_SOURCE_HOSTS", raising=False)
    def handler(req):
        assert req.url.path == "/robots.txt"
        return httpx.Response(200, text=f"User-agent: *\nDisallow: {blocked}")
    r = asyncio.run(engine(handler).check("https://unstop.com/jobs/test-123"))
    assert "robots" in r["reason"]


def test_policy_and_history():
    async def check():
        v = engine(site(406, ""), page="<p>Pending</p>")
        r = await v.check(URL, schedule=True)
        assert r["decision"] == "Deprioritize" and r["next_check"]
        assert (await v.check(URL))["cached"]
        v.renderer.return_value = "<p>Applications closed</p>"
        updated = await v.check(URL, refresh=True, schedule=True)
        assert updated["status"] == "Expired" and not v.pending
        assert len(updated["attempts"]) == 4
    asyncio.run(check())


def test_application_action_never_fetched():
    url = r"https\://www\.naukri.com/cloudgateway-apply/apply-services/v0/apply/saveCompanyApply?file=123456789012" + "\\"
    v = engine(lambda req: pytest.fail("Unexpected request"))
    v.network.source_hosts.add("www.naukri.com")
    result = asyncio.run(v.check(url, schedule=True))
    v.network.resolve.assert_not_awaited()
    assert result["source"] == "Naukri" and result["next_check"] is None
    assert "123456789012" in result["evidence"][0]


def test_application_redirect_stopped():
    handler = AsyncMock(return_value=httpx.Response(302, headers={
        "Location": "https://www.naukri.com/cloudgateway-apply/apply-services/v0/apply/saveCompanyApply"}))
    v = engine(handler)
    result = asyncio.run(v.check("https://example.org/jobs/123"))
    assert handler.await_count == 1 and "Application actions" in result["reason"]


def test_instahyre_single_slug_and_denial():
    url = "https://www.instahyre.com/job-123-developer-at-company/"
    assert asyncio.run(engine(site(200, "<h1>Developer</h1><button>Apply</button>")).check(url))["status"] == "Active"
    result = asyncio.run(engine(site(403, "Position closed")).check(url, schedule=True))
    assert result["status"] == "Unverified" and result["next_check"] is None
    assert "Instahyre" in result["reason"]


def test_indeed_india_policy(monkeypatch):
    monkeypatch.delenv("FRESHCHECK_SOURCE_HOSTS", raising=False)
    monkeypatch.delenv("FRESHCHECK_BROWSER_HOSTS", raising=False)
    v = engine(lambda req: pytest.fail("Unexpected request"))
    result = asyncio.run(v.check("https://in.indeed.com/job/software-developer-0123456789abcdef", schedule=True))
    assert result["next_check"] is None and "Indeed India" in result["reason"]
    v.network.resolve.assert_not_awaited()


def test_denied():
    v = engine(site(200, ""))
    assert "permission" in asyncio.run(v.check("https://indeed.com/viewjob?jk=1"))["reason"]
    v = engine(lambda req: httpx.Response(200, text="User-agent: *\nDisallow: /jobs"))
    assert "robots" in asyncio.run(v.check(URL))["reason"]
    v.renderer.assert_not_awaited()


def test_scheduled_followup():
    async def check():
        v = engine(site(406, ""), page="Loading")
        r = await v.check(URL)
        assert r["status"] == "Unverified"
        v.renderer.return_value = "<h1>Engineer</h1><button>Apply</button>"
        await v.follow_up(URL, 0)
        assert (await v.check(URL))["status"] == "Active"
    asyncio.run(check())


def test_no_permission_no_browser():
    v = engine(site(406, ""))
    v.network.browser_hosts.clear()
    result = asyncio.run(v.check(URL))
    assert result["status"] == "Unverified"
    v.renderer.assert_not_awaited()


def test_browser_timeout():
    v = engine(site(406, ""))
    v.renderer.side_effect = TimeoutError()
    result = asyncio.run(v.check(URL))
    assert result["status"] == "Unverified" and "timed out" in result["reason"]


def test_rendered_ats_link():
    def handler(req):
        if req.headers["host"] == "boards-api.greenhouse.io":
            return httpx.Response(200, json=dict(id=42, title="Designer", questions=[{}],
                absolute_url="https://boards.greenhouse.io/sample/jobs/42"))
        return site(406, "")(req)
    v = engine(handler, page='<h1>Designer</h1><a href="https://boards.greenhouse.io/sample/jobs/42">View on Greenhouse</a>')
    result = asyncio.run(v.check(URL))
    assert result["status"] == "Active"
    assert [a["method"] for a in result["attempts"]] == ["HTTP", "Playwright", "Public ATS"]


@pytest.mark.skipif(not os.getenv("RUN_BROWSER_TESTS"), reason="Requires installed Chromium")
@pytest.mark.parametrize("code,body,state", [
    (406, "<h1>Page not found</h1>", "Expired"),
    (200, "<h1>Engineer</h1><form action=/apply><input></form>", "Active"),
    (200, "<p>Apply by 2020-01-01</p>", "Expired"),
    (200, "<h1>Engineer</h1><p>Applications closed</p><button>Apply</button>", "Unverified"),
])
def test_chromium(code, body, state):
    calls = []
    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        calls.append(req.url.path)
        assert req.headers["host"] == "jobs.example.org"
        if len(calls) == 1 and code == 406:
            return httpx.Response(406)
        return httpx.Response(200, headers={"Content-Type":"text/html"}, text=f"""
        <body><script>
        setTimeout(()=>{{document.body.innerHTML='{body}';}},100);
        </script></body>""")
    r = asyncio.run(engine(handler, real=True).check(URL))
    assert r["method"] == "Playwright" and r["status"] == state, r
    assert len(calls) == (2 if code == 406 else 1)
