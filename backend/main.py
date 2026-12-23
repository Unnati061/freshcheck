import asyncio
from datetime import datetime, timezone, timedelta
import logging
import re
from urllib.parse import parse_qs
from pathlib import Path
from time import monotonic

import httpx
from fastapi import FastAPI, HTTPException
from bs4 import BeautifulSoup
from .adapters import listing
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .network import Retriever, Unavailable, SkipCheck, parse
from .signals import classify, source
from .adapters import ats_key, verify_ats, greenhouse_removed
from .browser import render
from .discovery import Discovery, reference


class Batch(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=25)
    refresh: bool = False


class Validator:
    def __init__(self, retriever=None, renderer=render):
        self.network = retriever or Retriever()
        self.limit = asyncio.Semaphore(5)
        self.cache = {}
        self.renderer = renderer
        self.browser_limit = asyncio.Semaphore(1)
        self.pending = {}
        self.discovery = Discovery(self.network)

    async def follow_up(self, raw, delay):
        try:
            await asyncio.sleep(delay)
            await self.check(raw, refresh=True)
        finally:
            if self.pending.get(raw) is asyncio.current_task():
                self.pending.pop(raw)

    async def fallback(self, trace, html, code, attempts):
        target = trace["final_url"]
        key = trace.get("ats") or ats_key(trace["url"])
        status, reason = "Unverified", attempts[-1]["reason"]

        async def confirm(identity):
            detail = {"method": "Public ATS", "evidence": []}
            attempts.append(detail)
            try:
                async with asyncio.timeout(8):
                    name = await verify_ats(self.network, identity, trace["title"], detail)
                if name:
                    trace["title"] = name
                    detail["reason"] = "Matched public ATS posting with application path."
                    return "Active", detail["reason"]
                detail["reason"] = "No confirmed matching application on the ATS."
            except (Unavailable, OSError, ValueError, httpx.HTTPError) as exc:
                detail["reason"] = str(exc) if isinstance(exc, Unavailable) else "ATS lookup inconclusive."
            return "Unverified", detail["reason"]

        if key:
            status, reason = await confirm(key)
            if status == "Active":
                return status, reason
        if parse(target).host not in self.network.browser_hosts or parse(target).scheme != "https":
            trace["evidence"].append("Browser skipped · host not enabled for rendering")
            return status, reason
        detail = dict(method="Playwright", evidence=[], title=None, url=trace["url"], final_url=target)
        attempts.append(detail)
        try:
            async with asyncio.timeout(20), self.browser_limit:
                rendered = await self.renderer(self.network, target, html if code == 200 else None, detail)
                status, reason = await asyncio.to_thread(classify, 200, rendered, detail)
                if trace["title"] and detail["title"] and trace["title"].casefold() != detail["title"].casefold():
                    status, reason = "Unverified", "Rendered title differs from the original listing."
                trace["title"] = trace["title"] or detail["title"]
        except Unavailable as exc:
            reason = str(exc)
        except TimeoutError:
            reason = "Browser check timed out."
        detail["reason"] = reason
        if not key and detail.get("ats") and status == "Unverified" and "differs" not in reason:
            return await confirm(detail["ats"])
        return status, reason

    async def check(self, raw, refresh=False, schedule=False):
        raw = re.sub(r"\\([:.])", r"\1", raw.strip().removesuffix("\\"))
        async with self.limit:
            start = monotonic()
            previous = self.cache.get(raw, (0, {}))[1]
            if not refresh and raw in self.cache:
                expiry, item = self.cache[raw]
                if start < expiry:
                    return dict(item, cached=True)
            trace = dict(url=raw, final_url=None, source="Unknown", evidence=[], title=None)
            status = "Unverified"
            attempts = [dict(method="HTTP", evidence=[])]
            try:
                if len(raw) > 2048:
                    raise Unavailable("URL exceeds 2048 characters.")
                url = parse(raw)
                trace["source"] = source(str(url))
                board_key = reference(raw)
                if board_key:
                    trace["listing_id"] = board_key[1]
                elif ats_key(raw):
                    trace["listing_id"] = ats_key(raw)[2]
                elif trace["source"] == "Work at a Startup":
                    trace["listing_id"] = url.path.rstrip("/").split("/")[-1][:120]
                if trace["source"] == "Naukri":
                    job_id = parse_qs(url.query.decode("ascii")).get("file", [""])[0]
                    if re.fullmatch(r"\d{12}", job_id):
                        trace["evidence"].append(f"Naukri reference {job_id} · application link")
                async with asyncio.timeout(12):
                    code, html = await self.network.retrieve(url, trace)
                # A slow response should not consume the HTML parsing budget.
                async with asyncio.timeout(4):
                    status, reason = await asyncio.to_thread(classify, code, html, trace)
                    if code == 200 and status != "Unverified":
                        await self.discovery.remember(trace["final_url"], html)
                if status == "Active" and trace["source"] == "Ashby" and not url.path.rstrip("/").endswith("/application"):
                    dest = url.copy_with(path=url.path.rstrip("/")+"/application", query=None)
                    page = dict(method="Application destination", url=str(dest), title=None, evidence=[])
                    attempts[0].update(reason=reason, evidence=trace["evidence"].copy(), final_url=trace["final_url"])
                    attempts.append(page)
                    status, reason = "Unverified", "Application destination could not be confirmed."
                    async with asyncio.timeout(10):
                        app_code, doc = await self.network.retrieve(dest, page, redirects=False, browser=True)
                        if app_code == 200:
                            state, why = await asyncio.to_thread(classify, app_code, doc, page)
                            if state == "Active" and page.get("listing_id") == trace.get("listing_id") and page["title"] == trace["title"]:
                                status, reason = state, "Published job and application route match."
                            else:
                                page["evidence"].append(why)
                    page["reason"] = reason
                if code in (401, 403, 451):
                    reason = f"{source(trace['final_url'])} denied access (HTTP {code}). Try the employer’s public job page."
                    schedule = False
                if len(attempts) == 1:
                    attempts[0].update(reason=reason, evidence=trace["evidence"].copy(), final_url=trace["final_url"])
                if (status == "Unverified" and code == 200 and trace["source"] == "Greenhouse"
                        and reason == "Redirected to a general careers page."):
                    async with asyncio.timeout(12):
                        if await greenhouse_removed(self.network, trace, attempts):
                            status, reason = "Expired", attempts[-1]["reason"]
                if status == "Unverified" and (trace.get("fallback") or
                        (code == 200 and trace["source"] == "Stripe" and ats_key(raw)
                         and reason == "Redirected to a general careers page.")):
                    status, reason = await self.fallback(trace, html, code, attempts)
            except Unavailable as exc:
                reason = str(exc)
                if isinstance(exc, SkipCheck):
                    schedule = False
                    attempts[0]["method"] = "URL and policy check"
                    trace["final_url"] = None
            except (TimeoutError, httpx.TimeoutException):
                reason = "Source timed out."
            except (OSError, httpx.HTTPError, httpx.InvalidURL, ValueError, UnicodeError):
                reason = "Could not safely retrieve the listing."
            except Exception:
                logging.exception("Unexpected validation failure")
                reason = "Unable to process this page."
            if "reason" not in attempts[0]:
                attempts[0].update(reason=reason, evidence=trace["evidence"].copy())
            if (status == "Unverified" and trace["source"] in ("Naukri", "Indeed", "Instahyre")
                    and "Conflicting" not in reason and "Multiple possible" not in reason):
                try:
                    async with asyncio.timeout(30):
                        result_match = await self.discovery.find(trace, attempts, refresh)
                    if result_match:
                        status, reason = result_match
                        trace["final_url"] = attempts[-1].get("final_url")
                    elif len(attempts) > 1 and attempts[-1]["method"] == "Cross-check":
                        reason += " " + attempts[-1]["reason"]
                except (TimeoutError, ValueError, TypeError, KeyError, httpx.HTTPError):
                    attempts[-1].setdefault("reason", "Independent check unavailable.")
            for detail in attempts[1:]:
                trace["evidence"].extend(detail["evidence"])
            for field in ("mime", "ats", "fallback"):
                trace.pop(field, None)
            if reason not in trace["evidence"]:
                trace["evidence"].append(reason)
            now = datetime.now(timezone.utc)
            for step in attempts:
                step["checked_at"] = now.isoformat()
                step.setdefault("reason", reason)
            due = None
            if schedule and len(raw) <= 2048:
                old = self.pending.pop(raw, None)
                if old:
                    old.cancel()
                if status == "Unverified" and len(self.pending) < 512:
                    delay = 300
                    due = (now + timedelta(seconds=delay)).isoformat()
                    self.pending[raw] = asyncio.create_task(self.follow_up(raw, delay))
            category = {"Active":"Confirmed open","Expired":"Confirmed closed"}.get(status)
            if not category:
                category = ("Inaccessible source" if re.search(
                    "denied|restrict|permission|policy|timed out|challenge|rate limit|unable to process|could not safely|unavailable|application actions|406|robots",
                    attempts[0]["reason"], re.I) else "Insufficient or conflicting evidence")
                trace["evidence"].append(category)
            result = dict(**trace, status=status, category=category, reason=reason, cached=False,
                          decision={"Active": "Keep", "Expired": "Remove", "Unverified": "Deprioritize"}[status],
                          method=attempts[-1]["method"], next_check=due,
                          attempts=(previous.get("attempts", []) + attempts)[-12:],
                          checked_at=now.isoformat(),
                          duration_ms=round((monotonic() - start) * 1000))
            if len(self.cache) >= 512:
                self.cache.pop(next(iter(self.cache)))
            if len(raw) <= 2048:
                self.cache[raw] = (monotonic() + (30 if status == "Unverified" else 300), result)
            return result

    async def batch(self, urls, **options):
        unique = list(dict.fromkeys(urls))
        # Index submitted employer pages before checking third-party links.
        boards, others = [], []
        for u in unique:
            try:
                board = reference(u)
            except ValueError:
                board = None
            (boards if board else others).append(u)
        results = {}
        for group in (others, boards):
            checks = await asyncio.gather(*(self.check(u, **options) for u in group))
            results.update(zip(group, checks))
        return [results[u] for u in unique]


