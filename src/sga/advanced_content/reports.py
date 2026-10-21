import json
from html import escape
from pathlib import Path

from sga.advanced_content.schemas import AdvancedContentAuditResponse

AUDIT_JSON = "advanced_content_audit.json"
REPORT_MARKDOWN = "ADVANCED_CONTENT_REPORT.md"
IMPLEMENTATION_PLAN = "CONTENT_IMPLEMENTATION_PLAN.md"
INTERVIEW_BRIEF = "EXPERT_INTERVIEW_BRIEF.md"


def render_report(audit: AdvancedContentAuditResponse) -> str:
    lines = [
        "# Advanced Content Intelligence Report",
        "",
        f"- Audit: `{audit.audit_id}`",
        f"- Evidence timestamp: `{audit.audited_at.isoformat()}`",
        f"- Requested URL: `{_inline(audit.requested_url)}`",
        f"- Pages analyzed: {audit.pages_analyzed}",
        f"- Claude semantic status: **{audit.semantic_analysis_status}**",
        "",
        "> Findings are grounded in supplied evidence and are not ranking or",
        "> engagement measurements. No site changes are made. Human review is",
        "> required before publishing content. This report does not measure",
        "> rankings, conversions, or return-to-search behavior.",
        "",
        "## Summary",
        "",
        audit.summary,
        "",
        "## Content profiles",
        "",
        "| URL | Evidence | Words | Headings | H1 | Sections | Paragraphs | Sentences | Avg. words/sentence | Repeated groups | Page type candidate | Intent candidate | Provisional decision |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |",
    ]
    lines.extend(
        f"| {_inline(profile.url)} | {profile.evidence_status} | {profile.word_count} | "
        f"{profile.heading_count} | {profile.h1_count} | {profile.section_count} | "
        f"{profile.paragraph_count} | {profile.sentence_count} | "
        f"{profile.average_sentence_words:.1f} | {profile.repeated_passage_groups} | "
        f"{_inline(profile.inferred_page_type)} | {profile.inferred_intent} | "
        f"{profile.provisional_decision} |"
        for profile in audit.profiles
    )
    lines.extend(["", "## Findings", ""])
    if audit.integrated_evidence:
        lines.extend(["## Integrated evidence references", ""])
        lines.extend(
            f"- {item.module}: `{_inline(item.reference)}` — "
            f"`{_inline(item.url)}` at {item.observed_at.isoformat()}: "
            f"{_inline(item.summary)}"
            for item in audit.integrated_evidence
        )
        lines.append("")
    if not audit.findings:
        lines.extend(
            ["No content findings were established from supplied evidence.", ""]
        )
    for finding in audit.findings:
        lines.extend(
            [
                f"### {finding.rule_id}: {_inline(finding.title)}",
                "",
                f"- Finding ID: `{finding.finding_id}`",
                f"- Affected URL: `{_inline(finding.affected_url)}`",
                f"- Evidence status: **{finding.status}**",
                f"- Priority: **{finding.priority}**; confidence: {finding.confidence:.2f}",
                f"- Content decision: **{finding.decision}**",
                f"- Rationale: {_inline(finding.rationale)}",
                f"- Recommendation: {_inline(finding.recommendation)}",
                "- Evidence and provenance:",
            ]
        )
        lines.extend(
            f"  - `{_inline(item.reference)}` ({_inline(item.provenance)}): "
            f"`{_inline(item.observed)}`"
            for item in finding.evidence
        )
        lines.extend([f"- Human review: {finding.review_status}"])
        for label, values in (
            ("Missing information", finding.missing_information),
            ("Limitations", finding.limitations),
            ("Acceptance tests", finding.acceptance_tests),
        ):
            if values:
                lines.append(f"- {label}:")
                lines.extend(f"  - {_inline(value)}" for value in values)
        lines.append("")
    lines.extend(["## Checks unavailable or not assessed", ""])
    if audit.unavailable_checks:
        lines.extend(
            f"- `{check.check_id}` ({check.status}): {_inline(check.reason)}"
            for check in audit.unavailable_checks
        )
    else:
        lines.append("No unavailable checks were reported.")
    if audit.snippet_assessments:
        lines.extend(["", "## Supplied snippet-format evidence", ""])
        lines.extend(
            f"- `{_inline(item.url)}` — query `{_inline(item.target_query)}`: "
            f"{', '.join(item.observed_formats) or 'no format observed'}; "
            f"heading/query alignment: {item.heading_query_alignment}; "
            f"status: {item.status}. {_inline(item.limitation)}"
            for item in audit.snippet_assessments
        )
    if audit.trust_assessments:
        lines.extend(["", "## Qualitative trust evidence inventory", ""])
        lines.extend(
            f"- `{_inline(item.url)}` — supplied categories: "
            f"{', '.join(item.observed_categories) or 'none'}; not assessed: "
            f"{', '.join(item.categories_not_assessed) or 'none'}; evidence IDs: "
            f"{', '.join(_inline(value) for value in item.evidence_ids) or 'none'}. "
            "No score or factual-verification conclusion is produced."
            for item in audit.trust_assessments
        )
    if audit.semantic_advisories:
        lines.extend(["", "## Draft semantic advisories", ""])
        lines.extend(
            f"- `{_inline(item.affected_url)}`: {_inline(item.advisory)} "
            f"(evidence: {', '.join(f'`{_inline(ref)}`' for ref in item.evidence_references)}; "
            "draft-only; human review required)"
            for item in audit.semantic_advisories
        )
    if audit.engagement_observations:
        lines.extend(["", "## Supplied engagement observations", ""])
        lines.extend(
            f"- `{_inline(item.url)}` — {item.metric_name}: {item.value} "
            f"{_inline(item.unit)} from {_inline(item.source)} at "
            f"{item.observed_at.isoformat()}. These metrics do not directly measure "
            "return-to-search behavior."
            for item in audit.engagement_observations
        )
    return "\n".join(lines) + "\n"


