"""Evidence-labelled coverage and grouped actions for humans, not raw evidence dumps."""

import csv
import hashlib
import io
import json
import re
from collections import Counter
from urllib.parse import urlsplit

MODULES = {
    "technical": "Technical SEO",
    "onpage": "On-page",
    "links": "Internal links",
    "keywords": "Keywords",
    "content": "Advanced content",
    "structured": "Structured data",
    "research": "Advanced keyword research",
    "performance": "Performance",
    "competitors": "Competitors",
    "backlinks": "Backlinks",
}
RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4, "warning": 2}


def module_findings(value, name):
    if not value:
        return []
    if name == "research" and not value.get("findings"):
        return [
            f
            for key in (
                "page_overlap_findings",
                "topic_gap_findings",
                "recommendations",
            )
            for f in value.get(key, [])
        ]
    return value.get("findings") or []


def label(finding):
    status = str(finding.get("status", "")).lower()
    rule = str(finding.get("rule_id", "")).upper()
    title = str(finding.get("title", "")).lower()
    if (
        status in {"unavailable", "not_assessed", "unsupported"}
        or "bundled subset" in title
        or "outside the bundled" in title
    ):
        return "not_assessed"
    if status in {"inferred", "unverified", "candidate", "hypothesis"} or any(
        word in rule for word in ("OVERLAP", "ORPHAN_CANDIDATE", "CLAIM_REVIEW")
    ):
        return "hypothesis"
    if rule == "INTERNAL_LINK_EMPTY_ANCHOR":
        return "advisory"
    if status == "verified" and not any(
        word in rule
        for word in (
            "LENGTH",
            "REDIRECT_OBSERVED",
            "MULTIPLE_REVIEW",
            "NOINDEX",
            "NOFOLLOW",
        )
    ):
        return "confirmed_issue"
    return "advisory"


def text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return "; ".join(
            str(v) for v in value.values() if isinstance(v, (str, int, float))
        )
    return ""


def _finding_details(finding, urls, kind):
    priority_reason = text(
        finding.get("priority_justification") or finding.get("priority_rationale")
    )
    reason = text(
        finding.get("rationale") or finding.get("explanation") or priority_reason
    )
    if finding.get("rule_id") == "ONPAGE_TITLE_H1_TOPIC_MISMATCH_CANDIDATE":
        reason = " ".join(
            filter(
                None,
                (
                    reason,
                    "Scope: the captured title and first H1 only. Verify any offer details or account-only content separately.",
                ),
            )
        )
    verify = text(
        finding.get("suggested_acceptance_test") or finding.get("acceptance_test")
    )
    if not verify:
        verify = " ".join(finding.get("acceptance_tests") or [])
    fix = text(
        finding.get("recommendation")
        or finding.get("recommended_action")
        or finding.get("editorial_or_technical_action")
        or finding.get("next_action")
    )
    entries = finding.get("evidence") or []
    if isinstance(entries, dict):
        entries = [entries]

    direct = []
    shared = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        source = text(
            entry.get("source") or entry.get("reference") or entry.get("provenance")
        )
        fields = ("observed", "value", "excerpt")
        observed = next(
            (entry[key] for key in fields if entry.get(key) is not None), None
        )
        if observed is None:
            continue
        value = (
            observed
            if isinstance(observed, str) and observed
            else json.dumps(observed, ensure_ascii=False)
        )
        evidence_url = (
            entry.get("url") or entry.get("page_url") or entry.get("affected_url")
        )
        evidence_url = evidence_url if isinstance(evidence_url, str) else None
        if evidence_url in urls or (not evidence_url and len(urls) == 1):
            direct.append((evidence_url or urls[0], source, value))
        else:
            if evidence_url:
                source = " · ".join(filter(None, (evidence_url, source)))
            shared.append((source, value))

    if not direct and not shared:
        references = (
            finding.get("source_location")
            or finding.get("evidence_references")
            or finding.get("evidence_refs")
            or finding.get("observation_ids")
        )
        source = "Saved finding"
        if references:
            source += " · " + json.dumps(references, ensure_ascii=False)
        values = finding.get("observed_evidence") or [
            finding.get("observed")
            or finding.get("observation")
            or finding.get("description")
        ]
        shared.extend(
            (source, value) for value in values if isinstance(value, str) and value
        )

    for url in urls or [None]:
        cited = tuple((source, value) for page, source, value in direct if page == url)
        missing = []
        if not url:
            missing.append("Identify the affected URL.")
        if not any(source for source, _ in cited):
            missing.append("Capture a source and exact observation for this URL.")
        if not reason:
            missing.append("Explain how the observation supports the finding.")
        if not verify:
            missing.append(
                "Define and run a check for the expected result on this URL."
            )
        if not fix:
            missing.append(
                "Confirm the appropriate change after reviewing the evidence."
            )
        if (
            kind != "confirmed_issue"
            or finding.get("human_review_required")
            or finding.get("evidence_sufficiency") in {"low", "insufficient"}
        ):
            missing.append(
                "Confirm whether the observation warrants a change before editing."
            )
        yield (
            [url] if url else [],
            (cited, reason, priority_reason, verify, fix, " ".join(missing)),
        )

    if shared:
        yield (
            urls,
            (
                tuple(shared),
                reason,
                priority_reason,
                verify,
                fix,
                "Shared or unattributed evidence. Verify which observation applies to each affected URL.",
            ),
        )