app = FastAPI(title="Job Freshness Validator")


class Snapshot(BaseModel):
    url: str = Field(max_length=2048)
    html: str = Field(max_length=2000000)
    saved: int


@app.post("/api/snapshot")
def snapshot(data: Snapshot):
    """Inspect local evidence without fetching resources or recording it in the shared cache."""
    start = monotonic()
    now = datetime.now(timezone.utc)
    if not 0 <= now.timestamp()*1000 - data.saved <= 900000:
        raise HTTPException(400, "Save a fresh copy of the job description.")
    soup = BeautifulSoup(data.html, "html.parser")
    urls = re.findall(r"<!-- saved from url=\(\d+\)(https://\S+?)\s*-->", data.html[:4096])
    urls.extend(t.get("href") or t.get("content") for t in soup.select('link[rel=canonical],meta[property="og:url"]'))
    try:
        key = reference(data.url)
        if not key or not urls or any(not u or parse(u).scheme != "https" or not listing(u)
                                      or reference(u) != key for u in urls):
            raise ValueError()
        final = str(parse(urls[0]))
        page = dict(url=final, final_url=final, title=None, evidence=["File modified " +
                    datetime.fromtimestamp(data.saved/1000, timezone.utc).isoformat()])
        status, reason = classify(200, data.html, page)
    except (Unavailable, ValueError, TypeError, AttributeError, RecursionError):
        raise HTTPException(400, "Could not confirm the saved listing ID.")
    return dict(method="Saved page", status=status, reason="At save time · " + reason,
                decision={"Active":"Keep","Expired":"Remove","Unverified":"Deprioritize"}[status],
                title=page["title"], final_url=final, evidence=page["evidence"],
                checked_at=now.isoformat(), duration_ms=round((monotonic()-start)*1000))
