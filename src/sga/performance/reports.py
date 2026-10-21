import json
from html import escape
from pathlib import Path

from sga.performance.schemas import PerformanceAuditResponse
from sga.reporting import write_files_under_approved_root

AUDIT_JSON = "performance_evidence_audit.json"
AUDIT_MARKDOWN = "PERFORMANCE_EVIDENCE_REPORT.md"


def render_report(audit: PerformanceAuditResponse) -> str:
    lines = [
        "# Performance Evidence Audit",
        "",
        f"- Audit ID: `{_inline(audit.audit_id)}`",
        f"- Requested URL: `{_inline(audit.requested_url)}`",
        f"- Audited URLs: {', '.join(f'`{_inline(url)}`' for url in audit.audited_urls) or 'Not established'}",
        f"- Device strategies: {', '.join(audit.device_strategies)}",
        f"- Evidence capture time: `{audit.metadata.audited_at.isoformat() if audit.metadata.audited_at else 'Not supplied'}`",
        f"- Metric registry: `{_inline(audit.metadata.metric_registry_version)}`",
        f"- Overall field Core Web Vitals status: **{audit.metadata.overall_cwv_status}**",
        f"- Next-stage analysis readiness: **{audit.metadata.next_stage_readiness}**",
        "",
        "> This report evaluates only caller-supplied saved evidence. It does not",
        "> represent a live Lighthouse, PageSpeed, CrUX, or website request.",
        "> Observations and source metadata are not independently authenticated.",
        "",
        "## Metric observations",
        "",
        "| Metric | Scope | Type | Device | Value | Status | Evidence |",
        "|---|---|---|---|---:|---|---|",
    ]
    if not audit.availability:
        lines.append("| None | — | — | — | — | unavailable | — |")
    for item in audit.availability:
        matching = [
            metric
            for metric in audit.metrics
            if (
                metric.metric_name,
                metric.scope,
                metric.measurement_type,
                metric.device_strategy,
            )
            == (
                item.metric_name,
                item.scope,
                item.measurement_type,
                item.device_strategy,
            )
        ]
        value = (
            ", ".join(
                "unavailable"
                if metric.value is None
                else f"{metric.value:g} {metric.unit}"
                for metric in matching
            )
            or "—"
        )
        references = ", ".join(f"`{_inline(ref)}`" for ref in item.evidence_refs) or "—"
        lines.append(
            f"| {item.metric_name.upper()} | {item.scope} | {item.measurement_type} "
            f"| {item.device_strategy} | {_inline(value)} | {item.status} | {references} |"
        )
    lines.extend(["", "## Findings", ""])
    if not audit.findings:
        lines.append("No findings were produced.")
    else:
        for finding in audit.findings:
            lines.extend(
                [
                    f"### {_inline(finding.title)}",
                    "",
                    f"- Finding ID: `{_inline(finding.finding_id)}`",
                    f"- Status: **{finding.status}**",
                    f"- Measurement: {finding.metric_name.upper()} ({finding.scope}, {finding.measurement_type}, {finding.device_strategy})",
                    f"- Explanation: {_inline(finding.explanation)}",
                    f"- Evidence references: {', '.join(f'`{_inline(ref)}`' for ref in finding.evidence_refs) or 'None'}",
                    f"- Human review required: {finding.human_review_required}",
                    "",
                ]
            )
    lines.extend(["## Contradictions requiring review", ""])
    if audit.contradictions:
        lines.extend(f"- {_inline(item)}" for item in audit.contradictions)
    else:
        lines.append("No cross-source contradictions were detected.")
    lines.extend(["", "## Evidence provenance", ""])
    if not audit.evidence_references:
        lines.append("No evidence sources were supplied.")
    for source in audit.evidence_references:
        lines.extend(
            [
                (
                    f"- `{_inline(source.evidence_ref)}` - source "
                    f"`{_inline(source.source_id)}` ({source.source_type}), captured "
                    f"`{source.captured_at.isoformat()}`, device "
                    f"`{source.device_strategy}`, completeness `{source.completeness}`."
                ),
                f"  - {_inline(source.provenance_note)}",
            ]
        )
    lines.extend(["", "## Limitations", ""])
    lines.extend(f"- {_inline(item)}" for item in audit.limitations)
    lines.extend(
        [
            "- No performance remediation was independently verified or applied.",
            "- Human review is required before acting on any finding.",
            "",
        ]
    )
    return "\n".join(lines)


def write_reports(
    audit: PerformanceAuditResponse,
    output_dir: Path,
    *,
    approved_root: Path | None,
) -> dict[str, Path]:
    return write_files_under_approved_root(
        output_dir,
        approved_root=approved_root,
        rendered_files={
            AUDIT_JSON: audit.model_dump_json(indent=2) + "\n",
            AUDIT_MARKDOWN: render_report(audit),
        },
    )


def _inline(value: str) -> str:
    return (
        escape(json.dumps(value, ensure_ascii=True), quote=False)
        .replace("`", "&#96;")
        .replace("|", "&#124;")
        .replace("[", "&#91;")
        .replace("]", "&#93;")
        .replace("\r", " ")
        .replace("\n", " ")
    )
