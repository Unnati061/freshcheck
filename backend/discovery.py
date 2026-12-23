"""Discover independent postings. A search result is a lead, never a verdict."""
import asyncio
import json
import os
import re
from time import monotonic
from urllib.parse import parse_qs, urlsplit

import httpx
from bs4 import BeautifulSoup

from .adapters import source, ats_key, listing
from .network import parse, Unavailable
from .signals import classify, postings
from .public_search import PublicSearch, PROVIDERS

BANK = "careers.bankofamerica.com"
SITEMAP = f"https://{BANK}/sitemap_main.xml"


def reference(raw):
    u = urlsplit(raw)
    provider = source(raw)
    if provider == "Indeed":
        m = re.fullmatch(r"/job/[\w-]+-([0-9a-f]{16})/?", u.path, re.I)
        key = m[1] if m else parse_qs(u.query).get("jk", [""])[0]
        if re.fullmatch(r"[0-9a-fA-F]{16}", key):
            return provider, key.lower()
    if provider == "Naukri":
        m = re.fullmatch(r"/job-listings-[\w-]+-(\d{12})/?", u.path)
        key = m[1] if m else parse_qs(u.query).get("file", [""])[0]
        if re.fullmatch(r"\d{12}", key):
            return provider, key
    if provider == "Instahyre":
        m = re.fullmatch(r"/job-(\d+)-[\w-]+/?", u.path)
        if m:
            return provider, m[1]


def trusted(raw):
    u = parse(raw)
    if u.scheme != "https":
        return False
    return bool(ats_key(raw) or
                (u.host == "careers.appliedmaterials.com" and re.fullmatch(r"/job/[\w-]+/[\w-]+/\d+/\d+/?", u.path)) or
                (u.host.endswith(".myworkdayjobs.com") and re.fullmatch(r"/(?:[\w-]+/){1,2}job/[\w-]+/[\w-]+_[\w-]+/?", u.path)) or
                (u.host == BANK and re.fullmatch(
        r"/en-us/job-detail/\d+/[\w-]+/?", u.path)))


def single_job(html):
    soup = BeautifulSoup(html, "html.parser")
    jobs = []
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            jobs.extend(postings(json.loads(script.get_text())))
        except (ValueError, RecursionError):
            continue
    return jobs[0] if len(jobs) == 1 else {}


def headline_matches(job, indexed_title):
    employer = job.get("hiringOrganization")
    company = employer.get("name") if isinstance(employer, dict) else None
    def words(value):
        return " ".join(re.findall(r"\w+", value.casefold())) if isinstance(value, str) else ""
    role, org = words(job.get("title")), words(company)
    headline = words(indexed_title)
    return bool(role and org and any(headline == expected or headline.startswith(expected + " ")
                                     for expected in (role+" at "+org, role+" "+org, org+" "+role)))


def references(html):
    return job_references(single_job(html))


def exact_requisition(trace, job):
    def norm(value):
        return " ".join(value.casefold().split()) if isinstance(value, str) else ""
    org, place, key = (job.get(k) for k in ("hiringOrganization","jobLocation","identifier"))
    if isinstance(place, list) and len(place) == 1:
        place = place[0]
    if not all(isinstance(x, dict) for x in (org,place,key)):
        return False
    address = place.get("address")
    if not isinstance(address, dict):
        return False
    fields = {"title":job.get("title"), "company":org.get("name"),
              "location":address.get("addressLocality"), "requisition":key.get("value")}
    return all(norm(trace.get(k)) and norm(trace[k]) == norm(v) for k,v in fields.items())


def job_references(job):
    found = set()
    for field in ("sameAs", "url", "mainEntityOfPage"):
        values = job.get(field, [])
        for value in values if isinstance(values, list) else [values]:
            if isinstance(value, dict):
                value = value.get("@id")
            if isinstance(value, str) and value.startswith("https://"):
                identity = reference(value)
                if identity:
                    found.add(identity)
    return found