validator = Validator()


@app.post("/api/validate")
async def validate(batch: Batch):
    return await validator.batch(batch.urls, refresh=batch.refresh, schedule=True)


@app.post("/api/latest")
async def latest(batch: Batch):
    return [validator.cache[u][1] for u in batch.urls if u in validator.cache]


# Fictional fixtures run through the same classifier without making network calls.
SAMPLES = [
    ("boards.greenhouse.io/example/jobs/101", "Product Designer", "Northstar", 200, '<button>Apply now</button>'),
    ("jobs.lever.co/example/102", "Frontend Engineer", "Forma", 200, '<p>Applications closed.</p>'),
    ("jobs.example.org/103", "Data Analyst", "Lumen", 403, ''),
    ("jobs.lever.co/example/104", "Platform Engineer", "Relay", 200, '<a href="/apply">Apply for this job</a>'),
    ("jobs.example.org/105", "UX Researcher", "Arcwell", 410, ''),
    ("boards.greenhouse.io/example/jobs/106", "Product Manager", "Cascade", 200, '<form id="application_form"><input></form>'),
]


@app.get("/api/demo")
async def demo(index: int | None = None):
    async def fake_dns(url):
        return "192.0.2.1"

    def fixture(request):
        _, title, _, code, body = next(row for row in SAMPLES if request.url.path == "/" + row[0].split("/", 1)[1])
        return httpx.Response(code, text=f"<h1>{title}</h1>{body}")

    simulator = Validator(Retriever(httpx.MockTransport(fixture), fake_dns, policies=False))
    samples = [row for i, row in enumerate(SAMPLES) if index is None or i == index]
    results = await simulator.batch(["https://" + row[0] for row in samples])
    for result, (_, title, company, *_) in zip(results, samples):
        result.update(title=title, company=company, simulated=True)
    return results


dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if dist.exists():
    app.mount("/", StaticFiles(directory=dist, html=True))
