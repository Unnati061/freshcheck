"""Read publisher identity and controls from public HTML. Never execute embedded JS."""
import json
import re
from urllib.parse import urlsplit, parse_qs


def published(soup, job, trace, dates, positive):
    url = urlsplit(trace["final_url"])
    original = urlsplit(trace["url"])
    ev = trace["evidence"]
    org = job.get("hiringOrganization")
    location = job.get("jobLocation")
    if isinstance(location, list):
        location = location[0] if len(location) == 1 else None
    addr = location.get("address") if isinstance(location, dict) else None
    identifier = job.get("identifier")
    def record(field, value):
        if isinstance(value, (int, str)) and str(value).strip():
            trace[field] = str(value).strip()[:160]
            ev.append(f"{field.replace('_', ' ').title()} · {trace[field]}")
    record("company", org.get("name") if isinstance(org, dict) else org)
    record("location", addr.get("addressLocality") if isinstance(addr, dict) else addr)
    record("requisition", identifier.get("value") if isinstance(identifier, dict) else identifier)
    if url.hostname == "jobs.ashbyhq.com":
        key = re.fullmatch(r"/([\w-]+)/([a-fA-F0-9-]{36})(?:/application)?/?", url.path)
        scripts = [t.string for t in soup.select("script") if t.string and t.string.strip().startswith("window.__appData = ")]
        if not key or len(scripts) != 1:
            return "Missing unique Ashby posting data."
        try:
            data = json.JSONDecoder().raw_decode(scripts[0].split("window.__appData = ", 1)[1])[0]
            post = data["posting"]
            employer = data["organization"]
            if (not isinstance(post, dict) or post.get("id") != key[2] or
                    employer.get("hostedJobsPageSlug") != key[1] or post.get("title") != trace["title"] or
                    data.get("maintenanceMode") or post.get("isConfidential") is not False):
                return "Conflicting or incomplete Ashby identity."
            record("listing_id", key[2])
            record("company", employer.get("name"))
            record("location", post.get("locationName"))
            if post.get("applicationDeadline"):
                dates.append(("Deadline", post["applicationDeadline"]))
            if post.get("isListed") is True:
                positive.append("Ashby published posting · matching board, ID and title")
        except (ValueError, KeyError, AttributeError, TypeError, RecursionError):
            return "Unreadable Ashby posting data."
    elif url.hostname == "jobs.smartrecruiters.com":
        key = re.fullmatch(r"/([\w-]+)/(\d+)(?:-[^/]*)?/?", url.path)
        canonical = soup.select_one('link[rel="canonical"][href]')
        heading = soup.select('h1[itemprop="title"]')
        if (not key or len(heading) != 1 or not canonical or
                canonical["href"].rstrip("/") != "https://jobs.smartrecruiters.com" + url.path.rstrip("/")):
            return "Missing unique SmartRecruiters identity."
        trace["title"] = heading[0].get_text(" ", strip=True)[:160]
        record("listing_id", key[2])
        for field, selector in (("company",'[itemprop="hiringOrganization"] [itemprop="name"]'),
                                ("location",'[itemprop="addressLocality"]')):
            el = soup.select_one(selector)
            if el:
                record(field, el.get("content") or el.get_text(strip=True))
        if soup.select_one('.js-oneclick[data-sr-track="apply"]:not([disabled]):not(.hidden):not([aria-disabled=true])'):
            positive.append("SmartRecruiters · enabled application control on canonical job")
    elif url.hostname == "stripe.com":
        key = parse_qs(original.query).get("gh_jid")
        if key and (len(key) != 1 or url.path.rstrip("/").split("/")[-1] != key[0]):
            return "Conflicting employer requisition number."
        if key:
            record("listing_id", key[0])
    elif url.hostname == "unstop.com":
        key = re.search(r"-(\d+)(?:/amp)?/?$", url.path)
        if key:
            record("listing_id", key[1])
