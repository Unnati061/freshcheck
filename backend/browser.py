"""Render an authorized public page. Chromium never fetches arbitrary URLs directly."""
import asyncio
import os

from playwright.async_api import async_playwright, Error

from .network import parse, Unavailable


async def render(network, target, initial, trace):
    url = parse(target)
    if url.scheme != "https" or url.host not in network.browser_hosts:
        raise Unavailable("Browser access not enabled for this host.")
    budget = 18
    blocked = []
    status = None

    async def route_request(route, request):
        nonlocal status, budget
        try:
            asset = parse(request.url)
            kind = request.resource_type
            if (asset.host != url.host or asset.scheme != url.scheme or request.method != "GET"
                    or kind not in ("document", "script", "stylesheet", "fetch", "xhr")
                    or (kind == "document" and (asset != url or status is not None))
                    or budget <= 0 or blocked):
                return await route.abort()
            budget -= 1
            if kind == "document" and initial is not None:
                code, content, mime = 200, initial, "text/html"
            else:
                detail = trace if kind == "document" else {"evidence": []}
                code, content = await network.retrieve(
                    asset, detail, browser=True, redirects=False,
                    accept=request.headers.get("accept", "*/*"))
                mime = detail.get("mime") or ("text/html" if kind == "document" else "text/plain")
            if kind == "document":
                status = code
            if code in (401, 403, 407, 429, 451):
                blocked.append("Browser access restricted.")
            if code != 200:
                content = ""
            await route.fulfill(status=code, body=content, content_type=mime)
        except Exception as exc:
            blocked.append(str(exc) if isinstance(exc, Unavailable) else "Browser resource failed.")
            await route.abort()

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                channel=os.getenv("FRESHCHECK_CHANNEL") or None, headless=True,
                chromium_sandbox=True, proxy={"server": "http://127.0.0.1:1"},
                args=["--proxy-bypass-list=<-loopback>", "--disable-background-networking"])
            try:
                context = await browser.new_context(service_workers="block", accept_downloads=False,
                                                    user_agent="JobFreshnessValidator/1.0")
                await context.route("**/*", route_request)
                await context.route_web_socket("**/*", lambda ws: ws.close())
                page = await context.new_page()
                await page.goto(target, wait_until="domcontentloaded", timeout=8000)
                if status != 200 or blocked:
                    raise Unavailable(blocked[0] if blocked else f"Browser returned HTTP {status}.")
                # Allow deferred application state to settle before reading visible DOM.
                await page.wait_for_load_state("networkidle", timeout=4000)
                await asyncio.sleep(.35)
                if blocked or page.url.split("#")[0] != target:
                    raise Unavailable(blocked[0] if blocked else "Browser navigation changed the listing.")
                html = await page.evaluate("""() => {
                    const copy = document.documentElement.cloneNode(true);
                    const nodes = copy.querySelectorAll('*');
                    document.querySelectorAll('*').forEach((el, i) => {
                        const style = getComputedStyle(el);
                        if (el.closest('head') || el.matches('script[type="application/ld+json"]')) return;
                        if (style.display === 'none' || style.visibility === 'hidden' ||
                            style.opacity === '0' || el.matches('script,style,template')) nodes[i].remove();
                        else if (el.matches(':disabled')) nodes[i].setAttribute('disabled','');
                    });
                    return copy.outerHTML;
                }""")
                if len(html) > 2_000_000:
                    raise Unavailable("Rendered page too large.")
                return html
            finally:
                await browser.close()
    except Error as exc:
        raise Unavailable("Playwright could not load the page. Check browser setup or timeout.") from exc
