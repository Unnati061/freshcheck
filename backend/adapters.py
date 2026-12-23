"""Source-specific selectors and conservative public ATS lookups."""
import json
import re
from urllib.parse import urlsplit, parse_qs, urljoin

from .network import parse

ADAPTERS = {
    "Work at a Startup": (
        ".job-title, [data-testid=job-title]",
        r"(?:this )?job (?:is not available|has been taken down|is no longer active|does not exist)",
        r"apply to this job|apply to .+ on yc"),
    "Indeed": (
        ".jobsearch-JobInfoHeader-title, [data-testid=jobsearch-JobInfoHeader-title]",
        r"(?:this )?job has expired on indeed|this job posting has expired|"
        r"this job is no longer available on indeed",
        r"apply on company site|apply on employer site|easily apply"),
    "Unstop": (
        ".opportunity-title, [data-testid=opportunity-title]",
        r"(?:this )?opportunity (?:has expired|is closed|is no longer available|not found)|"
        r"registrations? (?:are |is |has |have )?closed",
        r"register now|apply on website"),
}


def source(url):
    host = (urlsplit(url).hostname or "").rstrip(".")
    if host in ("jobs.ashbyhq.com", "jobs.smartrecruiters.com", "stripe.com"):
        return {"jobs.ashbyhq.com":"Ashby", "jobs.smartrecruiters.com":"SmartRecruiters", "stripe.com":"Stripe"}[host]
    if host in ("jobs.lever.co", "jobs.eu.lever.co"):
        return "Lever"
    if host.endswith(".greenhouse.io"):
        return "Greenhouse"
    for domain, name in (("naukri.com", "Naukri"), ("instahyre.com", "Instahyre"),
                         ("workatastartup.com", "Work at a Startup"),
                         ("indeed.com", "Indeed"), ("indeed.co.in", "Indeed"),
                         ("indeed.co.uk", "Indeed"), ("unstop.com", "Unstop")):
        if host == domain or host.endswith("." + domain):
            return name
    return "Generic"


def listing(url):
    parts = urlsplit(url)
    path = parts.path.rstrip("/")
    name = source(url)
    if name == "Indeed":
        return bool(parse_qs(parts.query).get("jk") or re.search(r"/viewjob/[^/]+$", path)
                    or re.fullmatch(r"/job/[\w-]+-[0-9a-f]{16}", path, re.I))
    if name == "Instahyre":
        return bool(re.fullmatch(r"/job-\d+-[\w-]+", path))
    if name == "Naukri":
        return bool(re.fullmatch(r"/job-listings-[\w-]+-\d{12}", path))
    if name == "Unstop":
        return bool(re.fullmatch(r"/(?:jobs|internships|job|internship)/[^/]+-\d+(?:/amp)?", path))
    if name == "Work at a Startup":
        return bool(re.search(r"/jobs/[^/]+$", path))
    return bool(path and not re.fullmatch(
        r"(?:.*/)?(?:careers|jobs|openings|positions|jobs/search|open-positions|login|signin|search)", path, re.I)
        and (name == "Generic" or "/" in path.strip("/")))


def unstop_public_page(url):
    """Select the publisher's public HTML representation before any listing GET."""
    if url.scheme == "https" and url.host == "unstop.com" and re.fullmatch(
            r"/(?:jobs|internships)/[A-Za-z0-9_-]+-[0-9]+/?", url.path):
        return url.copy_with(path=url.path.rstrip("/") + "/amp", query=None)
    return url


def ats_key(url):
    parts = urlsplit(url)
    if parts.hostname == "stripe.com" and parts.scheme == "https" and parts.path in ("/jobs/search", "/careers/search"):
        keys = parse_qs(parts.query).get("gh_jid", [])
        if len(keys) == 1 and re.fullmatch(r"\d+", keys[0]):
            return "Greenhouse", "stripe", keys[0]
    if parts.hostname in ("boards.greenhouse.io", "job-boards.greenhouse.io"):
        match = re.fullmatch(r"/([\w-]+)/jobs/(\d+)/?", parts.path)
        if match:
            return "Greenhouse", *match.groups()
    if parts.hostname == "jobs.lever.co":
        match = re.fullmatch(r"/([\w-]+)/([a-fA-F0-9-]{36})(?:/apply)?/?", parts.path)
        if match:
            return "Lever", *match.groups()


def identify(trace, body):
    direct = ats_key(trace["url"])
    if direct:
        return direct
    if not trace.get("title"):
        return None
    # Only follow an explicitly labelled application link, never search by title.
    keys = {ats_key(urljoin(trace["final_url"], a["href"])) for a in body.select("a[href]")
            if re.fullmatch(r"(?:apply.*|application link|view on (?:greenhouse|lever))",
                            a.get_text(" ", strip=True), re.I)}
    keys.discard(None)
    return keys.pop() if len(keys) == 1 else None


async def verify_ats(network, key, title, attempt):
    vendor, board, identifier = key
    if vendor == "Greenhouse":
        url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{identifier}?questions=true"
    else:
        url = f"https://api.lever.co/v0/postings/{board}/{identifier}?mode=json"
    code, content = await network.retrieve(parse(url), attempt, redirects=False)
    if code != 200:
        return None
    data = json.loads(content)
    if not isinstance(data, dict) or str(data.get("id")) != identifier:
        return None
    if vendor == "Greenhouse":
        name, link = data.get("title"), data.get("absolute_url")
        application = bool(data.get("questions"))
    else:
        name, link = data.get("text"), data.get("applyUrl")
        application = isinstance(link, str) and urlsplit(link).path.rstrip("/").endswith("/apply")
    if not isinstance(name, str) or not name.strip() or not isinstance(link, str):
        return None
    if title and " ".join(title.casefold().split()) != " ".join(name.casefold().split()):
        return None
    if application and ats_key(link) == key:
        attempt["evidence"].append(f"{vendor} · {board} · {identifier} · application path confirmed")
        return name


async def greenhouse_removed(network, trace, attempts):
    """Only a publisher error redirect plus two agreeing API responses can confirm removal."""
    key = ats_key(trace["url"])
    if not key or key[0] != "Greenhouse":
        return False
    _, board, identifier = key
    original = urlsplit(trace["url"])
    if (original.scheme != "https" or original.hostname != "job-boards.greenhouse.io" or
            trace["final_url"] != f"https://job-boards.greenhouse.io/{board}?error=true"):
        return False
    root = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
    detail = dict(method="Board redirect + public ATS", evidence=["Employer board redirected job with error=true"],
                  reason="No complete confirmation of removal.")
    attempts.append(detail)
    try:
        code, _ = await network.retrieve(parse(f"{root}/{identifier}"), detail, browser=True, redirects=False)
        if code != 404:
            return False
        code, body = await network.retrieve(parse(root), detail, browser=True, redirects=False)
        if code != 200:
            return False
        data = json.loads(body)
        jobs = data.get("jobs")
        if (not isinstance(jobs, list) or not jobs or data.get("meta", {}).get("total") != len(jobs)
                or not all(j.get("id") and str(j["id"]) != identifier for j in jobs)):
            return False
        detail["evidence"].append(f"ID {identifier} absent from all {len(jobs)} published jobs")
        detail["reason"] = "Job unavailable on its board and individual API."
        return True
    except (ValueError, TypeError, AttributeError, RecursionError):
        return False