def summarize(report):
    failures = report.get("failures") or []
    by_failure = Counter(f.get("module") for f in failures)
    coverage = []
    grouped = {}
    raw_count = 0
    unavailable = {}
    for module, name in MODULES.items():
        value = report.get(module)
        batches = value.get("batches", [value]) if value else []
        manifest = report.get("coverage", {}).get("modules", {}).get(module, {})
        counts = []
        for batch in batches:
            count = batch.get(
                "pages_audited",
                batch.get(
                    "pages_analyzed", batch.get("graph", {}).get("pages_analyzed")
                ),
            )
            if module == "performance" and count is None and batch.get("audited_urls"):
                count = len(batch["audited_urls"])
            if isinstance(count, int):
                counts.append(count)
            for check in batch.get("unavailable_checks", []):
                unavailable[
                    (module, check.get("check_id", check.get("code", "unknown")))
                ] = check.get("reason", "Evidence unavailable")
        state = report.get("source_status", {}).get(module, {})
        completed_batches = state.get("completed_batches", len(batches))
        failed_batches = state.get("failed_batches", by_failure[module])
        if state.get("requested_markets"):
            completed_batches = len(state.get("completed_markets") or [])
            failed_batches = len(state.get("failed_markets") or [])
        coverage.append(
            {
                "module": module,
                "name": name,
                "status": state.get("status")
                or (
                    "partial"
                    if value and by_failure[module]
                    else "completed"
                    if value
                    else "failed"
                    if by_failure[module]
                    else "not_assessed"
                ),
                "page_responses_checked": manifest.get(
                    "processed_page_responses", sum(counts) if counts else None
                ),
                "page_responses_requested": manifest.get("requested_page_responses"),
                "successful_batches": manifest.get(
                    "successful_batches", completed_batches
                ),
                "failed_batches": manifest.get("failed_batches", failed_batches),
                "reason": state.get("reason")
                or ("Not included or no source evidence supplied" if not value else ""),
            }
        )
        for finding in module_findings(value, module):
            if not isinstance(finding, dict):
                continue
            raw_count += 1
            rule = (
                finding.get("rule_id")
                or finding.get("kind")
                or finding.get("category")
                or finding.get("finding_id")
                or "REVIEW"
            )
            title = finding.get("title") or str(rule).replace("_", " ").title()
            kind = label(finding)
            # One shared fix per rule and evidence class; retain all affected URLs.
            key = (module, str(rule), kind)
            group = grouped.setdefault(
                key,
                {
                    "action_id": "ACTION-"
                    + hashlib.sha256("|".join(key).encode()).hexdigest()[:12],
                    "module": module,
                    "rule_id": rule,
                    "title": title,
                    "priority": finding.get(
                        "priority", finding.get("severity", "info")
                    ),
                    "evidence_label": kind,
                    "occurrences": 0,
                    "confidence_scores": 0,
                    "confidence_min": None,
                    "confidence_max": None,
                    "affected_urls": set(),
                    "finding_details": {},
                    "evidence_examples": [],
                    "recommendation": text(
                        finding.get("recommendation")
                        or finding.get("recommended_action")
                        or finding.get("editorial_or_technical_action")
                        or finding.get("next_action")
                    )
                    or "Review the recorded evidence and confirm the intended page behaviour.",
                    "acceptance_check": text(
                        finding.get("suggested_acceptance_test")
                        or finding.get("acceptance_test")
                    )
                    or "Recheck the affected URLs after an approved change; confirm the intended behaviour and rerun the relevant audit.",
                    "owner": "Developer"
                    if module in {"technical", "links", "structured", "performance"}
                    else "Content / SEO owner",
                },
            )
            group["occurrences"] += 1
            confidence = finding.get("confidence")
            if type(confidence) in (int, float) and 0 <= confidence <= 1:
                group["confidence_scores"] += 1
                if group["confidence_min"] is None:
                    group["confidence_min"] = confidence
                    group["confidence_max"] = confidence
                else:
                    group["confidence_min"] = min(group["confidence_min"], confidence)
                    group["confidence_max"] = max(group["confidence_max"], confidence)
            priority = finding.get("priority", finding.get("severity", "info"))
            if RANK.get(priority, 4) < RANK.get(group["priority"], 4):
                group["priority"] = priority
            urls = (
                [finding.get("affected_url")]
                + list(finding.get("source_urls") or [])
                + list(finding.get("affected_urls") or finding.get("page_urls") or [])
            )
            urls = list(
                dict.fromkeys(url for url in urls if isinstance(url, str) and url)
            )
            group["affected_urls"].update(urls)
            for scoped_urls, detail in _finding_details(finding, urls, kind):
                group["finding_details"].setdefault(detail, set()).update(scoped_urls)
            examples = finding.get("evidence", [])
            if isinstance(examples, dict):
                examples = [examples]
            for example in examples:
                observed = (
                    text(
                        example.get("observed")
                        or example.get("value")
                        or example.get("reference")
                    )
                    if isinstance(example, dict)
                    else text(example)
                )
                if observed and len(group["evidence_examples"]) < 3:
                    source = (
                        text(example.get("source")) if isinstance(example, dict) else ""
                    )
                    citation = " · ".join(
                        part
                        for part in (finding.get("affected_url"), source, observed)
                        if part
                    )[:800]
                    if citation not in group["evidence_examples"]:
                        group["evidence_examples"].append(citation)
            if "CLAIM" in str(rule).upper():
                for example in examples:
                    observed = (
                        text(example.get("observed"))
                        if isinstance(example, dict)
                        else text(example)
                    )
                    numbers = set(
                        re.findall(
                            r"\b\d+(?:\.\d+)?\s*(?:x\b|×)", observed, re.IGNORECASE
                        )
                    )
                    existing = set(
                        re.findall(
                            r"\b\d+(?:\.\d+)?\s*(?:x\b|×)",
                            " ".join(group["evidence_examples"]),
                            re.IGNORECASE,
                        )
                    )
                    if numbers - existing and len(group["evidence_examples"]) >= 3:
                        group["evidence_examples"][-1] = (
                            str(finding.get("affected_url", "")) + ": " + observed
                        )[:1000]
            if len(group["evidence_examples"]) < 3:
                observed = text(finding.get("description") or finding.get("observed"))
                if observed and observed not in group["evidence_examples"]:
                    group["evidence_examples"].append(observed[:600])
    actions = []
    for group in grouped.values():
        rule = str(group["rule_id"]).upper()
        if (
            "PASSAGE" in rule
            or "DUPLICAT" in rule
            and group["module"] in {"content", "onpage"}
        ):
            group["recommendation"] = (
                "Inspect shared author biographies, navigation and reusable components before changing text. Keep intentional repetition; differentiate only where pages need distinct, useful main content."
            )
            group["priority"] = "low"
            group["evidence_label"] = "advisory"
        if "LENGTH" in rule:
            group["recommendation"] = (
                "Review relevance, clarity and truncation in context. Do not rewrite solely to meet a character-count threshold."
            )
            group["priority"] = "info"
        if group["evidence_label"] == "not_assessed":
            group["recommendation"] = (
                "Validate against current authoritative vocabulary or provider evidence before treating this as an error."
            )
            group["priority"] = "info"
        if any(word in rule for word in ("ANCHOR", "LINK_LABEL")):
            group["business_consequence"] = (
                "Repeated link labels can affect navigation clarity and accessibility. A shared component may account for many occurrences; impact needs context review."
            )
        elif "HTTP_" in rule or "BROKEN" in rule:
            group["business_consequence"] = (
                "Users and crawlers may reach an unavailable destination; confirm whether the URL should exist before restoring or redirecting it."
            )
        elif "CLAIM" in rule:
            group["business_consequence"] = (
                "Unqualified claims can confuse readers or reduce trust. Different figures can be valid under different project conditions; the crawl does not establish falsity."
            )
        else:
            group["business_consequence"] = (
                "Potential effect on discoverability, clarity or usability; traffic, conversion and revenue impact have not been measured."
            )
        group["affected_urls"] = sorted(group["affected_urls"])
        group["affected_url_count"] = len(group["affected_urls"])
        group["finding_details"] = [
            {
                "urls": sorted(urls),
                "evidence": evidence,
                "reason": reason,
                "priority_reason": priority_reason,
                "verification": verification,
                "fix": fix,
                "review_reason": review_reason,
            }
            for (
                evidence,
                reason,
                priority_reason,
                verification,
                fix,
                review_reason,
            ), urls in group["finding_details"].items()
        ]
        review_urls = {
            url
            for detail in group["finding_details"]
            if detail["review_reason"] or group["evidence_label"] != "confirmed_issue"
            for url in detail["urls"]
        }
        group["ready_urls"] = sorted(set(group["affected_urls"]) - review_urls)
        group["review_urls"] = sorted(review_urls)
        has_review = bool(review_urls) or any(
            not detail["urls"] for detail in group["finding_details"]
        )
        group["implementation_status"] = (
            "Mixed Readiness"
            if group["ready_urls"] and has_review
            else "Ready to Implement"
            if group["ready_urls"]
            else "Review Only"
        )
        details = []
        for detail in group["finding_details"]:
            ready = [url for url in detail["urls"] if url not in review_urls]
            review = [url for url in detail["urls"] if url in review_urls]
            if ready:
                details.append(dict(detail, urls=ready, ready=True))
            if review or not detail["urls"]:
                details.append(
                    dict(
                        detail,
                        urls=review,
                        ready=False,
                        review_reason=detail["review_reason"]
                        or "Resolve the other evidence gaps listed for this URL before applying this fix.",
                    )
                )
        group["finding_details"] = details
        actions.append(group)
    from sga.site_profile import prioritize_action

    profile = report.get("site_profile") or {}
    order = (
        {a["action_id"]: prioritize_action(a, profile) for a in actions}
        if profile
        else {}
    )
    actions.sort(
        key=lambda a: (
            order.get(a["action_id"], (1, 1))[0],
            RANK.get(a["priority"], 4),
            order.get(a["action_id"], (1, 1))[1],
            a["evidence_label"] != "confirmed_issue",
            -a["affected_url_count"],
            a["module"],
            str(a["rule_id"]),
        )
    )
    strategies = []
    mappings = {}
    keyword = report.get("keywords") or {}
    for batch in keyword.get("batches", [keyword]):
        for item in batch.get("page_mappings", []):
            url = item.get("page_url", "")
            term = item.get("keyword", "")
            from sga.keyword_audit.engine import _phrase_is_useful

            if (
                _phrase_is_useful(re.findall(r"\w+", term.casefold()))
                and "/services" in urlsplit(url).path
                and item.get("relevance_score", 0) >= 0.25
                and term
            ):
                mappings.setdefault(url, set()).add(term)
    audited = report.get("coverage", {}).get("audited_urls", [])
    contact = next(
        (url for url in audited if urlsplit(url).path.rstrip("/") == "/contact"), None
    )
    for url, terms in sorted(mappings.items())[:30]:
        strategies.append(
            {
                "url": url,
                "observed_topic_candidates": sorted(terms)[:3],
                "evidence_label": "hypothesis",
                "next_step": "Validate customer query intent and demand, align the page with its service, and add relevant verified case-study proof.",
                "enquiry_path": contact or "Not verified in this crawl",
                "measurement": "Configure Search Console and GA4 key events to validate relevant searches and enquiries; no lead or ranking outcome is inferred.",
            }
        )
    return {
        "version": "2",
        "site_profile": profile or None,
        "answer_readiness": report.get("answer_readiness"),
        "status": report.get("status", "unknown"),
        "pages_collected": report.get("pages_collected", 0),
        "coverage": coverage,
        "crawl": report.get("coverage", {}),
        "global_comparison_scope": (report.get("site_comparisons") or {}).get(
            "scope", "not recorded; historical or sample report"
        ),
        "global_comparison_summary": {
            key: (report.get("site_comparisons") or {}).get(key)
            for key in (
                "pages_compared",
                "input_page_responses",
                "duplicate_successful_responses",
                "non_successful_responses",
            )
        },
        "raw_finding_count": raw_count,
        "grouped_action_count": len(actions),
        "actions": actions,
        "failures": failures,
        "unavailable_checks": [
            {"module": m, "check_id": c, "reason": reason}
            for (m, c), reason in sorted(unavailable.items())
        ],
        "limitations": report.get("limitations", []),
        "service_page_strategy": strategies,
        "measurement_gaps": [
            *(
                ["Search Console query/page rankings are not connected to this report."]
                if not report.get("search_console_history")
                else []
            ),
            "GA4 enquiry/conversion attribution is not connected to this report.",
        ],
        "performance_metrics": (report.get("performance") or {}).get("metrics", []),
    }


def csv_actions(summary):
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(
        [
            "action_id",
            "module",
            "priority",
            "evidence_label",
            "rule",
            "affected_url",
            "observations",
            "fix",
            "acceptance_check",
        ]
    )
    for action in summary["actions"]:
        for url in action["affected_urls"] or [""]:
            values = [
                action["action_id"],
                action["module"],
                action["priority"],
                action["evidence_label"],
                action["rule_id"],
                url,
                action["occurrences"],
                action["recommendation"],
                action["acceptance_check"],
            ]
            writer.writerow(
                [
                    "'" + str(v)
                    if str(v).lstrip().startswith(("=", "+", "-", "@"))
                    else v
                    for v in values
                ]
            )
    return stream.getvalue()
