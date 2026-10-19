import json
from html import escape
from pathlib import Path

from sga.reporting import write_files_under_approved_root
from sga.structured_data.engine import SUPPORTED_VOCABULARY_VERSION
from sga.structured_data.google_policy import (
    GOOGLE_POLICY_REVIEWED_AT,
    GOOGLE_POLICY_VERSION,
)
from sga.structured_data.schemas import StructuredDataAuditResponse
from sga.structured_data.vocabulary import (
    SCHEMA_ORG_CURRENT_DATA_URL,
    SCHEMA_ORG_RELEASE_VERSION,
    VOCABULARY_REVIEWED_AT,
)

AUDIT_JSON = "structured_data_audit.json"
STRUCTURED_DATA_REPORT = "STRUCTURED_DATA_REPORT.md"
IMPLEMENTATION_PLAN = "STRUCTURED_DATA_IMPLEMENTATION_PLAN.md"


def render_audit_json(audit: StructuredDataAuditResponse) -> str:
    return (
        json.dumps(
            audit.model_dump(mode="json"),
            ensure_ascii=True,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )


def render_structured_data_report(audit: StructuredDataAuditResponse) -> str:
    lines = [
        "# Structured Data Audit",
        "",
        f"- Audit ID: `{_inline(audit.audit_id)}`",
        f"- Scope: `{_inline(audit.requested_url)}`",
        f"- Evidence timestamp: `{_inline(audit.audited_at.isoformat())}`",
        f"- Pages: {audit.pages_audited}",
        f"- Normalized entity declarations: {len(audit.entities)}",
        f"- Schema.org snapshot: `{_inline(SUPPORTED_VOCABULARY_VERSION)}` (reviewed {VOCABULARY_REVIEWED_AT.isoformat()})",
        f"- Upstream Schema.org release: `{_inline(SCHEMA_ORG_RELEASE_VERSION)}`",
        f"- Vocabulary source: {_inline(SCHEMA_ORG_CURRENT_DATA_URL)}",
        f"- Google policy reviewed: {GOOGLE_POLICY_REVIEWED_AT.isoformat()}",
        f"- Google Search policy snapshot: `{_inline(GOOGLE_POLICY_VERSION)}`",
        "",
        "> This offline report analyzes only validated, caller-supplied M2 evidence.",
        "> Google policy checks are a dated local snapshot, not an eligibility or display guarantee.",
        "> No context or vocabulary is fetched, and no site is changed.",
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
                f"- Severity / confidence: {item.severity} / {item.confidence:.2f}",
                f"- Rule: `{_inline(item.rule_id)}` (`{_inline(item.rule_version)}`)",
                f"- Rule reference: {_inline(item.rule_reference_url or 'not available')}",
                f"- Entity / source location: `{_inline(item.entity_id or 'page-level')}` / `{_inline(item.source_location or 'page-level')}`",
                f"- Affected page: `{_inline(item.affected_url)}`",
                f"- Observation: {_inline(item.observed)}",
                f"- Rationale: {_inline(item.rationale)}",
                f"- Evidence references: {_inline(', '.join(item.evidence_refs))}",
                f"- Review recommendation: {_inline(item.recommendation)}",
                f"- Acceptance test: {_inline(item.acceptance_test)}",
                "- Human review required: yes",
                "",
            ]
        )
    lines.extend(["## Visible-content claim assessments", ""])
    if not audit.claim_assessments:
        lines.append("No supported content claims were available for assessment.")
    for claim in audit.claim_assessments:
        lines.extend(
            [
                f"### `{_inline(claim.claim_id)}` — `{_inline(claim.property_path)}`",
                "",
                f"- Entity / page: `{_inline(claim.entity_id)}` / `{_inline(claim.source_page_url)}`",
                f"- Status / evidence sufficiency: {claim.status} / {claim.evidence_sufficiency}",
                f"- Claim type / value: {claim.claim_type} / `{_inline(json.dumps(claim.claim_value, ensure_ascii=True, sort_keys=True))}`",
                f"- Rule: `{_inline(claim.rule_id)}` (`{_inline(claim.rule_version)}`)",
                f"- Evidence references: {_inline(', '.join(claim.evidence_refs))}",
                f"- Related M4A/M6 references: {_inline(', '.join(claim.related_module_refs) or 'none; no derived audit supplied')}",
                f"- Supporting observations: {_inline('; '.join(f'{entry.source_ref}={entry.observed_value}' for entry in claim.supporting_observations) or 'none')}",
                f"- Contradictory observations: {_inline('; '.join(f'{entry.source_ref}={entry.observed_value}' for entry in claim.contradictory_observations) or 'none')}",
                f"- Limitations: {_inline('; '.join(claim.limitations) or 'none')}",
                f"- Human review: required — {_inline(claim.recommendation)}",
                f"- Acceptance test: {_inline(claim.acceptance_test)}",
                "",
            ]
        )
    if audit.semantic_analysis_status != "not_requested":
        lines.extend(["## Claude semantic advisories", ""])
        model = audit.semantic_model
        if model is not None:
            lines.extend(
                [
                    (
                        f"- Model route: {model.tier} / `{_inline(model.model_id)}`; "
                        f"task: {model.task_category}; effort: {model.effort}"
                    ),
                    (
                        f"- Cost (estimated / reconciled): "
                        f"${model.estimated_cost_usd:.8f} / "
                        f"{'not available' if model.reconciled_cost_usd is None else f'${model.reconciled_cost_usd:.8f}'}"
                    ),
                    (
                        f"- Usage (input / output tokens): "
                        f"{model.input_tokens if model.input_tokens is not None else 'not available'} / "
                        f"{model.output_tokens if model.output_tokens is not None else 'not available'}"
                    ),
                    (
                        f"- Provider latency / retries: "
                        f"{'not available' if model.latency_ms is None else f'{model.latency_ms:.2f} ms'} / "
                        f"{model.retry_count}"
                    ),
                    "",
                ]
            )
        if not audit.semantic_findings:
            lines.append(
                "No validated Claude semantic advisories were returned; deterministic findings remain the authoritative result."
            )
        for item in audit.semantic_findings:
            lines.extend(
                [
                    f"### `{_inline(item.finding_id)}` — `{_inline(item.affected_url)}`",
                    "",
                    f"- Source entity: `{_inline(item.entity_id or 'page-level')}`",
                    f"- Finding type: {item.finding_type}",
                    f"- Confidence: {item.confidence:.2f}",
                    f"- Summary: {_inline(item.summary)}",
                    f"- Recommendation: {_inline(item.recommendation)}",
                    f"- Evidence references: {_inline(', '.join(item.evidence_refs))}",
                    f"- Limitations: {_inline('; '.join(item.limitations) or 'none')}",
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
    review_items = [item for item in audit.findings if item.status != "unavailable"]
    if not review_items:
        lines.append("No actionable evidence-backed review items were identified.")
    for item in review_items:
        lines.extend(
            [
                f"### `{_inline(item.finding_id)}` — {_inline(item.title)}",
                "",
                f"- Review step: {_inline(item.recommendation)}",
                f"- Rule: `{_inline(item.rule_id)}` (`{_inline(item.rule_version)}`)",
                f"- Rule reference: {_inline(item.rule_reference_url or 'not available')}",
                f"- Acceptance test: {_inline(item.acceptance_test)}",
                f"- Source: `{_inline(item.affected_url)}`",
                f"- Evidence: {_inline(', '.join(item.evidence_refs))}",
                "- Authorization: human approval required; no changes are made by this system.",
                "",
            ]
        )
    lines.extend(["## Claude advisory review steps", ""])
    if not audit.semantic_findings:
        lines.append("No semantic advisory review steps were produced.")
    for item in audit.semantic_findings:
        lines.extend(
            [
                f"### `{_inline(item.finding_id)}`",
                "",
                f"- Review action: {_inline(item.recommendation)}",
                f"- Affected page: `{_inline(item.affected_url)}`",
                f"- Evidence references: {_inline(', '.join(item.evidence_refs))}",
                "- Acceptance test: Have a human reviewer validate the cited page evidence and deterministic claim assessment before approving any change.",
                "- Authorization: human approval required; no markup is generated or changed automatically.",
                "",
            ]
        )
    lines.extend(["## Unavailable or out-of-scope assessments", ""])
    for item in audit.findings:
        if item.status == "unavailable":
            lines.append(f"- `{_inline(item.finding_id)}`: {_inline(item.observed)}")
    for claim in audit.claim_assessments:
        if claim.status != "supported":
            lines.append(
                f"- `{_inline(claim.claim_id)}` ({claim.status}) on "
                f"`{_inline(claim.source_page_url)}`: "
                f"{_inline(claim.recommendation)}"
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
