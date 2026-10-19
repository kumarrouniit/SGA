import json
from html import escape
from pathlib import Path

from sga.reporting import write_files_under_approved_root
from sga.structured_data.engine import SUPPORTED_VOCABULARY_VERSION
from sga.structured_data.schemas import StructuredDataAuditResponse

AUDIT_JSON = "structured_data_audit.json"
STRUCTURED_DATA_REPORT = "STRUCTURED_DATA_REPORT.md"
IMPLEMENTATION_PLAN = "STRUCTURED_DATA_IMPLEMENTATION_PLAN.md"


def render_audit_json(audit: StructuredDataAuditResponse) -> str:
    return json.dumps(
        audit.model_dump(mode="json"),
        ensure_ascii=True,
        indent=2,
        sort_keys=True,
    ) + "\n"


def render_structured_data_report(audit: StructuredDataAuditResponse) -> str:
    lines = [
        "# Structured Data Audit",
        "",
        f"- Audit ID: `{_inline(audit.audit_id)}`",
        f"- Scope: `{_inline(audit.requested_url)}`",
        f"- Evidence timestamp: `{_inline(audit.audited_at.isoformat())}`",
        f"- Pages: {audit.pages_audited}",
        f"- Normalized entity declarations: {len(audit.entities)}",
        f"- Local vocabulary subset: `{_inline(SUPPORTED_VOCABULARY_VERSION)}`",
        "",
        "> This offline report analyzes only validated, caller-supplied M2 evidence.",
        "> It does not fetch contexts, make Google eligibility claims, or change a site.",
        "> All recommendations require human review.",
        "",
        "## Entities",
        "",
        "| Entity | Type(s) | Format | Page | Properties | Evidence |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    lines.extend(
        f"| `{_inline(item.entity_id)}` | {_inline(', '.join(item.types))} | "
        f"{item.syntax_format} | {_inline(item.source_page_url)} | "
        f"{_inline(json.dumps(item.properties, ensure_ascii=True, sort_keys=True))} | "
        f"{_inline(', '.join(item.source_refs))} |"
        for item in audit.entities
    )
    lines.extend(["", "## Findings", ""])
    if not audit.findings:
        lines.append("No findings were produced from the supplied markup.")
    for item in audit.findings:
        lines.extend(
            [
                f"### {_inline(item.title)} — `{_inline(item.finding_id)}`",
                "",
                f"- Category: {item.category}; status: {item.status}",
                f"- Affected page: `{_inline(item.affected_url)}`",
                f"- Observation: {_inline(item.observed)}",
                f"- Evidence references: {_inline(', '.join(item.evidence_refs))}",
                f"- Review recommendation: {_inline(item.recommendation)}",
                "- Human review required: yes",
                "",
            ]
        )
    lines.extend(["## Unavailable checks", ""])
    if not audit.unavailable_checks:
        lines.append("No additional unavailable checks were recorded.")
    lines.extend(
        f"- `{_inline(item.check_id)}` on `{_inline(item.affected_url)}`: "
        f"{_inline(item.reason)}"
        for item in audit.unavailable_checks
    )
    return "\n".join(lines) + "\n"


def render_implementation_plan(audit: StructuredDataAuditResponse) -> str:
    lines = [
        "# Structured Data Implementation Review Plan",
        "",
        f"- Audit ID: `{_inline(audit.audit_id)}`",
        f"- Evidence timestamp: `{_inline(audit.audited_at.isoformat())}`",
        "",
        "> Review plan only. No markup is generated, published, or changed automatically.",
        "> Confirm findings against the source page and current Schema.org and search",
        "> feature documentation before authorizing any implementation.",
        "",
        "## Human-reviewed items",
        "",
    ]
    review_items = [
        item for item in audit.findings
        if item.status != "unavailable"
    ]
    if not review_items:
        lines.append("No actionable evidence-backed review items were identified.")
    for item in review_items:
        lines.extend(
            [
                f"### `{_inline(item.finding_id)}` — {_inline(item.title)}",
                "",
                f"- Review step: {_inline(item.recommendation)}",
                f"- Source: `{_inline(item.affected_url)}`",
                f"- Evidence: {_inline(', '.join(item.evidence_refs))}",
                "- Authorization: human approval required; no changes are made by this system.",
                "",
            ]
        )
    lines.extend(["## Unavailable or out-of-scope assessments", ""])
    for item in audit.findings:
        if item.status == "unavailable":
            lines.append(
                f"- `{_inline(item.finding_id)}`: {_inline(item.observed)}"
            )
    for item in audit.unavailable_checks:
        lines.append(
            f"- `{_inline(item.check_id)}` for `{_inline(item.affected_url)}`: "
            f"{_inline(item.reason)}"
        )
    if not audit.unavailable_checks and not any(
        item.status == "unavailable" for item in audit.findings
    ):
        lines.append("None.")
    return "\n".join(lines) + "\n"


def write_reports(
    audit: StructuredDataAuditResponse,
    output_dir: Path,
    *,
    approved_root: Path | None = None,
) -> dict[str, Path]:
    rendered = {
        AUDIT_JSON: render_audit_json(audit),
        STRUCTURED_DATA_REPORT: render_structured_data_report(audit),
        IMPLEMENTATION_PLAN: render_implementation_plan(audit),
    }
    return write_files_under_approved_root(
        output_dir,
        approved_root=approved_root,
        rendered_files=rendered,
    )


def _inline(value: str) -> str:
    return (
        escape(value, quote=True)
        .replace("`", "&#96;")
        .replace("[", "&#91;")
        .replace("]", "&#93;")
        .replace("|", "&#124;")
        .replace("\r", " ")
        .replace("\n", " ")
    )
