import json
import os
import secrets
import stat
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
        f"- Semantic analysis: {audit.semantic_analysis_status}",
        (
            f"- Semantic model: {audit.semantic_model.tier} / "
            f"{audit.semantic_model.model_id} / effort {audit.semantic_model.effort}; "
            f"estimated cost ${audit.semantic_model.estimated_cost_usd:.8f}; "
            f"reconciled cost "
            f"{'unavailable' if audit.semantic_model.reconciled_cost_usd is None else f'${audit.semantic_model.reconciled_cost_usd:.8f}'}"
            if audit.semantic_model is not None
            else "- Semantic model: not used"
        ),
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
    lines.extend(["## Claude semantic advisories", ""])
    if not audit.semantic_findings:
        lines.extend(["No validated Claude advisories were returned.", ""])
    for item in audit.semantic_findings:
        lines.extend(
            [
                f"### {_inline(item.finding_type)} — `{_inline(item.finding_id)}`",
                "",
                f"- Candidate/page: `{_inline(item.candidate_id)}` / `{_inline(str(item.competitor_page_url))}`",
                f"- Advisory: {_inline(item.summary)}",
                f"- Human-reviewed action: {_inline(item.recommendation)}",
                f"- Evidence references: {_inline(', '.join(item.evidence_refs))}",
                f"- Confidence: {item.confidence:.2f}; human review required: {item.human_review_required}",
                f"- Limitations: {_inline('; '.join(item.limitations))}",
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
        f"- Optional Claude analysis: {_semantic_metadata_line(audit)}",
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
        f"- Optional Claude analysis: {_semantic_metadata_line(audit)}",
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
                f"- Priority evidence: {_inline(', '.join(item.priority_evidence_refs)) or 'not supplied'}",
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
    lines.extend(["## Claude semantic advisories", ""])
    if not audit.semantic_findings:
        lines.extend(["No validated Claude advisories were returned.", ""])
    for item in audit.semantic_findings:
        lines.extend(
            [
                f"### {_inline(item.finding_type)} — `{_inline(item.finding_id)}`",
                "",
                f"- Candidate/page: `{_inline(item.candidate_id)}` / `{_inline(str(item.competitor_page_url))}`",
                f"- Advisory: {_inline(item.summary)}",
                f"- Human-reviewed action: {_inline(item.recommendation)}",
                f"- Evidence references: {_inline(', '.join(item.evidence_refs))}",
                f"- Confidence: {item.confidence:.2f}; human review required: {item.human_review_required}",
                "",
            ]
        )
    lines.extend(_limitations(audit))
    return "\n".join(lines)


def write_reports(
    audit: CompetitorAuditResponse,
    output_dir: Path,
    *,
    approved_root: Path | None = None,
) -> dict[str, Path]:
    if approved_root is None:
        raise ValueError("An explicitly configured report output root is required")
    root = approved_root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("The configured report output root must be a directory")
    relative_output = _validated_relative_output(root, output_dir)
    rendered = {
        AUDIT_JSON: render_audit_json(audit),
        COMPARISON_REPORT: render_comparison_report(audit),
        SEMANTIC_GAP_REPORT: render_semantic_gap_report(audit),
        OPPORTUNITY_PLAN: render_opportunity_plan(audit),
    }
    root_fd = _open_directory_chain(root)
    try:
        output_fd = _open_output_directory(root_fd, relative_output)
        try:
            for name, content in rendered.items():
                _write_report_file(output_fd, name, content.encode("utf-8"))
        finally:
            os.close(output_fd)
    finally:
        os.close(root_fd)
    destination = root.joinpath(*relative_output)
    return {name: destination / name for name in rendered}


def _validated_relative_output(root: Path, output_dir: Path) -> tuple[str, ...]:
    if ".." in output_dir.parts:
        raise ValueError("Report output path cannot contain parent traversal")
    if output_dir.is_absolute():
        try:
            relative = output_dir.relative_to(root)
        except ValueError as exc:
            raise ValueError(
                "Report output path must be within the configured report root"
            ) from exc
    else:
        relative = output_dir
    if any(part in {"", ".", ".."} for part in relative.parts):
        raise ValueError("Report output path contains an unsafe component")
    return relative.parts


def _open_directory_chain(path: Path) -> int:
    if not hasattr(os, "O_NOFOLLOW"):
        raise RuntimeError("Safe report writing requires O_NOFOLLOW support")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(path.anchor, flags)
    try:
        for component in path.parts[1:]:
            next_descriptor = os.open(
                component,
                flags,
                dir_fd=descriptor,
            )
            os.close(descriptor)
            descriptor = next_descriptor
        if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
            raise ValueError("The configured report output root is not a directory")
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _open_output_directory(root_fd: int, components: tuple[str, ...]) -> int:
    descriptor = os.dup(root_fd)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        for component in components:
            try:
                os.mkdir(component, mode=0o700, dir_fd=descriptor)
            except FileExistsError:
                pass
            next_descriptor = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
        if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
            raise ValueError("Report output destination is not a directory")
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _write_report_file(directory_fd: int, name: str, content: bytes) -> None:
    temporary_name = f".{name}.{secrets.token_hex(16)}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    descriptor = os.open(temporary_name, flags, 0o600, dir_fd=directory_fd)
    try:
        offset = 0
        while offset < len(content):
            written = os.write(descriptor, content[offset:])
            if written <= 0:
                raise OSError("Report file write made no forward progress")
            offset += written
        os.fsync(descriptor)
    except BaseException:
        os.close(descriptor)
        try:
            os.unlink(temporary_name, dir_fd=directory_fd)
        except FileNotFoundError:
            pass
        raise
    else:
        os.close(descriptor)
    try:
        os.replace(
            temporary_name,
            name,
            src_dir_fd=directory_fd,
            dst_dir_fd=directory_fd,
        )
    except BaseException:
        try:
            os.unlink(temporary_name, dir_fd=directory_fd)
        except FileNotFoundError:
            pass
        raise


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


def _semantic_metadata_line(audit: CompetitorAuditResponse) -> str:
    if audit.semantic_model is None:
        return _inline(audit.semantic_analysis_status)
    model = audit.semantic_model
    reconciled = (
        "unavailable"
        if model.reconciled_cost_usd is None
        else f"${model.reconciled_cost_usd:.8f}"
    )
    return _inline(
        f"{audit.semantic_analysis_status}; {model.tier}; {model.model_id}; "
        f"effort={model.effort}; estimated=${model.estimated_cost_usd:.8f}; "
        f"reconciled={reconciled}"
    )
