from types import SimpleNamespace

from sga.markdown_report import render_markdown
from sga.website_handoff import broken_link_changes, render_handoff


def test_zero_page_markdown_marks_broken_internal_links_not_assessed():
    audit = render_markdown(
        {
            "requested_url": "https://example.com/",
            "status": "failed",
            "report": {
                "full_site": True,
                "pages_collected": 0,
                "broken_link_changes": [],
            },
        }
    )
    assert "## Broken internal links\n\nNot Assessed." in audit
    assert (
        "No internal links to confirmed 404 or 410 destinations were found" not in audit
    )


def test_handoff_uses_successful_source_pages_and_observed_replacement():
    old = "https://example.com/services/mobile-app-development/"
    new = "https://example.com/services/mobile-application-development/"

    def page(url, status, links=(), canonical=None):
        return SimpleNamespace(
            final_url=url,
            http_status=status,
            internal_links=links,
            canonical_url=canonical,
        )

    def link(text, href):
        return SimpleNamespace(url=old, anchor_text=text, raw_destination=href)

    evidence = SimpleNamespace(
        failures=[],
        pages=[
            page("https://example.com/blogs/first/", 200, [link("Mobile apps", old)]),
            page(
                "https://example.com/blogs/second/",
                200,
                [
                    link("App development", "/services/mobile-app-development/"),
                    link("Development services", old),
                ],
            ),
            page(old, 404, [link("Skip to main content", "#main-content")]),
            page(new, 200, canonical=new),
        ],
    )
    changes = broken_link_changes(evidence)
    assert len(changes) == 1
    assert changes[0]["candidate"] == new
    assert len(changes[0]["links"]) == 3
    changes[0]["links"].append(changes[0]["links"][0])
    output = render_handoff(
        {
            "run_id": "test",
            "requested_url": "https://example.com/",
            "status": "completed",
            "report": {"broken_link_changes": changes},
        }
    )
    assert "Skip to main content" not in output
    assert "direct new href returns HTTP 200" in output
    assert "Development services" in output
    assert output.count("| Mobile apps |") == 1

    audit = render_markdown(
        {
            "run_id": "test",
            "requested_url": "https://example.com/",
            "status": "partial",
            "report": {
                "full_site": True,
                "broken_link_changes": changes,
                "technical": {
                    "findings": [
                        {
                            "rule_id": f"TECH_{i}",
                            "title": f"Technical finding {i:02}",
                            "affected_urls": [f"https://example.com/page/{i}"],
                        }
                        for i in range(35)
                    ]
                    + [
                        {
                            "rule_id": "META_ROBOTS_INDEX_CONFLICT",
                            "title": "Conflicting robots directives",
                            "status": "verified",
                            "priority": "high",
                            "confidence": 0.9,
                            "affected_urls": [new],
                            "evidence": [
                                {"source": "page.robots", "observed": "index, noindex"}
                            ],
                            "priority_justification": "Conflicting directives affect indexability.",
                            "recommendation": "Keep the intended directive.",
                            "acceptance_test": "Fetch the replacement and check that directives agree.",
                        }
                    ]
                },
                "onpage": {
                    "findings": [
                        {
                            "rule_id": "H1_MISSING",
                            "title": "Missing H1",
                            "status": "verified",
                            "priority": "medium",
                            "affected_urls": [new],
                            "evidence": [{"source": "page.h1_count", "observed": 0}],
                            "priority_justification": "A primary heading is absent.",
                            "recommendation": "Add a descriptive H1.",
                            "acceptance_test": "Fetch the replacement and confirm its primary heading.",
                        }
                    ]
                },
                "failures": [{"module": "backlinks", "reason": "Provider unavailable"}],
            },
        }
    )
    assert (
        "## Broken internal links" in audit
        and "direct new href returns HTTP 200" in audit
    )
    assert "## Coordinated page fixes" in audit
    assert "Specialist confidence 0.90" in audit
    assert "Provider unavailable" in audit
    assert "Technical finding 34" in audit.split("## Action register", 1)[1]
    assert "/page/34" in audit
    assert "Download Actions CSV" not in audit

    evidence.pages[-1].canonical_url = None
    assert broken_link_changes(evidence)[0]["candidate"] is None


