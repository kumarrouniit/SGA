"""Evidence-backed change requests for a website maintainer."""

from collections import defaultdict
from urllib.parse import urldefrag, urlsplit

from sga.markdown_report import prose
from sga.report_summary import summarize


def _route_key(url):
    parts = urlsplit(url)
    # Recognize common slug variants without matching different hosts or sections.
    path = "/".join(
        "-".join(
            "application" if word == "app" else word for word in segment.split("-")
        )
        for segment in parts.path.rstrip("/").split("/")
    )
    return parts.scheme, parts.netloc, path, parts.query


def broken_link_changes(evidence):
    return internal_link_check(evidence)[0]


def internal_link_check(evidence):
    responses = defaultdict(list)
    candidates = defaultdict(set)
    sources = []
    for index, page in enumerate(evidence.pages):
        final = urldefrag(str(page.final_url))[0]
        requested = urldefrag(str(getattr(page, "requested_url", None) or final))[0]
        response = (page.http_status, final, f"crawl.pages[{index}]", None)
        for url in dict.fromkeys((requested, final)):
            responses[url].append(response)
        if 200 <= page.http_status < 300:
            sources.append((index, page))
        if page.http_status == 200 and str(page.canonical_url) == final:
            candidates[_route_key(final)].add(final)
    for index, failure in enumerate(evidence.failures):
        if failure.code == "sitemap_unavailable":
            continue
        target = urldefrag(str(failure.url))[0]
        final = getattr(failure, "final_url", None)
        response = (
            failure.http_status,
            str(final) if final else None,
            f"crawl.failures[{index}]",
            failure.code,
        )
        responses[target].append(response)

    by_target = defaultdict(dict)
    for page_index, page in sources:
        source = str(page.final_url)
        for link_index, link in enumerate(page.internal_links):
            target = urldefrag(str(link.url))[0]
            href = link.raw_destination or str(link.url)
            by_target[target].setdefault(
                (source, link.anchor_text, href),
                {
                    "source": source,
                    "anchor": link.anchor_text,
                    "href": href,
                    "crawl_ref": f"crawl.pages[{page_index}].internal_links[{link_index}]",
                },
            )

    changes = []
    findings = []
    counts = {"working": 0, "confirmed_broken": 0, "unresolved": 0}
    for target, links in sorted(by_target.items()):
        observed = responses[target]
        outcomes = {(status, final or target) for status, final, _, _ in observed}
        status, final, ref, code = observed[0] if observed else (None, None, None, None)
        if len(outcomes) > 1:
            status = final = ref = None
            code = "conflicting_responses"
        if status is not None and 200 <= status < 300:
            counts["working"] += 1
            continue
        confirmed = status in (404, 410) and code in (
            None,
            "http_error",
            "unsupported_content_type",
        )
        outcome = "confirmed_broken" if confirmed else "unresolved"
        counts[outcome] += 1
        matches = {
            url
            for url in candidates[_route_key(target)] - {target}
            if all(row[:2] == (200, url) for row in responses[url])
        }
        candidate = next(iter(matches)) if confirmed and len(matches) == 1 else None
        if confirmed:
            changes.append(
                {
                    "url": target,
                    "status": status,
                    "final_url": final or target,
                    "target_crawl_ref": ref,
                    "links": list(links.values()),
                    "candidate": candidate,
                    "candidate_crawl_ref": responses[candidate][0][2]
                    if candidate
                    else None,
                }
            )
            reason = "The source HTML contains the link and the crawl recorded a final HTTP 404 or 410 for the linked destination."
            fix = (
                f"Confirm {candidate} serves the same purpose, then update the source hyperlink to point there directly. Remove the hyperlink if the replacement is unsuitable."
                if candidate
                else "Remove the broken hyperlink from this source page. Keep its text where useful."
            )
            verification = (
                f"Reinspect the source HTML. Confirm the old href is gone and, if replaced, the link points directly to {candidate} and that URL returns HTTP 200."
                if candidate
                else "Reinspect the source HTML and confirm the broken href is absent."
            )
        else:
            reason = "The target did not have a conclusive missing-page response."
            fix = None
            verification = "Recheck the exact target and its redirect chain. Record the final URL and HTTP status before changing the source link."
        for link in links.values():
            target_value = {
                "linked_target": target,
                "final_url": final,
                "http_status": status,
                "outcome": code or ("response_observed" if observed else "not_checked"),
            }
            if code == "conflicting_responses":
                target_value["responses"] = [
                    {
                        "status": row[0],
                        "final_url": row[1],
                        "crawl_ref": row[2],
                        "outcome": row[3],
                    }
                    for row in observed
                ]
            citations = [
                {
                    "source": link["crawl_ref"],
                    "observed": {"href": link["href"], "anchor": link["anchor"]},
                },
                {
                    "source": ref or "Crawl destination coverage",
                    "observed": target_value,
                },
            ]
            if candidate:
                citations.append(
                    {
                        "source": responses[candidate][0][2],
                        "observed": {
                            "replacement_url": candidate,
                            "http_status": 200,
                            "canonical_url": candidate,
                        },
                    }
                )
            findings.append(
                {
                    "rule_id": "LINK_CONFIRMED_BROKEN_TARGET"
                    if confirmed
                    else "LINK_TARGET_REVIEW",
                    "title": "Confirmed broken internal link"
                    if confirmed
                    else "Internal link target needs verification",
                    "status": "verified" if confirmed else "unverified",
                    "priority": "medium" if confirmed else "low",
                    "affected_url": link["source"],
                    "evidence": citations,
                    "priority_justification": (
                        "An observed internal link leads to a confirmed missing page."
                        if confirmed
                        else "The observed link needs a destination recheck."
                    ),
                    "rationale": reason,
                    "recommendation": fix,
                    "acceptance_test": verification,
                }
            )
    return (
        changes,
        findings,
        {"source_pages": len({str(page.final_url) for _, page in sources}), **counts},
    )


