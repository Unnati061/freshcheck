import asyncio
import ipaddress
import socket
import os
from protego import Protego
from time import monotonic

import httpx


class Unavailable(Exception):
    pass


class SkipCheck(Unavailable):
    """The input or policy must change before another request is useful."""


def parse(raw):
    try:
        url = httpx.URL(raw)
        if (url.scheme in ("https", "http") and url.host
                and url.port is None and not url.userinfo and "%" not in url.host
                and "\\" not in raw and not any(ord(c) <= 32 for c in raw)
                and not url.host.rstrip(".").endswith((".local", ".localhost", ".internal"))
                and url.host.rstrip(".") != "localhost"):
            return url.copy_with(fragment=None)
    except (ValueError, httpx.InvalidURL):
        pass
    raise Unavailable("Expected a public HTTP(S) URL without credentials or custom ports.")


def public(address):
    ip = ipaddress.ip_address(address)
    return (ip.is_global and not ip.is_multicast and not ip.is_reserved
            and not getattr(ip, "ipv4_mapped", None)
            and not getattr(ip, "sixtofour", None)
            and not getattr(ip, "teredo", None)
            and str(ip) != "168.63.129.16")


async def resolve(url):
    records = await asyncio.get_running_loop().getaddrinfo(
        url.raw_host.decode(), 443 if url.scheme == "https" else 80,
        type=socket.SOCK_STREAM)
    addresses = [r[4][0] for r in records]
    if not addresses or not all(map(public, addresses)):
        raise Unavailable("Unsafe destination blocked before connection.")
    return next((a for a in addresses if ":" not in a), addresses[0])


def allowed(name):
    return {item.strip().lower() for item in os.getenv(name, "").split(",") if item.strip()}


class Retriever:
    def __init__(self, transport=None, resolver=resolve, *, policies=True):
        self.transport = transport
        self.resolve = resolver
        self.cooldowns = {}
        self.policies = policies
        self.robots = {}
        self.browser_hosts = allowed("FRESHCHECK_BROWSER_HOSTS")
        self.source_hosts = allowed("FRESHCHECK_SOURCE_HOSTS") | self.browser_hosts
        if "FRESHCHECK_SOURCE_HOSTS" not in os.environ:
            self.source_hosts.add("unstop.com")
        self.lanes = [asyncio.Lock() for _ in range(64)]

    def check_host(self, url):
        from .adapters import ADAPTERS, source, listing
        name = source(str(url))
        if name == "Naukri" and not listing(str(url)):
            raise SkipCheck("Naukri requires a public job description link (/job-listings-…). Application actions are never requested.")
        if name == "Indeed" and url.host == "in.indeed.com" and url.path.startswith("/job/") and url.host not in self.source_hosts:
            raise SkipCheck("Indeed India restricts automated checks on /job/ links. Use the employer’s posting if available.")
        special = name in ADAPTERS or name == "Naukri"
        if self.policies and special and url.host not in self.source_hosts:
            raise SkipCheck("Source needs permission for automated checks.")
        return special or name == "Instahyre"

    async def permission(self, client, url, pinned, browser, special):
        if not self.policies or not (browser or special or url.host in self.browser_hosts):
            return
        origin = (url.scheme, url.host)
        expires, rules = self.robots.get(origin, (0, None))
        if expires > monotonic() and isinstance(rules, str):
            raise SkipCheck(rules)
        if expires <= monotonic():
            robots = pinned.copy_with(path="/robots.txt", query=None)
            code, text, _ = await self.request(client, robots, url.host, {"evidence": []})
            if code not in (200, 404, 410) or "<html" in text.lower():
                reason = f"Could not verify robots policy (HTTP {code}). Listing not requested."
                self.robots[origin] = monotonic()+300, reason
                raise SkipCheck(reason)
            rules = Protego.parse(text if code == 200 else "")
            self.robots[origin] = monotonic() + 600, rules
        agent = "JobFreshnessValidator"
        if not rules.can_fetch(str(url), agent) or rules.crawl_delay(agent) or rules.request_rate(agent):
            raise SkipCheck("Source robots policy prevents this check.")

    async def retrieve(self, url, trace, *, redirects=True, browser=False, accept=None):
        async with httpx.AsyncClient(transport=self.transport, trust_env=False,
                                     timeout=4, follow_redirects=False) as client:
            for hop in range(5):
                trace["final_url"] = str(url)
                special = self.check_host(url)
                host = url.raw_host.decode()
                async with self.lanes[hash(host) % len(self.lanes)]:
                    if self.cooldowns.get(host, 0) > monotonic():
                        raise Unavailable("Rate limit cooldown in effect.")
                    # Pin the validated address while preserving Host and TLS identity.
                    pinned = url.copy_with(host=await self.resolve(url))
                    await self.permission(client, url, pinned, browser, special)
                    if not hop and not browser and url.host == "unstop.com":
                        from .adapters import unstop_public_page
                        public_page = unstop_public_page(url)
                        if public_page != url:
                            pinned = public_page.copy_with(host=pinned.host)
                            await self.permission(client, public_page, pinned, browser, special)
                            url = public_page
                            trace["final_url"] = str(url)
                            trace["evidence"].append("Unstop public listing (AMP)")
                            redirects = False
                    code, body, location = await self.request(client, pinned, host, trace, accept)
                if code not in (301, 302, 303, 307, 308) or not location:
                    return code, body
                if not redirects:
                    raise Unavailable("Redirect not allowed for this check.")
                if hop == 4:
                    raise Unavailable("Redirect limit reached.")
                target = parse(str(url.join(location)))
                if url.scheme == "https" and target.scheme != "https":
                    raise Unavailable("Insecure redirect blocked.")
                url = target

    async def request(self, client, pinned, host, trace, accept=None):
        headers = {"Host": f"[{host}]" if ":" in host else host,
                   "User-Agent": "JobFreshnessValidator/1.0", "Accept-Encoding": "identity"}
        if accept:
            headers["Accept"] = accept
        for attempt in range(2):
            try:
                async with client.stream("GET", pinned, headers=headers,
                                         extensions={"sni_hostname": host}) as response:
                    code = response.status_code
                    trace["evidence"].append(f"HTTP {code}")
                    delay = response.headers.get("retry-after")
                    if code == 429 or (code == 503 and delay):
                        seconds = int(delay) if delay and delay.isdigit() and len(delay)<10 else 3600
                        self.cooldowns[host] = monotonic() + max(60, seconds)
                        raise Unavailable("Rate limited by the source.")
                    if code not in (502, 503, 504) or attempt:
                        data = bytearray()
                        if code in (200, 404, 406, 410):
                            trace["mime"] = response.headers.get("content-type", "").split(";")[0]
                            if response.headers.get("content-encoding", "identity") != "identity":
                                raise Unavailable("Unexpected compressed response.")
                            async for chunk in response.aiter_bytes():
                                data.extend(chunk)
                                if len(data) > 2_000_000:
                                    raise Unavailable("Page exceeds 2 MB.")
                        return code, data.decode(errors="replace"), response.headers.get("location")
            except (httpx.TimeoutException, httpx.ConnectError):
                if attempt:
                    raise
            await asyncio.sleep(.35)