def test_recheck_checks_direct_links_and_exact_redirect():
    import asyncio

    from sga.handoff_verification import (
        HandoffRecheck,
        verification_urls,
        verify_handoff,
    )

    old = "https://example.com/services/mobile-app/"
    target = "https://example.com/services/mobile-application/"
    source = "https://example.com/blog/"
    changes = [
        {
            "url": old,
            "candidate": target,
            "links": [
                {"source": source, "anchor": "Fixed"},
                {"source": source, "anchor": "Stale"},
            ],
        }
    ]
    saved = {"run_id": "baseline", "report": {"broken_link_changes": changes}}
    redirect = SimpleNamespace(status_code=301, source_url=old, destination_url=target)
    routed = SimpleNamespace(
        http_status=200, requested_url=old, final_url=target, redirects=[redirect]
    )
    blog = SimpleNamespace(
        http_status=200,
        requested_url=source,
        final_url=source,
        link_evidence_complete=True,
        internal_links=[
            SimpleNamespace(anchor_text="Fixed", url=target),
            SimpleNamespace(anchor_text="Stale", url=old),
        ],
    )
    pages = {old: routed, source: blog}

    async def crawl(payload, request):
        assert payload.fresh and payload.max_pages == 1
        page = pages.get(payload.url)
        return SimpleNamespace(pages=[page] if page else [])

    payload = HandoffRecheck(saved, verification_urls(changes))
    assert payload.urls == [old, source]
    report = asyncio.run(verify_handoff(payload, None, crawl))
    assert report.source_run_id == "baseline"
    assert report.status == "partial"
    assert [row["state"] for row in report.handoff_verification] == [
        "verified",
        "verified",
        "pending",
    ]
    redirect.status_code = 302
    del pages[source]
    report = asyncio.run(verify_handoff(payload, None, crawl))
    assert [row["state"] for row in report.handoff_verification] == [
        "pending",
        "unavailable",
        "unavailable",
    ]


def test_specialist_recheck_uses_regional_metadata_and_mobile_median():
    import asyncio

    from sga.handoff_verification import HandoffRecheck, verify_handoff

    home = "https://example.com/"
    generic = home + "services/api-development/"
    regional = home + "services/api-development-in-dubai/"
    saved = {
        "run_id": "baseline",
        "requested_url": home,
        "report": {
            "source_status": {
                "performance": {"source": "Local Lighthouse mobile measurement"}
            }
        },
    }
    payload = HandoffRecheck(
        saved, [generic, regional], {"tbt": 993, "lcp": 3694}, [(generic, regional)]
    )
    samples = iter([(700, 4000), (800, 3800), (1200, 3900)])

    async def crawl(args, request):
        assert args.fresh
        label = (
            "API development in Dubai" if args.url == regional else "API development"
        )
        page = SimpleNamespace(
            requested_url=args.url,
            final_url=args.url,
            http_status=200,
            page_title=label,
            meta_description=label + " services",
            heading_elements=[SimpleNamespace(tag="h1", text=label)],
        )
        return SimpleNamespace(pages=[page])

    async def measure(url, request):
        assert url == home
        return SimpleNamespace(
            audited_urls=[url],
            metrics=[
                SimpleNamespace(
                    model_dump=lambda name=name, value=value: {
                        "metric_name": name,
                        "value": value,
                        "measurement_type": "lab",
                        "device_strategy": "mobile",
                        "scope": "page",
                    }
                )
                for name, value in zip(("tbt", "lcp"), next(samples), strict=True)
            ],
        )

    result = asyncio.run(verify_handoff(payload, None, crawl, measure))
    assert [row["state"] for row in result.handoff_verification] == [
        "verified",
        "pending",
        "verified",
    ]
    assert "new median 800 ms" in result.handoff_verification[0]["detail"]
