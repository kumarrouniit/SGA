import asyncio

import httpx
import pytest

from sga.config import Settings
from sga.crawler.errors import UrlRejected
from sga.crawler.schemas import CrawlRequest
from sga.crawler.service import WebsiteCrawler
from sga.crawler.urls import canonicalize_url, crawl_scope
from sga.markdown_report import render_markdown


def test_scope_resets_and_rejects_other_property():
    with crawl_scope("https://playtambola.live/"):
        assert canonicalize_url("https://playtambola.live/a#b").endswith("/a")
        with pytest.raises(UrlRejected):
            canonicalize_url("https://guavatrees.com/")
    assert canonicalize_url("https://guavatrees.com/")


def test_tambola_redirect_cannot_fetch_other_property():
    fetched = []

    async def resolve(host):
        assert host == "playtambola.live"
        return ["8.8.8.8"]

    def respond(request):
        fetched.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nAllow: /",
                headers={"content-type": "text/plain"},
            )
        return httpx.Response(302, headers={"location": "https://guavatrees.com/"})

    crawler = WebsiteCrawler(
        Settings(_env_file=None),
        resolver=resolve,
        transport=httpx.MockTransport(respond),
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url="https://playtambola.live/")))
    assert result.failures
    assert all("playtambola.live" in url for url in fetched)


def test_markdown_preserves_full_report_and_contains_untrusted_markup():
    report = {
        "status": "completed",
        "technical": {"findings": ["```\n<script>bad</script>"]},
        "research": {"candidates": [1, 2]},
    }
    output = render_markdown({"run_id": "abc", "report": report}, include_evidence=True)
    assert "# SGA SEO audit report" in output
    assert "## Technical" in output and "## Research" in output
    assert "````json" in output
    assert "<script>bad</script>" in output


def test_content_signal_preserves_disallow():
    from urllib.robotparser import RobotFileParser

    from sga.crawler.service import _validate_robots_content

    text = "User-agent: *\nContent-Signal: search=yes, ai-train=no\nDisallow: /private\nAllow: /\n"
    _validate_robots_content(text)
    parser = RobotFileParser()
    parser.parse(text.splitlines())
    assert not parser.can_fetch("SGA", "https://playtambola.live/private")
    assert parser.can_fetch("SGA", "https://playtambola.live/public")
