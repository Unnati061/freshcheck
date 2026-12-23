"""Keyless search for public board identifiers. Never send submitted URLs."""
import asyncio
import json
import re
from time import monotonic

import httpx

PROVIDERS = {
    "Exa": ("https://mcp.exa.ai/mcp", "web_search_exa"),
    "Purili": ("https://puri.li/mcp", "web_search"),
}


class Limited(Exception):
    pass


class Hits(list):
    def __init__(self):
        super().__init__()
        self.applications = {}

    def record(self, url, title, excerpt):
        if (len(self) >= 8 or not isinstance(url, str) or not isinstance(title, str)
                or not url.startswith("https://") or len(url) > 2048):
            return
        self.append((url, title[:160]))
        if isinstance(excerpt, str):
            links = re.findall(
                r"(?im)^[ \t]*(?:apply here|application (?:url|link)|apply on company website)"
                r"[ \t]*:[ \t]*(https://[^\s<>]{1,2048})[ \t]*\r?$", excerpt)
            self.applications.setdefault(url, set()).update(links)


def unpack(provider, data):
    messages = [s[5:].strip() for s in data.splitlines() if s.startswith("data:")]
    message = json.loads(messages[-1] if messages else data)
    result = message.get("result", {})
    content = [item["text"] for item in result.get("content", []) if item.get("type") == "text"]
    if re.search(r"rate limit|too many requests|quota exceeded", str(message.get("error", "")) + " ".join(content)[:180], re.I):
        raise Limited()
    if not content or result.get("isError"):
        raise ValueError("Invalid search response")
    pairs = Hits()
    if provider == "Purili":
        rows = json.loads(content[0])["results"]
        for item in rows[:8]:
            pairs.record(item["url"], item.get("title", ""), item.get("snippet") or item.get("description"))
        return pairs
    for block in content:
        for section in re.split(r"(?m)(?=^Title:)", block):
            hit = re.match(r"Title: *([^\r\n]*)\r?\nURL: *(https://[^\s]+)", section)
            if hit:
                pairs.record(hit[2], hit[1], section[hit.end():])
    if not pairs and "no results" not in content[0].lower():
        raise ValueError("Unrecognized search response")
    return pairs


class PublicSearch:
    def __init__(self, transport=None):
        self.transport = transport
        self.cache = {}
        self.cooldowns = {}
        self.locks = {name: asyncio.Lock() for name in PROVIDERS}

    async def query(self, provider, identity, refresh=False):
        endpoint, name = PROVIDERS[provider]
        cache_key = provider, identity
        async with self.locks[provider]:
            expiry, hits = self.cache.get(cache_key, (0, []))
            if not refresh and monotonic() < expiry:
                return hits, "cached"
            if monotonic() < self.cooldowns.get(provider, 0):
                return [], "rate limited"
            args = {"query": f'"{identity[1]}" "{identity[0]}" job'}
            if len(identity) == 4:
                args["query"] = " ".join(f'"{s}"' for s in identity) + " careers"
            if provider == "Exa":
                args["numResults"] = 5
            payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": name, "arguments": args}}
            delay = 900
            try:
                async with httpx.AsyncClient(transport=self.transport, trust_env=False, timeout=6) as client:
                    async with client.stream("POST", endpoint, json=payload,
                                             headers={"Accept": "application/json, text/event-stream"}) as response:
                        if response.status_code == 429:
                            seconds = response.headers.get("retry-after", "")
                            delay = max(900, int(seconds)) if seconds.isdigit() and len(seconds)<10 else 3600
                            raise Limited()
                        response.raise_for_status()
                        data = bytearray()
                        async for chunk in response.aiter_bytes():
                            data.extend(chunk)
                            if len(data) > 750000:
                                raise ValueError("Oversized search response")
                hits = unpack(provider, data.decode())
            except Limited:
                self.cooldowns[provider] = monotonic() + delay
                return [], "rate limited"
            except (httpx.HTTPError, ValueError, KeyError, AttributeError, TypeError, OSError):
                return [], "unavailable"
            if len(self.cache) >= 256:
                self.cache.pop(next(iter(self.cache)))
            self.cache[cache_key] = monotonic() + 600, hits
            return hits, "searched"
