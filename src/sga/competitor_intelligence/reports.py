import json
from html import escape
from pathlib import Path

from sga.competitor_intelligence.schemas import CompetitorAuditResponse

AUDIT_JSON = "competitor_intelligence_audit.json"
COMPARISON_REPORT = "COMPETITOR_COMPARISON_REPORT.md"
SEMANTIC_GAP_REPORT = "SEMANTIC_GAP_ANALYSIS.md"
OPPORTUNITY_PLAN = "COMPETITOR_OPPORTUNITY_PLAN.md"


def render_audit_json(audit: CompetitorAuditResponse) -> str:
    return json.dumps(
        audit.model_dump(mode="json"),
        ensure_ascii=True,
        indent=2,
        sort_keys=True,
    ) + "\n"


def render_comparison_report(audit: CompetitorAuditResponse) -> str:
    lines = [
        "# Competitor Comparison Report",
        "",
        f"- Audit timestamp: `{_inline(audit.audited_at.isoformat())}`",
        f"- Qualified candidates: {len(audit.qualifications)}",
        f"- Comparison observations: {len(audit.comparisons)}",
        "",
        "> Competitor records are user-supplied and are not independently verified.",
        "> This report makes no ranking, traffic, or superiority claims. Human review",
        "> is required; no website changes are applied.",
        "",
        "## Candidate qualification",
        "",
        "| Candidate | Classification | Confidence | Rationale | Evidence |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines.extend(
        f"| {_cell(item.name)} | {item.classification} | {item.confidence} | "
        f"{_cell(item.rationale)} | {_cell(', '.join(item.evidence_refs))} |"
        for item in audit.qualifications
    )
    lines.extend(["", "## Page observations", ""])
    for item in audit.comparisons:
        lines.extend(
            [
                f"### {_inline(item.dimension)} — {_inline(str(item.competitor_page_url))}",
                "",
                f"- Candidate: `{_inline(item.candidate_id)}`",
                f"- Status: **{item.status}**",
                f"- Observation: {_inline(item.summary)}",
                f"- Competitor evidence: {_inline(', '.join(item.competitor_evidence_refs)) or 'not supplied'}",
                f"- Guava Trees evidence: {_inline(', '.join(item.guava_evidence_refs)) or 'not supplied'}",
                "",
            ]
        )
    lines.extend(_limitations(audit))
    return "\n".join(lines)


def render_semantic_gap_report(audit: CompetitorAuditResponse) -> str:
    lines = [
        "# Semantic Gap Analysis",
        "",
        f"- Audit timestamp: `{_inline(audit.audited_at.isoformat())}`",
        "",
        "> Gap statuses describe only the supplied page set. No search demand, rankings,",
        "> impressions, traffic, or site-wide absence are inferred.",
        "",
        "## Gaps",
        "",
        "| Finding | Topic | Status | Guava Trees pages | Competitor refs | Guava Trees refs |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    lines.extend(
        f"| `{item.finding_id}` | {_cell(item.topic)} | {item.status} | "
        f"{_cell(', '.join(str(url) for url in item.guava_page_urls))} | "
        f"{_cell(', '.join(item.competitor_evidence_refs))} | "
        f"{_cell(', '.join(item.guava_evidence_refs))} |"
        for item in audit.gaps
    )
    if not audit.gaps:
        lines.extend(["| — | No gaps established | NOT_ASSESSED | — | — | — |"])
    for item in audit.gaps:
        lines.extend(
            [
                "",
                f"### `{item.finding_id}`",
                "",
                _inline(item.rationale),
                "",
                f"M5 relationship evidence: **{_inline(item.relationship_status)}**.",
                "",
                f"Human review required: **{item.human_review_required}**.",
            ]
        )
    lines.extend(_limitations(audit))
    return "\n".join(lines)


def render_opportunity_plan(audit: CompetitorAuditResponse) -> str:
    lines = [
        "# Competitor Opportunity Plan",
        "",
        f"- Audit timestamp: `{_inline(audit.audited_at.isoformat())}`",
        "",
        "## Guardrails",
        "",
        "- Recommendations are research drafts requiring human approval.",
        "- Do not copy competitor text or add unsupported competitive claims.",
        "- Do not estimate traffic, rankings, or keyword demand.",
        "- No website, CMS, or repository changes are made.",
        "",
    ]
    if not audit.opportunities:
        lines.extend(["No opportunities were sufficiently supported.", ""])
    for index, item in enumerate(audit.opportunities, start=1):
        lines.extend(
            [
                f"## {index}. {_inline(item.opportunity)}",
                "",
                f"- Opportunity ID: `{item.opportunity_id}`",
                f"- Candidate: `{_inline(item.candidate_id)}`",
                f"- Affected URL: `{_inline(str(item.affected_url))}`",
                f"- Classification: {item.classification}",
                f"- Priority: {item.priority} — {_inline(item.priority_rationale)}",
                f"- Evidence sufficiency: {item.evidence_sufficiency}; confidence: {item.confidence}",
                f"- Competitor evidence: {_inline(', '.join(item.competitor_evidence_refs))}",
                f"- Guava Trees evidence: {_inline(', '.join(item.guava_evidence_refs)) or 'not supplied'}",
                f"- Observed comparison: {_inline(item.observed_comparison) or 'not supplied'}",
                f"- Limitations: {_inline('; '.join(item.limitations)) or 'not supplied'}",
                f"- Acceptance test: {_inline(item.acceptance_test)}",
                f"- Human review required: {item.human_review_required}",
                "",
            ]
        )
    lines.extend(_limitations(audit))
    return "\n".join(lines)


def write_reports(
    audit: CompetitorAuditResponse,
    output_dir: Path,
) -> dict[str, Path]:
    rendered = {
        AUDIT_JSON: render_audit_json(audit),
        COMPARISON_REPORT: render_comparison_report(audit),
        SEMANTIC_GAP_REPORT: render_semantic_gap_report(audit),
        OPPORTUNITY_PLAN: render_opportunity_plan(audit),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {name: output_dir / name for name in rendered}
    for name, content in rendered.items():
        paths[name].write_text(content, encoding="utf-8")
    return paths


def _limitations(audit: CompetitorAuditResponse) -> list[str]:
    lines = ["", "## Limitations", ""]
    lines.extend(f"- {_inline(item)}" for item in audit.limitations)
    return lines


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


def _cell(value: str) -> str:
    return _inline(value)
