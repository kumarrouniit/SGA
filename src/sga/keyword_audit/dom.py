"""Optional offline inline-script renderer. No navigation to the origin."""

import asyncio
import hashlib

from selectolax.lexbor import LexborHTMLParser

from sga.keyword_audit.landing import extract_primary


async def offline_dom(body):
    from playwright.async_api import async_playwright

    async with async_playwright() as driver:
        browser = await driver.chromium.launch(
            chromium_sandbox=True,
            args=[
                "--disable-background-networking",
                "--disable-sync",
                "--disable-extensions",
            ],
        )
        try:
            context = await browser.new_context(
                offline=True, service_workers="block", accept_downloads=False
            )
            await context.route("**/*", lambda route: route.abort())
            page = await context.new_page()
            await page.set_content(
                """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; frame-src 'self' about:; script-src 'unsafe-inline'; form-action 'none'; base-uri 'none'"><iframe sandbox="allow-scripts"></iframe>"""
            )
            await page.evaluate(
                "(s)=>{document.querySelector('iframe').srcdoc=s}",
                body.decode("utf-8", "replace"),
            )
            await page.wait_for_timeout(500)
            frame = page.frames[1]
            if frame.url != "about:srcdoc":
                return None
            return await frame.evaluate(
                """()=>{for(const e of document.querySelectorAll('[hidden],[aria-hidden=true],script,style,template,noscript'))e.remove();return document.documentElement.outerHTML.slice(0,1000001)}"""
            )
        finally:
            await browser.close()


async def supplement(page, body, *, settings=None):
    old = page.primary_content
    if (
        page.http_status != 200
        or not old
        or "restricted" in old.limits
        or "possible JS shell" not in old.limits
    ):
        return
    try:
        async with asyncio.timeout(8):
            html = await offline_dom(body)
        if not html or len(html) > 1000000:
            raise ValueError
        doc = LexborHTMLParser(html)
        main = doc.css_first("main,article,[role=main]") or doc.body
        primary = extract_primary(
            main.html, document=doc, method="offline_dom", settings=settings
        )
        if not primary.sections or "restricted" in primary.limits:
            raise ValueError
        primary.dom_sha256 = hashlib.sha256(html.encode()).hexdigest()
        primary.limits.append("offline render, remote resources blocked")
        primary.incomplete = True
        page.primary_content = primary
    except Exception:  # noqa: BLE001 - isolate optional browser driver failures, never log page data
        old.limits.append("offline rendering unavailable or inconclusive")
