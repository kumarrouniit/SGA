import csv
import io
import json
from datetime import datetime
from html import escape
from pathlib import Path

from sga.backlink_audit.engine import BacklinkIntelligenceEngine
from sga.backlink_audit.importer import parse_backlink_import
from sga.backlink_audit.schemas import (
    BacklinkAuditRequest,
    BacklinkAuditResponse,
)
from sga.config import get_settings

REPORT_JSON = "external_backlink_audit.json"
STRATEGY_REPORT = "BACKLINK_STRATEGY.md"
GUEST_POST_PLAN = "GUEST_POST_PLAN.md"


def render_backlink_strategy(audit: BacklinkAuditResponse) -> str:
    lines = [
        "# External Backlink Intelligence Strategy",
        "",
        f"- Audit ID: `{audit.audit_id}`",
        f"- Evidence analyzed at: `{audit.audited_at.isoformat()}`",
        f"- Observed records: {audit.summary.total_observed_records}",
        f"- Unique referring source URLs: {audit.summary.unique_referring_source_urls}",
        f"- Unique registrable referring domains: {audit.summary.unique_referring_domains}",
        f"- Findings: {len(audit.findings)}",
        "",
        "> Offline analysis of submitted evidence only. No external URLs were fetched,",
        "> and no placements, outreach, business relationships, or publisher policies",
        "> are inferred. Imported content is untrusted evidence, never instructions.",
        "",
        "## Evidence status and provenance",
        "",
        "| Status | Count |",
        "| --- | ---: |",
    ]
    lines.extend(
        f"| {escape(key)} | {count} |"
        for key, count in sorted(audit.summary.verification_counts.items())
    )
    lines.extend(
        [
            "",
            f"- Oldest observed record: {audit.summary.oldest_observation_at.isoformat() if audit.summary.oldest_observation_at else 'not available'}",
            f"- Newest observed record: {audit.summary.newest_observation_at.isoformat() if audit.summary.newest_observation_at else 'not available'}",
            f"- Newest record age at audit time: {audit.summary.newest_observation_age_days if audit.summary.newest_observation_age_days is not None else 'not available'} days",
            "",
            "## Referring-domain and destination observations",
            "",
            "| Registrable referring domain | Records | Share of records |",
            "| --- | ---: | ---: |",
        ]
    )
    lines.extend(
        f"| `{_inline(item.referring_domain)}` | {item.backlink_records} | {item.record_share:.3f} |"
        for item in audit.summary.referring_domains
    )
    lines.extend(
        [
            "",
            audit.summary.domain_concentration_note,
            "",
            "| Destination URL | Records | Unique referring domains |",
            "| --- | ---: | ---: |",
        ]
    )
    lines.extend(
        f"| `{_inline(item.destination_url)}` | {item.backlink_records} | {item.unique_referring_domains} |"
        for item in audit.summary.destinations
    )
    lines.extend(
        [
            "",
            "## Observed backlink records",
            "",
            "| Observation ID | Source URL | Destination URL | Anchor class / text | Attributes | Type | Verification | Provider | Observed at | Supplied placement evidence |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    lines.extend(
        f"| `{item.observation_id}` | `{_inline(item.normalized_source_url)}` | "
        f"`{_inline(item.normalized_destination_url)}` | "
        f"{item.anchor_classification.classification} / `{_inline(item.anchor_classification.label)}` | "
        f"`{_inline(', '.join(item.rel_attributes) or 'none')}` | {item.backlink_type} | "
        f"{item.verification_status} | `{_inline(item.provider_name)}` | "
        f"{item.observation_timestamp.isoformat()} | "
        f"{_inline(item.placement_context or item.acquisition_method_evidence or item.publisher_evidence or 'none')} |"
        for item in audit.observations
    )
    lines.extend(["", "## Link attributes and anchor classes", ""])
    lines.extend(
        f"- Attribute `{escape(key)}`: {count}"
        for key, count in sorted(audit.summary.attribute_counts.items())
    )
    lines.extend(
        f"- Anchor `{escape(key)}`: {count}"
        for key, count in sorted(audit.summary.anchor_category_counts.items())
    )
    lines.extend(
        [
            "",
            "Exact- and partial-match classes require supplied page-topic or keyword mappings. No universal anchor percentage or ranking benefit is assumed.",
            "",
            "## Snapshot changes",
            "",
        ]
    )
    if audit.snapshot_changes:
        lines.extend(
            f"- **{item.state}** — `{_inline(item.source_page_url)}` "
            f"({', '.join(item.changed_fields) or 'no field changes'}): "
            f"{_inline(item.reason)}"
            for item in audit.snapshot_changes
        )
    else:
        lines.append("No comparable dated snapshots were supplied.")
    lines.extend(["", "## Competitor referring-domain gap candidates", ""])
    if audit.competitor_gaps:
        for gap in audit.competitor_gaps:
            lines.extend(
                [
                    (
                        f"- **`{_inline(gap.referring_domain)}`**; competitor evidence: "
                        f"{', '.join(_inline(name) for name in gap.competitor_names)}; "
                        f"relevance: **{gap.relevance_status}**."
                    ),
                    f"  - Evidence source URLs: {', '.join(f'`{_inline(url)}`' for url in gap.competitor_source_urls)}",
                    f"  - Limitation: {_inline(gap.limitation)}",
                ]
            )
    else:
        lines.append("No competitor backlink records were supplied.")
    lines.extend(["", "## Findings", ""])
    if audit.findings:
        for finding in audit.findings:
            lines.extend(
                [
                    f"### {finding.rule_id}: {_inline(finding.title)}",
                    "",
                    f"- ID: `{finding.finding_id}`",
                    f"- Priority: **{finding.priority}** — {_inline(finding.priority_justification)}",
                    f"- Evidence sufficiency: **{finding.evidence_sufficiency}**",
                    f"- Source URLs: {', '.join(f'`{_inline(url)}`' for url in finding.source_urls)}",
                    f"- Affected destination URLs: {', '.join(f'`{_inline(url)}`' for url in finding.affected_urls)}",
                    f"- Evidence observation: {_inline(finding.observation)}",
                    f"- Next action: {_inline(finding.next_action)}",
                    f"- Acceptance test: {_inline(finding.acceptance_test)}",
                ]
            )
            lines.extend(
                f"- Limitation: {_inline(item)}" for item in finding.limitations
            )
            lines.append("")
    else:
        lines.append("No findings were produced from the supplied records.")
    lines.extend(["", "## Research campaign briefs", ""])
    for campaign in audit.campaign_briefs:
        lines.extend(
            [
                f"### {campaign.category.replace('_', ' ').title()}",
                "",
                f"- Campaign ID: `{campaign.campaign_id}`",
                f"- Evidence status: **{campaign.evidence_status}**",
                f"- Source evidence IDs: {', '.join(f'`{_inline(item)}`' for item in campaign.source_evidence_ids) or 'none; generic template'}",
                f"- Publisher leads supported by supplied evidence: {', '.join(f'`{_inline(item)}`' for item in campaign.publisher_leads) or 'none'}",
                f"- Audience relevance: {_inline(campaign.audience_and_topical_relevance)}",
                f"- Useful content proposal: {_inline(campaign.proposed_useful_content)}",
                f"- Potential destination: {_inline(campaign.potential_destination_url) if campaign.potential_destination_url else 'not specified'}",
                f"- Risks: {'; '.join(_inline(item) for item in campaign.editorial_and_spam_risks)}",
                "- Human approval required; outreach remains a draft.",
                "",
            ]
        )
    lines.extend(["## Limitations and controls", ""])
    lines.extend(f"- {_inline(item)}" for item in audit.limitations)
    return "\n".join(lines) + "\n"


def render_guest_post_plan(audit: BacklinkAuditResponse) -> str:
    campaign = next(
        item for item in audit.campaign_briefs if item.category == "guest_post"
    )
    lines = [
        "# Guest-post research and draft plan",
        "",
        f"- Audit ID: `{audit.audit_id}`",
        f"- Guest-post campaign ID: `{campaign.campaign_id}`",
        f"- Status: **{campaign.evidence_status}**",
        "",
        "> Research plan only. No publisher leads, editorial policies, invitations,",
        "> or successful placements are invented. Any draft requires human approval.",
        "",
        "## Supplied evidence",
        "",
        f"- Evidence observation IDs: {', '.join(f'`{_inline(item)}`' for item in campaign.source_evidence_ids) or 'none; this is a generic strategy template'}",
        f"- Publisher leads: {', '.join(f'`{_inline(item)}`' for item in campaign.publisher_leads) or 'none supplied'}",
        "",
        "## Research brief",
        "",
        f"- Audience and topical relevance: {_inline(campaign.audience_and_topical_relevance)}",
        f"- Useful contribution: {_inline(campaign.proposed_useful_content)}",
        f"- Potential destination page: {_inline(campaign.potential_destination_url) if campaign.potential_destination_url else 'not specified'}",
        f"- Editorial and spam-policy risk: {'; '.join(_inline(item) for item in campaign.editorial_and_spam_risks)}",
        "",
        "## Human review gates",
        "",
        "1. Identify a real publisher independently; verify ownership, audience, current submission policy, and editorial contact from first-party evidence.",
        "2. Confirm topical relevance and that the proposed article is useful without a link-placement obligation.",
        "3. Review originality, factual support, citations, disclosure, privacy, and applicable spam policies.",
        "4. Obtain explicit editorial and legal approval before any outreach; publication and placement must remain publisher-controlled.",
        "5. Verify a placement only through separate direct evidence; never infer it from an import record.",
        "",
        "## Verification tests",
        "",
        "- Assert that no publisher lead is emitted without supplied publisher evidence.",
        "- Assert that every content idea is labeled draft-only and no publication or placement action is available.",
        "- Independently review any eventual draft, publisher policy, disclosures, and source citations.",
        "",
        "## Limitations",
        "",
    ]
    lines.extend(f"- {_inline(item)}" for item in campaign.research_limitations)
    return "\n".join(lines) + "\n"


def write_backlink_reports(
    audit: BacklinkAuditResponse,
    output_dir: Path,
) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = {
        REPORT_JSON: audit.model_dump_json(indent=2) + "\n",
        STRATEGY_REPORT: render_backlink_strategy(audit),
        GUEST_POST_PLAN: render_guest_post_plan(audit),
    }
    paths: dict[str, Path] = {}
    for filename, content in outputs.items():
        destination = output_dir / filename
        destination.write_text(content, encoding="utf-8")
        paths[filename] = destination
    return paths


def render_backlink_csv(audit: BacklinkAuditResponse) -> str:
    """Render optional CSV with spreadsheet formula injection neutralized."""
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(
        [
            "observation_id",
            "source_url",
            "referring_domain",
            "destination_url",
            "anchor_text",
            "anchor_class",
            "rel_attributes",
            "backlink_type",
            "verification_status",
            "provider_name",
            "observed_at",
        ]
    )
    for item in audit.observations:
        row = [
            item.observation_id,
            item.normalized_source_url,
            item.referring_domain,
            item.normalized_destination_url,
            item.anchor_classification.label,
            item.anchor_classification.classification,
            " ".join(item.rel_attributes),
            item.backlink_type,
            item.verification_status,
            item.provider_name,
            item.observation_timestamp.isoformat(),
        ]
        writer.writerow(_spreadsheet_safe(str(value)) for value in row)
    return stream.getvalue()


def _spreadsheet_safe(value: str) -> str:
    candidate = value.lstrip(" \t\r\n\x00\x0b\x0c\x1c\x1d\x1e\x1f\ufeff")
    if candidate.startswith(("=", "+", "-", "@")):
        return "'" + value
    if value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def generate_reports_from_import(
    data: bytes,
    file_format: str,
    audited_at: datetime,
    output_dir: Path,
    *,
    import_timestamp: datetime | None = None,
    engine: BacklinkIntelligenceEngine | None = None,
) -> tuple[BacklinkAuditResponse, dict[str, Path]]:
    selected_engine = engine or BacklinkIntelligenceEngine(
        frozenset(get_settings().backlink_approved_destination_hosts)
    )
    records = parse_backlink_import(
        data,
        file_format,
        import_timestamp=import_timestamp,
        approved_destination_hosts=selected_engine.approved_destination_hosts,
    )
    request = BacklinkAuditRequest(
        audited_at=audited_at,
        observations=records,
    )
    audit = selected_engine.analyze(request)
    return audit, write_backlink_reports(audit, output_dir)


def _inline(value: object) -> str:
    serialized = json.dumps(str(value), ensure_ascii=False)
    return (
        escape(serialized, quote=True)
        .replace("`", "&#96;")
        .replace("|", "&#124;")
        .replace("\n", " ")
    )
