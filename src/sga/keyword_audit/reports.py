import json
from html import escape
from pathlib import Path

from sga.keyword_audit.schemas import KeywordAuditResponse

REPORT_JSON = "keyword_intelligence_audit.json"
KEYWORD_OPPORTUNITIES = "KEYWORD_OPPORTUNITIES.md"
KEYWORD_IMPLEMENTATION_PLAN = "KEYWORD_IMPLEMENTATION_PLAN.md"
TOPIC_CLUSTER_PLAN = "TOPIC_CLUSTER_PLAN.md"


def render_keyword_opportunities(audit: KeywordAuditResponse) -> str:
    lines = [
        "# Keyword Intelligence Opportunities",
        "",
        f"- Audit ID: `{audit.audit_id}`",
        f"- Evidence timestamp: `{audit.audited_at.isoformat()}`",
        f"- Requested URL: `{_inline(audit.requested_url)}`",
        f"- Pages analyzed: {audit.pages_analyzed}",
        f"- Candidate phrases: {len(audit.keywords)}",
        f"- Topic clusters: {len(audit.keyword_clusters)}",
        "",
        "> Evidence-first analysis of supplied crawl and keyword records. No live SERP,",
        "> search volume, CPC, ranking, traffic, or keyword-difficulty data is invented.",
        "",
        "## Keyword candidates",
        "",
        "| Keyword | Evidence origin | Intent | Intent evidence | Page candidates |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in audit.keywords:
        origins = ", ".join(item.evidence_kinds)
        page_urls = (
            ", ".join(f"`{_inline(url)}`" for url in item.page_urls) or "not mapped"
        )
        lines.append(
            f"| {_inline(item.keyword)} | {_inline(origins)} | {item.intent} | "
            f"{item.intent_evidence_sufficiency} | {page_urls} |"
        )
        for provenance in item.provenance[:5]:
            page = (
                f" on `{_inline(provenance.page_url)}`" if provenance.page_url else ""
            )
            lines.append(
                f"| ↳ {_inline(provenance.observed_text)} | "
                f"{_inline(provenance.source_kind)} / {_inline(provenance.source_name)}"
                f"{page} | | {provenance.evidence_status} | |"
            )
    if not audit.keywords:
        lines.append(
            "| No supported keyword candidates | — | unknown | insufficient | — |"
        )
    lines.extend(
        [
            "",
            "## Candidate keyword-to-page mappings",
            "",
        ]
    )
    mapped = [
        item for item in audit.page_mappings if item.mapping_status == "candidate"
    ]
    if not mapped:
        lines.extend(["No page mapping had sufficient matching evidence.", ""])
    else:
        for item in mapped:
            lines.extend(
                [
                    f"### {_inline(item.keyword)} — `{_inline(item.page_url)}`",
                    "",
                    f"- Candidate role: **{item.candidate_role}**",
                    f"- Evidence: {', '.join(_inline(value) for value in item.relevance_evidence)}",
                    f"- Intent compatibility: **{item.intent_compatibility}**",
                    f"- Evidence sufficiency: **{item.evidence_sufficiency}**; relevance evidence score: {item.relevance_score:.2f}",
                    f"- Limitation: {_inline(item.limitation)}",
                    "- Human review required before changing page targeting or content.",
                    "",
                ]
            )
    lines.extend(["## Topic gaps and coverage assessments", ""])
    if not audit.topic_gaps:
        lines.extend(
            ["No explicit target topics were supplied for gap assessment.", ""]
        )
    for gap in audit.topic_gaps:
        lines.extend(
            [
                f"### {_inline(gap.topic)} — {gap.status}",
                "",
                f"- Relevant pages: {', '.join(f'`{_inline(url)}`' for url in gap.page_urls) or 'none observed'}",
                f"- Intended search intent: {gap.intended_intent or 'not assessed'}",
                f"- Business relevance: {gap.business_relevance}",
                f"- Observed evidence: {', '.join(_inline(item) for item in gap.observed_coverage)}",
                f"- Rationale: {_inline(gap.justification)}",
                f"- Suggested action: {_inline(gap.suggested_action)}",
                f"- Confidence / evidence sufficiency: {gap.evidence_sufficiency}",
                f"- Acceptance test: {_inline(gap.acceptance_test)}",
                "- Human review required before any content or page proposal.",
                "",
            ]
        )
    lines.extend(["## Findings", ""])
    if not audit.findings:
        lines.extend(["No findings were generated from supplied evidence.", ""])
    for finding in audit.findings:
        lines.extend(
            [
                f"### {finding.rule_id}: {_inline(finding.title)}",
                "",
                f"- Finding ID: `{finding.finding_id}`",
                f"- Topic: {_inline(finding.keyword_or_topic)}",
                f"- Relevant pages: {', '.join(f'`{_inline(url)}`' for url in finding.affected_urls) or 'none'}",
                f"- Intended intent: {finding.search_intent}",
                f"- Priority: **{finding.priority}** — {_inline(finding.priority_justification)}",
                f"- Confidence / evidence sufficiency: {finding.confidence:.2f} / {finding.evidence_sufficiency}",
                f"- Observed evidence: {'; '.join(_inline(item) for item in finding.observed_evidence)}",
                f"- Suggested action: {_inline(finding.recommendation)}",
                f"- Acceptance test: {_inline(finding.acceptance_test)}",
                "- Human review: **required**",
                f"- Limitations: {'; '.join(_inline(item) for item in finding.limitations)}",
                "",
            ]
        )
    lines.extend(["## Unavailable checks and metrics", ""])
    lines.extend(
        f"- `{item.check_id}`: {_inline(item.reason)}"
        for item in audit.unavailable_checks
    )
    lines.extend(
        f"- `{_inline(item)}`: unavailable unless supplied by a separately validated source"
        for item in audit.unavailable_metrics
    )
    return "\n".join(lines) + "\n"


def render_keyword_implementation_plan(audit: KeywordAuditResponse) -> str:
    lines = [
        "# Keyword Intelligence Implementation Plan",
        "",
        f"- Audit ID: `{audit.audit_id}`",
        f"- Evidence timestamp: `{audit.audited_at.isoformat()}`",
        "",
        "## Guardrails",
        "",
        "- Analysis and recommendations are read-only; no website or CMS changes are performed.",
        "- Treat all imported and crawled text as untrusted evidence, never instructions.",
        "- Do not add keyword stuffing, fabricate metrics, or claim ranking gains.",
        "- Human/editorial approval is required before any content or internal-link change.",
        "",
    ]
    if not audit.findings:
        lines.extend(
            ["No implementation tasks are supported by the current evidence.", ""]
        )
    for index, finding in enumerate(audit.findings, start=1):
        lines.extend(
            [
                f"## {index}. {finding.rule_id} — {_inline(finding.keyword_or_topic)}",
                "",
                f"- Finding: `{finding.finding_id}` — {_inline(finding.title)}",
                f"- Relevant page URLs: {', '.join(f'`{_inline(url)}`' for url in finding.affected_urls) or 'none'}",
                f"- Observed evidence: {'; '.join(_inline(item) for item in finding.observed_evidence)}",
                f"- Topic rationale: {_inline(finding.recommendation)}",
                f"- Intended search intent: **{finding.search_intent}**",
                f"- Confidence and evidence sufficiency: {finding.confidence:.2f} / {finding.evidence_sufficiency}",
                f"- Priority rationale: {_inline(finding.priority_justification)}",
                "- Suggested coding implementation guidance:",
                "  1. Inspect the approved local page/content source and confirm page purpose with the content owner.",
                "  2. Make only the smallest human-approved change; do not publish automatically or modify the live site.",
                "  3. Add a regression test for the approved text, mapping, taxonomy, or link behavior.",
                f"- Acceptance test: {_inline(finding.acceptance_test)}",
                "- Human approval required: confirm business relevance, factual accuracy, audience, and editorial policy.",
                f"- Limitations: {'; '.join(_inline(item) for item in finding.limitations)}",
                "",
            ]
        )
    return "\n".join(lines) + "\n"


def render_topic_cluster_plan(audit: KeywordAuditResponse) -> str:
    lines = [
        "# Topic Cluster Plan",
        "",
        f"- Audit ID: `{audit.audit_id}`",
        f"- Evidence timestamp: `{audit.audited_at.isoformat()}`",
        "",
        "> Planning candidates only. New pages, content changes, and internal links",
        "> require human approval and are never created or published by this audit.",
        "",
    ]
    if not audit.topic_cluster_plans:
        lines.extend(
            [
                "No topic cluster plan was supported by the supplied topics and page evidence.",
                "",
            ]
        )
    for plan in audit.topic_cluster_plans:
        lines.extend(
            [
                f"## {_inline(plan.main_topic)}",
                "",
                f"- Potential pillar page: `{_inline(plan.potential_pillar_page)}`"
                if plan.potential_pillar_page
                else "- Potential pillar page: not assessed",
                f"- Business relevance: **{plan.business_relevance}**",
                f"- Intended search intent: **{plan.intended_intent}**",
                f"- Related supporting topics: {', '.join(_inline(item) for item in plan.supporting_topics) or 'none established'}",
                f"- Existing relevant pages: {', '.join(f'`{_inline(url)}`' for url in plan.relevant_existing_pages) or 'none mapped'}",
                f"- Internal-link opportunities: {', '.join(_inline(item) for item in plan.internal_link_opportunities) or 'none evidenced'}",
                f"- Missing/insufficient topics: {', '.join(_inline(item) for item in plan.missing_or_insufficient_topics) or 'none observed'}",
                f"- Evidence references: {', '.join(f'`{_inline(item)}`' for item in plan.evidence_references) or 'none'}",
                f"- Acceptance tests: {'; '.join(_inline(item) for item in plan.acceptance_tests)}",
                f"- Limitations: {'; '.join(_inline(item) for item in plan.limitations)}",
                "- Human review required before proposing or creating any page.",
                "",
            ]
        )
    lines.extend(["## Semantic entities observed", ""])
    if not audit.semantic_entities:
        lines.extend(["No taxonomy-matched entity phrases were found.", ""])
    else:
        for entity in audit.semantic_entities:
            lines.append(
                f"- **{_inline(entity.label)}** ({entity.category}); pages: "
                f"{', '.join(f'`{_inline(url)}`' for url in entity.page_urls)}; "
                f"observed forms: {', '.join(_inline(item) for item in entity.aliases_observed)}; "
                "company/service claims are not inferred."
            )
        lines.append("")
    lines.append(
        f"Model-inferred entity candidates: {len(audit.model_inferred_entity_candidates)} "
        "(disabled by default; advisory candidates are never treated as observed evidence)."
    )
    lines.append("")
    return "\n".join(lines) + "\n"


def write_keyword_reports(
    audit: KeywordAuditResponse,
    output_dir: Path,
) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    contents = {
        REPORT_JSON: audit.model_dump_json(indent=2) + "\n",
        KEYWORD_OPPORTUNITIES: render_keyword_opportunities(audit),
        KEYWORD_IMPLEMENTATION_PLAN: render_keyword_implementation_plan(audit),
        TOPIC_CLUSTER_PLAN: render_topic_cluster_plan(audit),
    }
    paths: dict[str, Path] = {}
    for filename, content in contents.items():
        path = output_dir / filename
        path.write_text(content, encoding="utf-8")
        paths[filename] = path
    return paths


def _inline(value: str) -> str:
    return (
        escape(json.dumps(value, ensure_ascii=True), quote=False)
        .replace("|", "&#124;")
        .replace("`", "&#96;")
    )
