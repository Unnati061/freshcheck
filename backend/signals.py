import json
from .published import published
import re
from datetime import date, datetime, timezone, timedelta

from bs4 import BeautifulSoup
from .adapters import ADAPTERS, identify, listing, source


def generic(url):
    return not listing(url)


def postings(node):
    if isinstance(node, list):
        for item in node:
            yield from postings(item)
    elif isinstance(node, dict):
        types = node.get("@type", [])
        if "JobPosting" in (types if isinstance(types, list) else [types]):
            yield node
        if "@graph" in node:
            yield from postings(node["@graph"])


def elapsed(value):
    try:
        now = datetime.now(timezone.utc)
        if len(value) == 10:
            return date.fromisoformat(value) < (now - timedelta(hours=12)).date()
        instant = datetime.fromisoformat(value)
        if instant.tzinfo:
            return instant < now
        return instant < (now - timedelta(hours=12)).replace(tzinfo=None)
    except ValueError:
        return None


BLOCK = re.compile(r"access denied|verify (?:that )?you are (?:a )?human|just a moment\.\.\.|"
                   r"too many requests|temporarily unavailable|sign in to continue|"
                   r"complete (?:the )?captcha|\bcaptcha\b|checking your browser|security check required|"
                   r"login required|request blocked|service unavailable|permission denied|forbidden|"
                   r"security policy|automated requests|bot detection|unusual traffic|enable cookies|"
                   r"access restricted|request rejected|cloudflare ray id", re.I)
CLOSED = re.compile(r"^(?:(?:sorry[,! ]+|unfortunately,? )?(?:this |the )?"
                    r"(?:(?:job(?: posting)?|position|role|listing|vacancy) (?:is |has been |was )?"
                    r"(?:no longer available|no longer open|filled|closed|expired|removed)|"
                    r"applications (?:are |have )?(?:closed|no longer being accepted)|"
                    r"(?:we are |we're )?no longer accepting applications(?: for this (?:role|position|job))?))"
                    r"(?:[.!]|$)", re.I)
DEADLINE = re.compile(r"^(?:application deadline|registration deadline|apply by|applications close)\s*:?\s*(\d{4}-\d\d-\d\d|\d{1,2} [A-Za-z]{3} \d{4})\.?$", re.I)
MISSING = re.compile(r"(?:(?:error )?404\s*[-:–|]?\s*)?(?:(?:job|page|listing|position) (?:was )?not found|"
                     r"(?:this |the )?(?:job|listing|position|page) (?:is unavailable|does not exist|"
                     r"has expired|has been removed|is no longer accepting applications|"
                     r"is not available|is no longer active|is no longer listed)|"
                     r"(?:the )?(?:job|page) (?:you are|you're) looking for (?:does not exist|could not be found|is no longer available))[.!]?", re.I)


def classify(code, html, trace):
    evidence = trace["evidence"]
    final = trace["final_url"]
    unknown = "Unverified"
    soup = BeautifulSoup(html, "html.parser")
    trace["fallback"] = False
    for tag in soup.select("nav, footer, aside, template, [hidden], [aria-hidden=true], .related-jobs"):
        tag.decompose()
    body = soup.main or soup.body or soup
    visible = " ".join(soup.stripped_strings)
    if code in (401, 403, 407, 429, 451) or BLOCK.search(visible) or soup.select_one("#challenge-form, input[type=password], iframe[src*=captcha], .cf-turnstile"):
        return unknown, "Access restricted or challenge detected."
    if code == 406:
        trace["fallback"] = listing(final)
        return unknown, "HTTP 406 · no acceptable representation."
    if code in (404, 410):
        if trace["url"] != final or generic(final):
            return unknown, "Redirect target unavailable."
        return "Expired", f"Listing returned HTTP {code}."
    if code != 200:
        return unknown, f"Unexpected HTTP {code}."
    if generic(final):
        return unknown, ("Redirected to a general careers page." if final != trace["url"]
                         else "No specific listing identified.")
    jobs = []
    for tag in soup.select('script[type="application/ld+json"]'):
        try:
            jobs.extend(postings(json.loads(tag.get_text())))
        except (ValueError, RecursionError):
            continue
    if len(jobs) > 1 or len([h for h in body.select("h1") if h.get_text(strip=True)]) > 1:
        return unknown, "Multiple possible listings."
    job = jobs[0] if jobs else {}
    if job:
        evidence.append("JobPosting metadata")
    selector, closed, apply = ADAPTERS.get(source(final), ("h1", r"(?!)", r"(?!)"))
    heading = body.select_one(selector) or body.select_one(".posting-headline h2, .app-title, h1")
    title = job.get("title") or (heading and heading.get_text(" ", strip=True))
    if (isinstance(title, str) and not CLOSED.match(title) and not MISSING.fullmatch(title)
            and not re.fullmatch(closed, title, re.I) and title.strip().lower() not in ("404", "loading", "loading...")):
        trace["title"] = title[:160]

    negative, positive = [], []
    lines = list(body.stripped_strings)
    if soup.title and MISSING.fullmatch(soup.title.get_text(strip=True)):
        lines.append(soup.title.get_text(strip=True))
    lines.extend(tag.get_text(" ", strip=True) for tag in body.select("h1,h2,p,[role=alert]"))
    for line in lines:
        line = " ".join(line.split()).replace("’", "'")
        missing = re.fullmatch(r"404\s+not found[.!]?", line, re.I) if len(visible) < 180 else None
        match = CLOSED.match(line) or MISSING.fullmatch(line) or missing or re.fullmatch(closed + r"[.!]?", line, re.I)
        if match:
            negative.append(match[0])
            break
    dates = [("validThrough", job.get("validThrough"))]
    issue = published(soup, job, trace, dates, positive)
    if issue:
        return unknown, issue
    for line in dict.fromkeys(lines):
        match = DEADLINE.fullmatch(line.strip())
        if match:
            value = match[1]
            if " " in value:
                try:
                    value = datetime.strptime(value, "%d %b %Y").date().isoformat()
                except ValueError:
                    continue
            dates.append(("Deadline", value))
            if len(dates) > 4:
                return unknown, "Multiple deadlines on page."
    future = False
    for label, value in dates:
        if isinstance(value, str):
            past = elapsed(value)
            evidence.append(f"{label} · {value[:50]}")
            if past:
                negative.append("Application deadline passed")
            elif past is False:
                future = True

    controls = body.select('a[href], button, input[type=submit]')
    for control in controls:
        if control.has_attr("disabled") or control.get("aria-disabled") == "true":
            continue
        label = control.get_text(" ", strip=True) or control.get("value", "")
        if ((re.fullmatch(r"apply(?: now| for this (?:job|position|role))?|submit application", label, re.I)
                or re.fullmatch(apply, label, re.I))
                and control.get("href", "button") not in ("", "#")):
            positive.append("Apply control available")
            break
    if body.select_one("form:is(#application_form,#application-form,#application,[action*=apply]) input:not([disabled]):not([type=hidden])"):
        positive.append("Application form present")
    evidence.extend(negative + positive)
    if negative and (positive or future):
        return unknown, "Conflicting listing signals."
    if negative:
        if final != trace["url"] and (MISSING.fullmatch(negative[0]) or negative[0].startswith("404")):
            return unknown, "Redirect target unavailable."
        return "Expired", negative[0].rstrip(".") + "."
    if positive and trace["title"]:
        if positive[0].startswith("Ashby"):
            return "Active", "Publisher lists this exact opening."
        return "Active", "Listing has an application path."
    trace["fallback"] = True
    trace["ats"] = identify(trace, body)
    return unknown, "Insufficient evidence of an open role."
