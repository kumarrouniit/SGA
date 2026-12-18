"""Non-authorizing checks on the closed, offline report dialect."""

from datetime import timedelta

from .adapters import NATIVE, _report, encoded


def sections(report, parents, data, source, now):
    # Canonical parity rejects additional narrative, rates, changed qualifiers or metrics.
    # Count and target checks below use the source and registered parents directly.
    checks = {
        "closed_schema": False,
        "references": False,
        "coverage": False,
        "counts": False,
        "targets": False,
        "support": False,
    }
    if not parents or not isinstance(report, dict):
        return checks
    try:
        summary = report["summary"]
        checks["references"] = encoded(report["analyses"]) == encoded(parents)
        checks["closed_schema"] = encoded(report) == encoded(_report(data, parents))
        pages = data.crawl.pages if data.crawl else []
        urls = {str(p.final_url) for p in pages}
        checks["coverage"] = bool(
            source.complete
            and source.origin == "fixture"
            and source.observed <= now < source.observed + timedelta(days=1)
            and len(urls) == len(pages) == summary["pages_collected"]
            and not (data.crawl and data.crawl.failures)
            and all(
                now - timedelta(days=7) <= p.fetched_at <= source.observed
                for p in pages
            )
            and summary["limitations"]
            == ["Supplied observations only. No live verification or causal inference."]
        )
        findings = {}
        for module, parent in parents.items():
            if module in NATIVE:
                for row in parent["findings"]:
                    findings.setdefault((module, row["rule_id"]), []).append(row)
        groups = summary["actions"]
        checks["counts"] = len(groups) == summary["grouped_action_count"] == len(
            findings
        ) and summary["raw_finding_count"] == sum(map(len, findings.values()))
        targets = set()
        for item in groups:
            key = item["module"], item["rule_id"]
            rows = findings[key]
            affected = {
                url
                for row in rows
                for url in (
                    [row["affected_url"]]
                    if row.get("affected_url")
                    else row.get("affected_urls", [])
                )
            }
            if (
                key in targets
                or not affected
                or not affected <= urls
                or affected != set(item["affected_urls"])
                or len(affected) != item["affected_url_count"]
                or len(rows) != item["occurrences"]
            ):
                return checks
            targets.add(key)
            if not all(
                (r.get("evidence_refs") or r.get("evidence"))
                and (
                    r["recommendation"] == item["recommendation"]
                    or (
                        key == ("structured", "GOOGLE_FEATURE_CHECK_NOT_ASSESSED")
                        and r["status"] == "unavailable"
                        and item["recommendation"]
                        == "Validate against current authoritative vocabulary or provider evidence before treating this as an error."
                    )
                )
                and r["title"] == item["title"]
                for r in rows
            ):
                return checks
        checks["targets"] = targets == set(findings)
        checks["support"] = (
            not report["verified_outcomes"]
            and not summary["performance_metrics"]
            and not parents.get("recommend", {}).get("implementation_permitted")
        )
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        pass
    return checks
