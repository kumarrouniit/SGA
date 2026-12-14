"""Portable Markdown exports, retaining every field of the saved audit."""

import html
import json
import re
from collections import Counter, defaultdict
from datetime import datetime

from sga.crawler.schemas import ROBOTS_TIMEOUT_MESSAGE
from sga.keyword_audit.strategy_report import keyword_section
from sga.report_summary import MODULES, summarize
from sga.search_markets import MARKET_NAMES


def fenced(value):
    text = json.dumps(value, ensure_ascii=False, indent=2)
    longest = max((len(m[0]) for m in re.finditer(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}json\n{text}\n{fence}\n"


def prose(value):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = html.escape(text).replace("\n", " ")
    return re.sub(r"([\\`*_{}\[\]()#+.!|>~-])", r"\\\1", text)


def _page_work(actions):
    by_url = defaultdict(list)
    for action in actions:
        if (
            action["ready_urls"]
            and action["priority"] in {"critical", "high", "medium"}
            and len(action["affected_urls"]) <= 10
        ):
            for detail in action["finding_details"]:
                if detail["ready"]:
                    for url in detail["urls"]:
                        by_url[url].append(dict(action, supported_detail=detail))

    pages = [
        (url, issues)
        for url, issues in by_url.items()
        if len({issue["module"] for issue in issues}) > 1
    ]
    if not pages:
        return []
    rows = [
        "",
        "## Coordinated page fixes",
        "",
        "Review these findings together before editing each page. Check crawl and indexing intent first, then page edits, then links. Keep intentional exclusions and use the action IDs for the supporting evidence.",
    ]
    order = {
        "technical": 0,
        "onpage": 1,
        "content": 1,
        "keywords": 1,
        "structured": 2,
        "links": 3,
    }
    for url, issues in pages[:10]:
        rows.extend(["", f"### {prose(url)}", ""])
        for issue in sorted(issues, key=lambda item: order.get(item["module"], 4))[:6]:
            rows.extend(
                [
                    f"- {issue['action_id']} · {prose(issue['title'])} · {prose(issue['evidence_label'])}",
                    f"  - Fix · {prose(issue['supported_detail']['fix'])}",
                    f"  - Verify · {prose(issue['supported_detail']['verification'])}",
                ]
            )
    return rows


def _confidence(action):
    count = action["confidence_scores"]
    if not count:
        return "Confidence score unavailable"
    low, high = action["confidence_min"], action["confidence_max"]
    value = f"{low:.2f}" if low == high else f"{low:.2f}–{high:.2f}"
    return f"Specialist confidence {value} ({count}/{action['occurrences']} observations scored)"


def _action_register(actions):
    rows = ["", "## Action register", ""]
    for module, name in MODULES.items():
        entries = [action for action in actions if action["module"] == module]
        if not entries:
            continue
        rows.extend([f"### {prose(name)}", ""])
        for action in entries:
            rows.extend(
                [
                    f'<a id="{action["action_id"].lower()}"></a>',
                    f"#### {prose(action['title'])}",
                    "",
                    f"**{action['implementation_status']}** · {prose(action['priority'])} · {action['evidence_label']} · {action['action_id']}",
                    f"- {_confidence(action)}",
                    f"- Priority reason: {prose(action.get('priority_reason', 'Ordered by recorded severity and evidence coverage.'))}",
                ]
            )
            for detail in action["finding_details"]:
                urls = ", ".join(map(prose, detail["urls"])) or "URL unavailable"
                status = "Ready to Implement" if detail["ready"] else "Review Only"
                rows.append(f"- **{status}** · {urls}")
                for source, observed in detail["evidence"]:
                    rows.append(
                        f"  - Evidence · {prose(source or 'Source unavailable')} · {prose(observed)}"
                    )
                if detail["reason"]:
                    rows.append(f"  - Why flagged: {prose(detail['reason'])}")
                if (
                    detail["priority_reason"]
                    and detail["priority_reason"] != detail["reason"]
                ):
                    rows.append(
                        f"  - Finding priority reason: {prose(detail['priority_reason'])}"
                    )
                if detail["ready"]:
                    rows.append(f"  - Fix: {prose(detail['fix'])}")
                if detail["verification"]:
                    rows.append(f"  - Verify: {prose(detail['verification'])}")
                if not detail["ready"]:
                    rows.append(
                        f"  - **Review Only:** {prose(detail['review_reason'])}"
                    )
            rows.append("")
    return rows


def _prioritized_actions(actions):
    ready = [action for action in actions if action["ready_urls"]]
    review = [
        action
        for action in actions
        if any(not detail["ready"] for detail in action["finding_details"])
    ]
    rows = ["## Prioritized action plan", ""]
    if actions:
        rows.extend(
            [
                (
                    f"{sum(len(action['ready_urls']) for action in ready)} URL findings ready to implement · "
                    f"{sum(len(action['review_urls']) for action in review)} URL findings need review. "
                    "The same URL can appear in more than one action."
                ),
                "",
                "[Full evidence appendix](#action-register)",
                "",
            ]
        )
    rows.extend(["### Ready to implement", ""])
    if not ready:
        review_counts = Counter(action["evidence_label"] for action in review)
        rows.extend(
            [
                "No ready-to-implement fixes were identified in this run.",
                "A fix needs a confirmed issue, a source and exact observation for that URL, a reason the observation supports the change, and a concrete fix and verification step. See the reviews and appendix for the evidence still needed.",
                "",
            ]
        )
        if review_counts:
            labels = {
                "confirmed_issue": "confirmed issue with incomplete implementation evidence",
                "advisory": "advisory",
                "hypothesis": "hypothesis",
                "not_assessed": "not assessed",
            }
            rows.extend(
                [
                    "Review groups by evidence class · "
                    + ", ".join(
                        f"{count} {labels[label]}"
                        for label, count in review_counts.items()
                    )
                    + ".",
                    "",
                ]
            )
    for action in ready[:5]:
        rows.extend(_action_preview(action, ready=True))
    if len(ready) > 5:
        rows.extend(
            [
                f"Showing 5 of {len(ready)} groups with supported fixes. See the appendix for the rest.",
                "",
            ]
        )
    rows.extend(["### Priority manual reviews", ""])
    if not review:
        rows.extend(["No manual reviews were recorded.", ""])
    for action in review[:5]:
        rows.extend(_action_preview(action, ready=False))
    if len(review) > 5:
        rows.extend(
            [
                f"Showing 5 of {len(review)} groups needing review. See the appendix for the rest.",
                "",
            ]
        )
    return rows


def _action_preview(action, *, ready):
    title = prose(action["title"])
    anchor = action["action_id"].lower()
    rows = [
        f"- **[{title}](#{anchor})** · {prose(action['priority'])}",
        f"  - Priority reason: {prose(action.get('priority_reason', 'Ordered by recorded severity and evidence coverage.'))}",
    ]
    matching = [
        detail for detail in action["finding_details"] if detail["ready"] == ready
    ]
    for detail in matching[:2]:
        urls = ", ".join(map(prose, detail["urls"][:5])) or "URL unavailable"
        if len(detail["urls"]) > 5:
            urls += f" and {len(detail['urls']) - 5} more in the appendix"
        rows.append(
            f"  - {'Implementation scope' if ready else 'Review Only'} · {urls}"
        )
        if ready:
            rows.append(f"    - Fix: {prose(detail['fix'])}")
        else:
            rows.append(f"    - Verify next: {prose(detail['review_reason'])}")
            if detail["reason"]:
                rows.append(f"    - Why flagged: {prose(detail['reason'])}")
        if detail["verification"]:
            rows.append(f"    - Verification: {prose(detail['verification'])}")
    if len(matching) > 2:
        rows.append("  - More URL evidence in the appendix.")
    rows.append("")
    return rows


def _indexability_sections(report):
    check = report.get("canonical_indexability")
    live = report.get("search_console_inspection") or {}
    if check is None and not report.get("url_inspection_evidence") and not live:
        return []
    rows = ["", "## Canonical and indexability crawl observations", ""]
    if check and check["pages_checked"]:
        counts = check["counts"]
        rows.extend(
            [
                f"Successful source pages checked: {check['pages_checked']}. Healthy self-canonical observations: {counts.get('healthy_self_canonical', 0)}.",
                "The crawl records site declarations and fetched responses. See the [evidence appendix](#action-register) for affected URLs.",
            ]
        )
        intentional = {
            "intentional_noindex": "Approved noindex",
            "intentional_noindex_target": "Approved noindex on the canonical target",
            "intentional_cross_domain": "Approved cross-domain canonical",
        }
        for observation in check["observations"]:
            for condition in observation["conditions"]:
                if condition == "approved_canonical_verified":
                    target = observation["targets"][0]
                    rows.append(
                        f"- Approved canonical verified · {prose(observation['declaring_url'])} → "
                        f"{prose(target['final_url'])} · HTTP 200 · No applicable noindex observed · "
                        f"{prose(observation['crawl_ref'])} and {prose(target['crawl_ref'])}"
                    )
                elif condition in intentional:
                    rows.append(
                        f"- {intentional[condition]} · {prose(observation['declaring_url'])} · {prose(observation['crawl_ref'])}"
                        f" · Intent evidence {prose(observation['intent']['evidence_reference'])}"
                    )
                    if condition == "intentional_cross_domain":
                        rows[-1] += " · Destination outside the recorded crawl."
    else:
        rows.append(
            "Not Assessed. No successful source pages were available to the check."
        )
    rows.extend(["", "## Google Search Console URL Inspection", ""])
    inspections = report.get("url_inspection_evidence") or []
    if not inspections and not live:
        rows.append("Not Assessed. This run received no URL Inspection evidence.")
    elif inspections:
        rows.append(
            "Supplied URL Inspection observations, as of the recorded inspection times."
        )
    for item in inspections:
        rows.append(
            f"- {prose(item['page_url'])} · {prose(item['inspected_at'])} · "
            f"Google verdict {prose(item['verdict'])} · {prose(item['coverage_state'])} · "
            f"Evidence {prose(item['evidence_reference'])}"
        )
    if live.get("reason"):
        rows.append(f"Not Assessed · {prose(live['reason'])}")
    observations = {
        item["declaring_url"]: item for item in (check or {}).get("observations", [])
    }
    for item in live.get("rows", []):
        rows.extend(["", f"### {prose(item['url'])}", ""])
        rows.append(
            f"- Search Console property · {prose(item.get('property') or 'Unavailable')}"
        )
        if item.get("inspected_at"):
            rows.append(f"- Inspection request time · {prose(item['inspected_at'])}")
        if item.get("evidence_reference"):
            rows.append(f"- Inspection evidence · {prose(item['evidence_reference'])}")
        if item["status"] == "observed":
            rows.append(f"- Google verdict · {prose(item['verdict'])}")
        else:
            rows.append(
                f"- Google indexing status · **Not Assessed** · {prose(item['reason'])}"
            )
            if item.get("verdict"):
                rows.append(f"- Returned verdict · {prose(item['verdict'])}")
        if any(item.get(key) for key in ("inspected_at", "verdict", "coverage_state")):
            for key, title in (
                ("coverage_state", "Google coverage state"),
                ("last_crawl_time", "Google last crawl"),
                ("user_canonical", "User-declared canonical in Google’s snapshot"),
                ("google_canonical", "Google-selected canonical"),
            ):
                rows.append(f"- {title} · {prose(item.get(key) or 'Not returned')}")
        if (
            item.get("user_canonical")
            and item.get("google_canonical")
            and item["user_canonical"] != item["google_canonical"]
        ):
            rows.append(
                "- In Google’s snapshot, the selected canonical differs from the user-declared canonical."
            )
        observation = observations.get(item["url"])
        if observation:
            canonicals = list(
                dict.fromkeys(
                    row["resolved_target"]
                    for row in observation["canonical_declarations"]
                    if row["resolved_target"]
                )
            )
            rows.append(
                f"- SGA crawl · {prose(observation.get('crawled_at') or 'Page fetch time unavailable')} · "
                f"{prose(observation['crawl_ref'])} · Declared canonical {prose(', '.join(canonicals) or 'None observed')}"
            )
            declarations = observation["canonical_declarations"]
            if declarations:
                rows.extend(
                    f"  - Captured declaration · {prose(entry['source'])} · {prose(entry['value'] or '(empty)')}"
                    for entry in declarations
                    if "value" in entry
                )
            else:
                rows.append(
                    "  - No canonical declaration observed in the collected HTML or HTTP headers."
                )
            if (
                item.get("google_canonical")
                and canonicals
                and item["google_canonical"] not in canonicals
            ):
                rows.append(
                    "- Google selected a different canonical from the saved SGA crawl. "
                    "Compare the crawl dates and confirm the intended canonical before making changes."
                )
            if observation.get("crawled_at") and item.get("last_crawl_time"):
                try:
                    older = datetime.fromisoformat(
                        item["last_crawl_time"]
                    ) < datetime.fromisoformat(observation["crawled_at"])
                except (ValueError, TypeError):
                    older = False
                if older:
                    rows.append(
                        "- Google’s last crawl predates the SGA observation. Its snapshot may reflect an earlier page state."
                    )
        else:
            rows.append(
                "- SGA crawl · URL was in the audited set. This saved run has no URL-level canonical observation to compare."
            )
    if live:
        covered = {item["url"] for item in live.get("rows", [])}
        covered.update(item["page_url"] for item in inspections)
        uninspected = dict.fromkeys(
            url
            for url in report.get("coverage", {}).get("audited_urls", [])
            if url not in covered
        )
        if uninspected:
            rows.extend(
                [
                    "",
                    f"### Other audited URLs · Google indexing status Not Assessed ({len(uninspected)})",
                    "",
                    "These URLs have no URL Inspection observation in this run.",
                    "",
                ]
            )
            rows.extend(f"- {prose(url)}" for url in uninspected)
    return rows


def _incomplete_checks(report, digest):
    failures = digest["failures"]
    crawl_failures = digest["crawl"].get("crawl_failures", [])
    if not failures and not crawl_failures:
        return []
    rows = [
        "",
        "### Failed or unavailable checks",
        "",
        "Use the affected URLs and batch numbers below when rechecking coverage.",
        "",
    ]
    for failure in failures:
        batch = failure.get("batch_index")
        label = failure.get("module") or "Unidentified check"
        scope = f" · Batch {batch}" if batch else ""
        rows.append(
            f"- **{prose(label)}{scope}** · {prose(failure.get('reason') or 'Reason unavailable')}"
        )
        rows.extend(f"  - {prose(url)}" for url in failure.get("page_urls", []))
    research = report.get("source_status", {}).get("research", {})
    for failure in research.get("failed_batch_details", []):
        batch = failure.get("batch_index") or "unknown"
        rows.append(
            f"- **Advanced keyword research · Batch {batch}** · {prose(failure.get('reason') or 'Reason unavailable')}"
        )
        batch_urls = digest["crawl"].get("batches", {}).get(str(batch), [])
        rows.extend(f"  - {prose(url)}" for url in batch_urls)
        if not batch_urls and failure.get("source_url"):
            rows.append(f"  - Batch entry URL · {prose(failure['source_url'])}")
    if research.get("failed_batch_details"):
        rows.append(
            "- Recovery · Use **Retry research / performance** on the saved audit to rerun missing research batches and preserve successful ones."
        )
    for failure in crawl_failures:
        rows.append(
            f"- **Crawl · {prose(failure.get('code') or 'unavailable')}** · {prose(failure.get('url'))} · {prose(failure.get('message') or 'Response unavailable')}"
        )
    return rows


def _robots_diagnostics(report):
    coverage = report.get("coverage") or {}
    attempts = coverage.get("robots_attempts") or []
    if not attempts:
        return []
    rows = ["", "### Robots.txt fetch diagnostics", ""]
    failures = coverage.get("crawl_failures") or []
    if any(
        item.get("code") == "robots_unavailable"
        and (item.get("message") or "").startswith(ROBOTS_TIMEOUT_MESSAGE)
        for item in failures
    ):
        rows.extend([ROBOTS_TIMEOUT_MESSAGE, ""])
    for item in failures:
        if item.get("code") == "robots_disallowed":
            rows.append(
                f"- Verified robots.txt policy disallowed crawling {prose(item['url'])}."
            )
    rows.extend(
        [
            "",
            "| Policy URL | Retry number | Elapsed (ms) | HTTP status | Exception type | Last completed transport stage |",
            "| --- | ---: | ---: | ---: | --- | --- |",
        ]
    )
    for item in attempts:
        rows.append(
            f"| {prose(item['url'])} | {item['retry_count']} | {item['elapsed_ms']:.2f} | "
            f"{item.get('http_status') or 'Unknown'} | {prose(item.get('exception_type') or 'None')} | "
            f"{prose(item.get('last_completed_stage') or 'Unknown')} |"
        )
    return rows


def _page_fetch_diagnostics(report):
    attempts = (report.get("coverage") or {}).get("page_attempts") or []
    if not attempts:
        return []
    rows = [
        "",
        "### Page fetch diagnostics",
        "",
        "| Page URL | Retry number | Elapsed (ms) | HTTP status | Final URL | Exception type | Last completed transport stage |",
        "| --- | ---: | ---: | ---: | --- | --- | --- |",
    ]
    for item in attempts:
        rows.append(
            f"| {prose(item['url'])} | {item['retry_count']} | {item['elapsed_ms']:.2f} | "
            f"{item.get('http_status') or 'Unknown'} | {prose(item.get('final_url') or 'Unknown')} | "
            f"{prose(item.get('exception_type') or 'None')} | "
            f"{prose(item.get('last_completed_stage') or 'Unknown')} |"
        )
    return rows


def _render_full(run: dict) -> str:
    sections = ["# SGA SEO audit report\n", "## Audit details\n"]
    sections.append(
        fenced({key: value for key, value in run.items() if key != "report"})
    )
    report = run.get("report") or {}
    sections.extend(
        [
            "## Overview\n",
            fenced({k: v for k, v in report.items() if not isinstance(v, dict)}),
        ]
    )
    for key, value in report.items():
        if isinstance(value, dict):
            # Headings come from the server schema, never page content.
            label = re.sub(r"[^a-zA-Z0-9 _-]", "", key).replace("_", " ").title()
            sections.append(f"## {label}\n")
            if value.get("summary"):
                sections.append(prose(value["summary"]) + "\n")
            findings = list(value.get("findings", []) or [])
            findings += (
                value.get("page_overlap_findings", [])
                + value.get("topic_gap_findings", [])
                + value.get("recommendations", [])
            )
            for finding in findings:
                if not isinstance(finding, dict):
                    sections.append(prose(finding))
                    continue
                title = (
                    finding.get("title")
                    or finding.get("rule_id")
                    or finding.get("kind")
                    or "Finding"
                )
                priority = (
                    finding.get("priority") or finding.get("severity") or "review"
                )
                sections.append(f"### {prose(priority)}: {prose(title)}\n")
                for field in (
                    "affected_url",
                    "description",
                    "explanation",
                    "recommendation",
                    "editorial_or_technical_action",
                    "rationale",
                ):
                    if finding.get(field):
                        sections.append(
                            f"**{field.replace('_', ' ').title()}:** {prose(finding[field])}\n"
                        )
            sections.extend(
                ["### Complete evidence and specialist data\n", fenced(value)]
            )
    return "\n".join(sections)


def render_markdown(run: dict, *, include_evidence: bool = False) -> str:
    if include_evidence:
        return _render_full(run)
    from sga.website_handoff import implementation_checks

    report = run.get("report") or {}
    digest = summarize(report)
    full_site = report.get("full_site", False)
    url = run.get("requested_url", "Not recorded")
    rows = [
        "# SGA SEO audit report",
        "",
        f"Website: {prose(url)}",
        f"Run: {prose(run.get('run_id', 'Not recorded'))}",
        f"Status: **{prose(run.get('status', digest['status']))}**",
        f"Audit started: {prose(run.get('created_at', 'Not recorded'))}. Finished: {prose(run.get('finished_at', 'Not recorded'))}.",
        "Export format: SEO audit v3. Results reflect the evidence collected for this run.",
        "",
    ]
    if full_site:
        incomplete = [
            item["name"] for item in digest["coverage"] if item["status"] != "completed"
        ]
        confirmed = sum(
            a["evidence_label"] == "confirmed_issue" for a in digest["actions"]
        )
        rows.extend(
            [
                "## Executive summary",
                "",
                f"{confirmed} confirmed issue groups across {digest['pages_collected']} collected responses.",
                "Specialists with incomplete execution: "
                + (prose(", ".join(incomplete)) if incomplete else "None recorded."),
                "The action plan separates supported fixes from manual reviews.",
                "",
            ]
        )
    rows.extend(_prioritized_actions(digest["actions"]))
    rows.extend(
        [
            "## Coverage and execution",
            "",
            "Crawl collection, completed specialist checks and SEO quality are separate. A completed run does not mean a healthy site or verified rankings.",
            "",
            f"Collected responses: {digest['pages_collected']}. Original findings: {digest['raw_finding_count']}. Grouped actions: {digest['grouped_action_count']}.",
            f"Cross-page scope: {prose(digest['global_comparison_scope'])}",
            f"Unique successful pages compared: {digest['global_comparison_summary'].get('pages_compared') if digest['global_comparison_summary'].get('pages_compared') is not None else 'Not recorded'}. Redirect aliases and non-successful responses are accounted for separately from unique comparison pages.",
            "",
            "| Specialist | Execution | Page responses checked / requested | Successful / failed batches |",
            "| --- | --- | --- | --- |",
        ]
    )
    for module in digest["coverage"]:
        count = module["page_responses_checked"]
        requested = module["page_responses_requested"]
        page_scope = (
            f"{count} / {requested}"
            if count is not None and requested is not None
            else count
        )
        rows.append(
            f"| {prose(module['name'])} | {prose(module['status'])} | {page_scope if page_scope is not None else 'Not recorded'} | {module['successful_batches']} / {module['failed_batches']} |"
        )
    rows.extend(_incomplete_checks(report, digest))
    rows.extend(_robots_diagnostics(report))
    rows.extend(_page_fetch_diagnostics(report))
    policies = digest["crawl"].get("robots_policies", [])
    sitemaps = digest["crawl"].get("sitemap_documents", [])
    rows.extend(
        [
            "",
            "### Robots and sitemap evidence",
            "",
            f"Fetched robots policies recorded: {len(policies)}. Parsed sitemap documents recorded: {len(sitemaps)}. Historical reports without these records cannot retrospectively verify the policy or sitemap contents.",
        ]
    )
    readiness = digest.get("answer_readiness") if not full_site else None
    if readiness:
        rows.extend(
            [
                "",
                "## Answer engine readiness",
                "",
                (
                    f"Page evidence available for {readiness['pages_with_evidence']} of "
                    f"{readiness['successful_pages']} successful pages. "
                    f"Paragraphs observed after {readiness['headings_with_paragraph']} of "
                    f"{readiness['question_headings']} question headings."
                ),
                "",
                prose(readiness["scope"]),
            ]
        )
        for page in readiness["pages"][:20]:
            rows.extend(["", f"### {prose(page['url'])}", ""])
            for question in page["questions"]:
                excerpt = question["paragraph_excerpt"] or "No paragraph observed."
                rows.append(f"- **{prose(question['heading'])}** {prose(excerpt)}")
        if len(readiness["pages"]) > 20:
            rows.append("More page evidence is available in the full report.")
    profile = digest.get("site_profile")
    if profile:
        rows.extend(
            [
                "## Website type and audit focus",
                "",
                f"Inferred type: **{prose(profile['website_type'])}**. Confidence: {prose(profile['confidence'])}.",
                f"Assumed goal: {prose(profile['assumed_goal'])}.",
            ]
        )
        rows.extend(f"- {prose(item)}" for item in profile["recommended_focus"])
        rows.extend(
            f"- Evidence: {prose(e['signal'])}: {prose(e['observed'])} — {prose(e['url'])}"
            for e in profile["evidence"]
        )
        rows.extend(prose(item) for item in profile["limitations"])
        rows.append("")
    if report.get("retry_context"):
        retry = report["retry_context"]
        rows.extend(
            [
                "",
                "## Updated checks and evidence dates",
                "",
                f"Source audit: {prose(retry['source_run_id'])}. Original crawl audit started: {prose(retry['source_audit_created_at'])}.",
                "The original crawl and six crawl specialist results were retained. This update is not a fresh website crawl.",
                f"Research batches reused: {retry['research_reused_batches']}. Batch numbers rerun: {prose(str(retry['research_rerun_batches']))}.",
                f"New performance measurement completed: {retry['performance_refreshed']}.",
            ]
        )
    if report.get("retry_context", {}).get("providers_refreshed"):
        rows.extend(
            [
                "",
                "Provider checks were refreshed using DataForSEO. Fresh first-party comparison evidence was collected as recorded below; the earlier crawl specialist, research and performance results retain their original dates.",
                f"Provider refresh started: {prose(report['retry_context']['retry_started_at'])}.",
            ]
        )
    if report.get("retry_context", {}).get("provider_modules_refreshed"):
        rows.append(
            "Checks refreshed in this update: "
            + prose(", ".join(report["retry_context"]["provider_modules_refreshed"]))
            + ". Other provider checks retain their earlier evidence."
        )
    if full_site:
        rows.extend(implementation_checks(report, digest, url))
    rows.extend(_indexability_sections(report))
    if full_site:
        rows.extend(_page_work(digest["actions"]))
    rows.extend(["", "## Specialist summaries", ""])
    for key, name in MODULES.items():
        value = report.get(key)
        if value:
            rows.extend(
                [
                    f"## {key.replace('_', ' ').title()}",
                    "",
                    prose(
                        value.get("summary")
                        or f"{name}: review the coverage row and grouped actions above."
                    ),
                    "",
                ]
            )
    market_state = report.get("source_status", {}).get("competitors", {})
    if market_state.get("requested_markets"):
        countries = MARKET_NAMES
        batches = {
            b.get("discovery_location_code"): b
            for b in (report.get("competitors") or {}).get("batches", [])
        }
        failed = {
            f["location_code"]: f.get("reason", "Unavailable")
            for f in market_state.get("failed_markets", [])
        }
        qualified_count = sum(
            qualification.get("classification") == "direct_competitor"
            for batch in batches.values()
            for qualification in batch.get("qualifications", [])
        )
        rows.extend(
            [
                "## Competitor research by market",
                "",
                "English-language discovery. Search overlap alone does not establish direct business competition; business qualification and comparable service-page evidence are shown below when available.",
                f"Direct competitor assessments supported by the collected evidence: {qualified_count}.",
                "",
                "| Market | Execution | Candidates assessed |",
                "| --- | --- | --- |",
            ]
        )
        for code in market_state["requested_markets"]:
            batch = batches.get(code)
            state = "completed" if batch is not None else "unavailable"
            count = (
                len(batch.get("qualifications", []))
                if batch is not None
                else "Not assessed"
            )
            rows.append(
                f"| {prose(countries.get(code, str(code)))} | {state} | {count} |"
            )
        for code, reason in failed.items():
            rows.append(f"\n{prose(countries.get(code, str(code)))}: {prose(reason)}\n")
        unsupported = market_state.get("unsupported_european_markets", [])
        if unsupported:
            rows.append(
                f"\nEuropean markets unavailable from DataForSEO: {prose(', '.join(unsupported))}.\n"
            )
        for code, batch in batches.items():
            rows.append(
                f"\n### {prose(countries.get(code, str(code)))} candidate assessments\n"
            )
            collection = batch.get("homepage_collection", {})
            if collection.get("search_query"):
                rows.append(
                    (
                        "Business discovery: live organic search for "
                        if batch.get("comparison_mode") == "business_service_pages"
                        else "Discovery fallback: live organic search for "
                    )
                    + prose(collection["search_query"])
                    + "; market filter "
                    + str(code)
                    + ", English. This is sampled search visibility, not proof of direct business competition."
                )
            for homepage in collection.get("homepages", []):
                if homepage.get("status") == "collected":
                    rows.append(
                        f"- Collected homepage: {prose(homepage['url'])}; HTTP {homepage['http_status']}; auxiliary crawl failures: {homepage['auxiliary_failures']}. Extracted content may be incomplete."
                    )
            business = batch.get("comparison_mode") == "business_service_pages"
            comparisons = batch.get("comparisons", [])
            if business:
                rows.append(
                    "Business qualification uses website-published claims, not independent verification. A market mention or operating presence is distinguished from proof of market share or sales activity."
                )
                rows.append(
                    "First-party service baseline: "
                    + prose(", ".join(collection.get("first_party_service_urls", [])))
                )
                for company in collection.get("qualified_businesses", []):
                    rows.append(
                        "\n**Qualified business: " + prose(company["name"]) + "**"
                    )
                    for service in company.get("service_pages", []):
                        rows.append(
                            "- Service page: "
                            + prose(service["url"])
                            + "; observed "
                            + prose(service["observed_at"])
                            + "."
                        )
                    delivery = company.get("delivery_evidence")
                    if delivery:
                        rows.append(
                            "- Software delivery evidence: "
                            + prose(delivery["excerpt"])
                            + " — "
                            + prose(delivery["url"])
                            + "."
                        )
                    for fact in company.get("facts", []):
                        if fact:
                            rows.append(
                                "- Qualification evidence for "
                                + prose(fact["attribute"])
                                + ": "
                                + prose(fact["excerpt"])
                                + " — "
                                + prose(fact["url"])
                                + "."
                            )
                rows.append(
                    f"Service-page comparison records: {len(comparisons)}; observed: {sum(c.get('status') == 'observed' for c in comparisons)}. Missing evidence remains explicitly unassessed."
                )
                display_comparisons = sorted(
                    comparisons, key=lambda c: c.get("status") != "observed"
                )[:24]
            else:
                rows.append(
                    f"Homepage comparisons recorded: {len(comparisons)}. These describe observed structure and extracted text; they do not establish direct business competition or service-page gaps."
                )
                display_comparisons = comparisons
            for comparison in display_comparisons:
                rows.append(
                    f"- {prose(comparison.get('competitor_page_url', ''))} — {prose(comparison.get('dimension', ''))} ({prose(comparison.get('status', ''))}): {prose(comparison.get('summary', ''))}"
                )
            for candidate in batch.get("qualifications", []):
                rows.append(
                    f"- {prose(candidate.get('name', candidate.get('candidate_id', 'Candidate')))}: {prose(candidate.get('classification', 'not assessed'))}; confidence {prose(candidate.get('confidence', 'not recorded'))}. {prose(candidate.get('rationale', ''))}"
                )
    if report.get("backlinks"):
        backlinks = report["backlinks"]
        rows.extend(
            [
                "",
                "## Backlink evidence",
                "",
                f"Provider observations analyzed: {len(backlinks.get('observations', []))}. This is a bounded provider-reported sample, not a complete or independently verified backlink index. No backlinks were created.",
                prose(backlinks.get("summary", {})),
                "",
            ]
        )
        if full_site:
            rows.extend(["## Backlink opportunities", ""])
            outreach = backlinks.get("outreach")
            if not outreach:
                rows.append(
                    "Outreach opportunities were not assessed in this saved run."
                )
            else:
                rows.append(
                    "For the SEO or marketing owner. Review each publisher and its current page before contacting them. Priority indicates outreach order."
                )
                rows.extend(
                    f"- {prose(name)} · {prose(state)}"
                    for name, state in outreach["coverage"].items()
                )
                if not outreach["leads"]:
                    rows.extend(
                        [
                            "",
                            "No eligible outreach leads were found in the sampled evidence.",
                        ]
                    )
                elif len(outreach["leads"]) < outreach["total_leads"]:
                    rows.extend(
                        [
                            "",
                            f"Showing the first {len(outreach['leads'])} of {outreach['total_leads']} eligible leads.",
                        ]
                    )
                for lead in outreach["leads"]:
                    rows.extend(
                        [
                            "",
                            f"### {prose(lead['priority'])} · {prose(lead['type'])}",
                            "",
                            f"- Publisher page · {prose(lead['source'])}",
                            f"- Your target page · {prose(lead['target'])}",
                            f"- Evidence · {prose(lead['evidence'])}",
                            f"- Observed · {prose(lead.get('observed_at') or 'Date unavailable')}",
                            f"- Outreach angle · {prose(lead['outreach'])}",
                        ]
                    )
                rows.append("")
    elif full_site:
        rows.extend(
            [
                "",
                "## Backlink opportunities",
                "",
                "Unavailable. This run did not produce backlink evidence for outreach.",
                "",
            ]
        )
    rows.extend(["## Measured performance", ""])
    if digest["performance_metrics"]:
        for metric in digest["performance_metrics"][:30]:
            name = metric.get("metric_name", metric.get("name", "metric"))
            value = metric.get("value")
            if value is None:
                rows.append(f"- {prose(name)}: unavailable in this measurement.")
                continue
            rows.append(
                f"- {prose(name)}: {prose(value)} {prose(metric.get('unit', ''))}; {prose(metric.get('measurement_type', 'unknown'))}, {prose(metric.get('scope', 'unknown'))}, {prose(metric.get('device_strategy', 'unknown'))}."
            )
    else:
        rows.append(
            "No measured performance metrics are present in this saved report. A newer automatic run may contain Lighthouse measurements; they are not retroactively attributed to this run."
        )
    rows.extend(
        [
            "",
            "## Service-page strategy candidates",
            "",
            "Observed topics below are proposals for validation, not measured search-demand or ranking recommendations.",
            "",
        ]
    )
    for strategy in digest["service_page_strategy"]:
        rows.extend(
            [
                f"- **{prose(strategy['url'])}**",
                f"  - Observed topic candidates: {prose(', '.join(strategy['observed_topic_candidates']))}",
                f"  - Next step: {prose(strategy['next_step'])}",
                f"  - Enquiry path: {prose(strategy['enquiry_path'])}",
            ]
        )
    if not digest["service_page_strategy"] and not report.get("keyword_strategy"):
        rows.append(
            "No validated service-page keyword mappings were recorded. Obtain business goals and query evidence before proposing a target-keyword strategy."
        )
    rows.extend(keyword_section(report.get("keyword_strategy"), prose))
    search_history = report.get("search_console_history")
    if search_history:
        rows.extend(
            [
                "",
                "## Saved Search Console history",
                "",
                f"Dates: {prose(search_history['start_date'])} to {prose(search_history['end_date'])}.",
                "Daily web search observations. The table previews up to 100 rows. The saved result retains the evidence used for scoring.",
                "",
                "| Date | Query | Page | Clicks | Impressions | Average position |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        fields = (
            "day",
            "query",
            "page_url",
            "clicks",
            "impressions",
            "average_position",
        )
        rows.extend(
            "| " + " | ".join(prose(row[key]) for key in fields) + " |"
            for row in search_history["rows"][:100]
        )
        if search_history["sample_limited"]:
            rows.extend(
                ["", "Showing the 100 highest-impression daily rows in this period."]
            )
    query_rows = report.get("search_query_page_evidence") or []
    if query_rows:
        rows.extend(
            [
                "",
                "## Supplied search performance evidence",
                "",
                "These are supplied query and page observations. Average position is a source metric; rows are not summed across potentially overlapping samples.",
                "",
                "| Query | Page | Source | Observed | Clicks | Impressions | Average position |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for row in query_rows:
            fields = (
                "query",
                "page_url",
                "provider_name",
                "observed_at",
                "clicks",
                "impressions",
                "average_position",
            )
            rows.append(
                "| "
                + " | ".join(
                    prose(row[key]) if row.get(key) is not None else "Unavailable"
                    for key in fields
                )
                + " |"
            )
    rows.extend(["", "## Evidence limitations and missing measurements", ""])
    rows.extend(f"- {prose(note)}" for note in digest["measurement_gaps"])
    unavailable_checks = digest["unavailable_checks"]
    for item in unavailable_checks if full_site else unavailable_checks[:30]:
        rows.append(
            f"- {prose(item['module'])} / {prose(item['check_id'])}: {prose(item['reason'])}"
        )
    rows.extend(f"- {prose(note)}" for note in digest["limitations"])
    if digest["actions"]:
        rows.extend(_action_register(digest["actions"]))
    if full_site:
        return "\n".join(rows)
    rows.extend(
        [
            "",
            "## Detailed evidence",
            "",
            "Download JSON for complete source measurements and raw specialist results.",
            "",
        ]
    )
    return "\n".join(rows)