def render_implementation_plan(audit: AdvancedContentAuditResponse) -> str:
    lines = [
        "# Content Implementation Plan",
        "",
        f"- Audit: `{audit.audit_id}`",
        "",
        "## Guardrails",
        "",
        "- This is a read-only plan; no content, URL, CMS, or repository changes are applied.",
        "- Do not delete or consolidate URLs based only on word count.",
        "- Do not invent redirect targets, intent, metrics, testimonials, or proof points.",
        "- Obtain human approval and verify evidence before implementation.",
        "",
    ]
    if not audit.findings:
        lines.extend(
            ["No implementation tasks were generated from the supplied evidence.", ""]
        )
    for index, finding in enumerate(audit.findings, start=1):
        lines.extend(
            [
                f"## {index}. {finding.decision} — {_inline(finding.title)}",
                "",
                f"- Finding ID: `{finding.finding_id}`",
                f"- Affected URL: `{_inline(finding.affected_url)}`",
                f"- Recommendation: {_inline(finding.recommendation)}",
                f"- Rationale: {_inline(finding.rationale)}",
                f"- Priority: {finding.priority}; confidence: {finding.confidence:.2f}",
                "- Observed evidence/provenance:",
            ]
        )
        lines.extend(
            f"  - `{_inline(item.reference)}` ({_inline(item.provenance)}): {_inline(item.observed)}"
            for item in finding.evidence
        )
        lines.extend(
            [
                f"- Missing information: {', '.join(_inline(value) for value in finding.missing_information) or 'None identified'}",
                f"- Human review required: {finding.human_review_required}",
                "- Acceptance tests:",
            ]
        )
        lines.extend(f"  - {_inline(value)}" for value in finding.acceptance_tests)
        lines.extend(
            [
                f"- Limitations: {', '.join(_inline(value) for value in finding.limitations) or 'None recorded'}",
                "",
            ]
        )
    return "\n".join(lines) + "\n"


def render_interview_brief(audit: AdvancedContentAuditResponse) -> str:
    lines = [
        "# Expert Interview Brief",
        "",
        f"- Audit: `{audit.audit_id}`",
        "",
        "> Draft research questions only. Do not publish answers without human",
        "> verification and approval.",
        "",
    ]
    if not audit.interview_briefs:
        lines.extend(["No page-specific interview briefs were generated.", ""])
    for brief in audit.interview_briefs:
        lines.extend([f"## {_inline(brief.affected_url)}", ""])
        related_ids = [
            finding.finding_id
            for finding in audit.findings
            if finding.affected_url == brief.affected_url
        ]
        if related_ids:
            lines.append(
                "Related finding IDs: " + ", ".join(f"`{item}`" for item in related_ids)
            )
            lines.append("")
        if not brief.questions and not brief.requested_proof_points:
            lines.extend(
                ["No specific evidence gaps were identified from supplied context.", ""]
            )
            continue
        lines.extend(["### Draft questions", ""])
        lines.extend(
            f"- {_inline(item.question)} (gap: {_inline(item.evidence_gap)})"
            for item in brief.questions
        )
        lines.extend(["", "### Proof points to verify", ""])
        lines.extend(f"- {_inline(value)}" for value in brief.requested_proof_points)
        lines.extend(["", "### Source material to request", ""])
        lines.extend(
            f"- {_inline(value)}" for value in brief.source_material_to_request
        )
        lines.append("")
    return "\n".join(lines) + "\n"


def write_report_files(
    audit: AdvancedContentAuditResponse,
    output_dir: Path,
) -> tuple[Path, Path, Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = (
        output_dir / AUDIT_JSON,
        output_dir / REPORT_MARKDOWN,
        output_dir / IMPLEMENTATION_PLAN,
        output_dir / INTERVIEW_BRIEF,
    )
    contents = (
        audit.model_dump_json(indent=2) + "\n",
        render_report(audit),
        render_implementation_plan(audit),
        render_interview_brief(audit),
    )
    for path, content in zip(outputs, contents, strict=True):
        path.write_text(content, encoding="utf-8")
    return outputs


def _inline(value: str) -> str:
    entities = {
        ord("|"): "&#124;",
        ord("`"): "&#96;",
        ord("["): "&#91;",
        ord("]"): "&#93;",
        ord("("): "&#40;",
        ord(")"): "&#41;",
        ord("!"): "&#33;",
        ord("*"): "&#42;",
        ord("_"): "&#95;",
        ord("#"): "&#35;",
        ord(">"): "&#62;",
    }
    return escape(json.dumps(value, ensure_ascii=True), quote=False).translate(
        str.maketrans(entities)
    )