def mobile_lab_metrics(metrics):
    return {
        metric["metric_name"]: metric["value"]
        for metric in metrics
        if metric.get("measurement_type") == "lab"
        and metric.get("device_strategy") == "mobile"
        and metric.get("scope") == "page"
        and isinstance(metric.get("value"), (int, float))
    }


def specialist_checks(digest):
    metrics = mobile_lab_metrics(digest["performance_metrics"])
    baselines = {
        name: metrics[name]
        for name, limit in (("tbt", 600), ("lcp", 2500))
        if metrics.get(name, 0) > limit
    }
    pairs = set()
    for action in digest["actions"]:
        urls = action["affected_urls"]
        if (
            action["module"] != "research"
            or action["title"] != "shared_keyword_overlap"
            or len(urls) != 2
        ):
            continue
        for generic, regional in (urls, urls[::-1]):
            prefix = generic.rstrip("/") + "-in-"
            if urlsplit(generic).path.startswith("/services/") and regional.startswith(
                prefix
            ):
                pairs.add((generic, regional))
    return baselines, sorted(pairs)[:5]


def _specialist_fixes(digest, url):
    rows = []
    metrics, pairs = specialist_checks(digest)
    if "tbt" in metrics:
        rows.extend(
            [
                "### Performance · Review Only · Mobile main-thread blocking",
                f"- Page · {prose(url)}",
                f"- Baseline · Lighthouse mobile Total Blocking Time {metrics['tbt']:.0f} ms.",
                "- Verify next · Identify the script and task responsible for blocking in the trace. Check whether the work is needed during initial load before choosing a change.",
                "- Acceptance check · Repeat the same Lighthouse mobile test and confirm median blocking time improves while navigation and enquiry forms still work.",
                "",
            ]
        )
    if "lcp" in metrics:
        rows.extend(
            [
                "### Performance · Review Only · Mobile Largest Contentful Paint",
                f"- Page · {prose(url)}",
                f"- Baseline · Lighthouse mobile LCP {metrics['lcp'] / 1000:.2f} s.",
                "- Verify next · Identify the LCP element and timing breakdown in the trace. Check which phase accounts for the delay before choosing a change.",
                "- Acceptance check · Repeat the same mobile lab test and confirm median LCP improves.",
                "",
            ]
        )
    if pairs:
        rows.extend(
            [
                "### Keyword research · Review Only · General and regional service pages",
                "- Evidence · The saved research found shared keyword topics for these page pairs. Search demand and ranking impact require separate validation.",
                *[
                    f"- {prose(generic)} and {prose(regional)}"
                    for generic, regional in pairs
                ],
                "- Verify next · Compare intended audiences and query-to-page impressions by market. Check whether the pages serve distinct needs before proposing edits.",
                "- Acceptance check · Verify that each page has distinct metadata and clear intent. Use Search Console query-to-page data before making consolidation decisions.",
                "",
            ]
        )
    if rows:
        return ["", "## Next priorities after broken links", "", *rows]
    return rows