class Discovery:
    def __init__(self, network):
        self.network = network
        self.index = {}
        self.bank_cache = (0, [])
        self.lock = asyncio.Lock()
        self.key = os.getenv("FRESHCHECK_BRAVE_KEY") if network.transport is None else None
        self.pause_until = 0
        self.public = PublicSearch() if network.transport is None else None

    async def remember(self, raw, html):
        if not trusted(raw):
            return
        for identity in await asyncio.to_thread(references, html):
            if len(self.index) >= 512:
                self.index.pop(next(iter(self.index)))
            self.index[identity] = list(dict.fromkeys([raw, *self.index.get(identity, [])]))[:3]

    async def search(self, identity):
        if monotonic() < self.pause_until:
            raise Unavailable("Search provider cooldown.")
        async with httpx.AsyncClient(trust_env=False, timeout=5) as client:
            response = await client.get("https://api.search.brave.com/res/v1/web/search",
                headers={"X-Subscription-Token": self.key},
                params={"q": f'"{identity[1]}" "{identity[0]}" job', "count": 10})
            if response.status_code == 429:
                self.pause_until = monotonic() + 3600
            response.raise_for_status()
            return [r["url"] for r in response.json().get("web", {}).get("results", [])]

    async def bank(self, role, detail):
        async with self.lock:
            until, urls = self.bank_cache
            if monotonic() > until:
                code, xml = await self.network.retrieve(parse(SITEMAP), detail, browser=True, redirects=False)
                if code != 200 or "<urlset" not in xml:
                    raise Unavailable("Employer index unavailable.")
                urls = re.findall(r"<loc>(https://careers\.bankofamerica\.com/en-us/job-detail/\d+/[\w-]+/?)</loc>", xml)
                if not urls:
                    raise Unavailable("Employer index had no readable job URLs.")
                self.bank_cache = monotonic() + 900, urls
            detail["evidence"].append(f"Bank of America · searched {len(urls)} official posting URLs for {role.replace('-', ' ')}")
            return [url for url in urls if url.rstrip("/").split("/")[-1].startswith(role)]

    async def find(self, trace, attempts, refresh=False):
        identity = reference(trace["url"])
        if not identity:
            return
        detail = dict(method="Cross-check", evidence=[f"{identity[0]} reference {identity[1]}"])
        attempts.append(detail)
        evidence = detail["evidence"]
        candidates = list(self.index.get(identity, []))
        applications = {}
        fields = [trace.get(k) for k in ("company", "title", "location", "requisition")]
        if (self.public and not self.key and os.getenv("FRESHCHECK_PUBLIC_SEARCH","1") != "0"
                and all(isinstance(v,str) and re.fullmatch(r"[\w .,&()+/-]{2,100}",v) for v in fields)):
            for provider in PROVIDERS:
                hits, outcome = await self.public.query(provider, tuple(fields), refresh)
                evidence.append(f"{provider} · exact employer, role, location and requisition · {outcome}")
                for link, _ in hits:
                    try:
                        if trusted(link):
                            candidates.append(link)
                    except (ValueError, Unavailable, httpx.InvalidURL):
                        continue
                if candidates:
                    break
        match = re.fullmatch(r"/job-\d+-([a-z0-9-]+)-at-bank-of-america(?:-[a-z0-9-]+)?/?",
                             urlsplit(trace["url"]).path)
        if identity[0] == "Instahyre" and match:
            try:
                hits = await self.bank(match[1], detail)
                evidence.append(f"{len(hits)} possible employer matches")
                candidates.extend(hits)
            except (Unavailable, OSError, httpx.HTTPError):
                evidence.append("Bank of America directory unavailable")
        if self.key:
            try:
                candidates.extend(await self.search(identity))
                evidence.append("Public search by exact listing ID")
            except (ValueError, KeyError, Unavailable, OSError, httpx.HTTPError):
                evidence.append("Public search unavailable")
        elif self.public and os.getenv("FRESHCHECK_PUBLIC_SEARCH", "1") != "0":
            for provider in PROVIDERS:
                hits, outcome = await self.public.query(provider, identity, refresh)
                evidence.append(f"{provider} · {outcome} · {len(hits)} results" if outcome in ("searched", "cached")
                                else f"{provider} · {outcome}")
                exact = False
                for link, title in hits:
                    try:
                        if reference(link) == identity:
                            exact = True
                            evidence.append(f"{provider} · indexed match only · {title}")
                            evidence.append(link.split("?")[0])
                            if identity[0] == "Naukri" and listing(link) and urlsplit(link).hostname == "www.naukri.com":
                                canonical = link.split("?")[0]
                                trace["canonical_url"] = canonical
                                if "www.naukri.com" in self.network.source_hosts and canonical != trace["url"]:
                                    page = dict(url=canonical, title=None, evidence=[])
                                    try:
                                        code, doc = await self.network.retrieve(parse(canonical), page, browser=True, redirects=False)
                                        if code == 200:
                                            state, reason = await asyncio.to_thread(classify, code, doc, page)
                                            evidence.extend(page["evidence"])
                                            if page["title"] and state != "Unverified":
                                                trace["title"] = page["title"]
                                                detail.update(reason=reason, final_url=canonical)
                                                return state, reason
                                    except (Unavailable, httpx.HTTPError, OSError):
                                        evidence.append("Canonical listing unavailable")
                                else:
                                    evidence.append("Canonical listing identified · direct check requires permission")
                            if listing(link):
                                for target in getattr(hits, "applications", {}).get(link, ()):
                                    applications[target] = title
                        elif trusted(link):
                            candidates.append(link)
                    except (ValueError, Unavailable, httpx.InvalidURL):
                        continue
                if exact:
                    break
        linked = headline = None
        if len(applications) == 1:
            target = next(iter(applications))
            try:
                if trusted(target):
                    linked = str(parse(target).copy_with(query=None))
                    headline = applications[target]
                    candidates.insert(0, linked)
                    evidence.append("Checking application link from the indexed listing")
            except (ValueError, Unavailable, httpx.InvalidURL):
                pass
        matches = []
        checked = 0
        for raw in dict.fromkeys(candidates):
            if checked >= 3:
                break
            try:
                if not trusted(raw):
                    continue
                checked += 1
                url = parse(raw).copy_with(query=None)
                page = dict(url=str(url), title=None, evidence=[])
                code, html = await self.network.retrieve(url, page, browser=True, redirects=False)
                if code != 200:
                    continue
                job = await asyncio.to_thread(single_job, html)
                refs = job_references(job)
                if not refs and exact_requisition(trace, job):
                    page["evidence"].append("Matching requisition, employer, role and location")
                elif refs != {identity}:
                    if refs or str(url) != linked or not headline_matches(job, headline):
                        continue
                    page["evidence"].append("Exact listing application link · role and employer match")
                else:
                    page["evidence"].append("Matching JobPosting reference")
                state, reason = await asyncio.to_thread(classify, code, html, page)
                if page["title"] and state != "Unverified":
                    matches.append((state, reason, page))
            except (ValueError, Unavailable, OSError, httpx.HTTPError, httpx.InvalidURL):
                continue
        if len(matches) == 1:
            state, reason, page = matches[0]
            detail.update(reason=reason, final_url=page["url"])
            evidence.extend([page["url"], *page["evidence"]])
            trace["title"] = page["title"]
            return state, reason
        detail["reason"] = ("Search found the listing ID, but current availability is unconfirmed."
                            if any("indexed match only" in s for s in evidence)
                            else "No unique employer posting linked to this listing ID.")
        evidence.append(detail["reason"])