def implementation_checks(report, digest, url):
    rows = [
        "",
        "## Broken internal links",
        "",
    ]
    changes = report.get("broken_link_changes")
    coverage = report.get("internal_link_check")
    if report.get("pages_collected") == 0:
        rows.append("Not Assessed. The crawl collected no page data.")
    elif coverage and not coverage["source_pages"]:
        rows.append(
            "Not Assessed. The crawl collected no successful source pages for link assessment."
        )
    elif changes is None:
        rows.append(
            "This audit predates source-link collection for handoffs. Run a fresh full website audit for link-by-link instructions."
        )
    elif not changes:
        rows.append(
            "No internal links to confirmed 404 or 410 destinations were found in the collected link evidence."
        )
    if coverage and coverage["source_pages"]:
        rows.append(
            f"Distinct linked targets across {coverage['source_pages']} audited source pages · "
            f"{coverage['working']} working, {coverage['confirmed_broken']} confirmed broken, "
            f"{coverage['unresolved']} unresolved (Review Only)."
        )
        if coverage["unresolved"] and (report.get("links") or report.get("technical")):
            rows.append(
                "See the [evidence appendix](#action-register) for unresolved internal link targets and what to recheck."
            )
    for change in changes or []:
        rows.extend(["", f"### HTTP {change['status']} · {prose(change['url'])}", ""])
        candidate = change["candidate"]
        if change.get("target_crawl_ref"):
            rows.extend(
                [
                    f"Final URL · {prose(change['final_url'])}",
                    f"Target crawl evidence · {prose(change['target_crawl_ref'])}",
                ]
            )
            if candidate:
                rows.extend(
                    [
                        f"HTTP 200 replacement candidate · {prose(candidate)}",
                        f"Replacement crawl evidence · {prose(change['candidate_crawl_ref'])}",
                        "Confirm the replacement serves the same purpose. Update the listed source links directly to it if suitable. Otherwise remove the broken hyperlinks and keep useful link text.",
                        "Acceptance check · Reinspect each source page and confirm the old href is absent. If replaced, verify the direct new href returns HTTP 200.",
                    ]
                )
            else:
                rows.extend(
                    [
                        "Remove the broken hyperlinks from the listed source pages. Keep their text where useful.",
                        "Acceptance check · Reinspect each source page and confirm the broken href is absent.",
                    ]
                )
            rows.extend(
                [
                    "",
                    "| Source page | Link text | Current href | Source crawl evidence |",
                    "| --- | --- | --- | --- |",
                ]
            )
            for link in {
                (item["source"], item["anchor"], item["href"]): item
                for item in change["links"]
            }.values():
                rows.append(
                    f"| {prose(link['source'])} | {prose(link['anchor'] or '(no text)')} | {prose(link['href'])} | {prose(link['crawl_ref'])} |"
                )
            continue
        if candidate:
            rows.extend(
                [
                    f"Candidate replacement · {prose(candidate)}",
                    "SGA observed a closely matching URL with HTTP 200 and a self-referencing canonical. Confirm the page serves the same intent. If it does, update the links below directly and add an exact-path server-side 301 from the broken URL.",
                    "Acceptance check · The links point directly to the replacement. The old URL returns 301 and reaches the replacement in one hop with final HTTP 200.",
                ]
            )
        else:
            rows.extend(
                [
                    "Confirm the intended content. Restore the URL if the page should exist, or update the links and add a 301 if there is an equivalent replacement.",
                    "Acceptance check · Verify each edited link reaches the intended page with HTTP 200. If redirected, verify one hop from the old URL.",
                ]
            )
        rows.extend(
            ["", "| Source page | Link text | Current href |", "| --- | --- | --- |"]
        )
        # Redirect aliases can lead to multiple crawl records for the same page.
        for source, anchor, href in dict.fromkeys(
            (link["source"], link["anchor"], link["href"]) for link in change["links"]
        ):
            rows.append(
                f"| {prose(source)} | {prose(anchor or '(no text)')} | {prose(href)} |"
            )

    rows.extend(_specialist_fixes(digest, url))
    return rows


def render_handoff(run):
    report = run["report"]
    digest = summarize(report)
    rows = [
        "# Website change request",
        "",
        f"Website · {prose(run['requested_url'])}",
        f"Audit · {prose(run['run_id'])} · {prose(run['status'])}",
        f"Collected responses · {digest['pages_collected']}",
        "",
        "Use the saved observations below to implement and verify changes on the website.",
        *implementation_checks(report, digest, run["requested_url"]),
    ]
    rows.extend(["", "## Other prioritized audit actions", ""])
    actions = digest["actions"][:25]
    if not actions:
        rows.append("No prioritized actions were available in the saved evidence.")
    for i, action in enumerate(actions, 1):
        rows.extend(
            [
                f"### {i}. {prose(action['title'])}",
                "",
                f"{prose(action['priority'])} · {prose(action['evidence_label'])} · {action['affected_url_count']} affected URLs",
                "",
            ]
        )
        rows.extend(f"- {prose(url)}" for url in action["affected_urls"][:5])
        for key, label in (
            ("recommendation", "Change or review"),
            ("acceptance_check", "Acceptance check"),
        ):
            if action.get(key):
                rows.append(f"- **{label}** · {prose(action[key])}")
        rows.append("")
    rows.extend(
        [
            "This section lists up to 25 actions and five example URLs per action. Use the audit report for the remaining findings.",
            "",
            "## Coverage limits",
            "",
            "Identical source, anchor and href combinations are listed once. Update every matching occurrence. Link instructions reflect collected HTML and observed destination responses. Crawl limits and unavailable checks can leave gaps.",
        ]
    )
    rows.extend(f"- {prose(item)}" for item in report.get("limitations", []))
    rows.extend(
        f"- {prose(item.get('module', 'Check'))} · {prose(item.get('message') or item.get('reason') or 'Unavailable')}"
        for item in report.get("failures", [])
    )
    return "\n".join(rows) + "\n"
