import hashlib
import json
import logging
import math
import time
from collections import defaultdict
from datetime import timedelta
from urllib.parse import urlsplit

from pydantic import ValidationError

from sga.crawler.errors import UrlRejected
from sga.crawler.urls import canonicalize_url
from sga.performance.fold_analysis import analyze_fold_performance
from sga.performance.registry import (
    FIELD_FRESHNESS_WINDOW_DAYS,
    FIELD_METRIC_KEYS,
    LAB_AUDIT_KEYS,
    METRIC_DEFINITIONS,
    METRIC_REGISTRY_VERSION,
)
from sga.performance.schemas import (
    CoreWebVitalMetricAssessment,
    CoreWebVitalName,
    CoreWebVitalsAssessment,
    DeviceStrategy,
    DiagnosticCategory,
    DiagnosticStatus,
    EvidenceCompleteness,
    EvidenceReference,
    FindingStatus,
    MeasurementType,
    MetricAvailability,
    MetricAvailabilityStatus,
    MetricName,
    MetricScope,
    MetricUnit,
    OverallCwvStatus,
    PerformanceAuditMetadata,
    PerformanceAuditRequest,
    PerformanceAuditResponse,
    PerformanceDiagnostic,
    PerformanceEvidenceSource,
    PerformanceFinding,
    PerformanceMetric,
    PerformanceOpportunity,
    fold_page_provenance_issue,
)

logger = logging.getLogger(__name__)
_FIELD_METRICS: tuple[MetricName, ...] = ("lcp", "inp", "cls", "ttfb", "fcp")
_CORE_WEB_VITALS: tuple[CoreWebVitalName, ...] = ("lcp", "inp", "cls")
_LAB_METRICS: tuple[MetricName, ...] = (
    "lcp",
    "inp",
    "cls",
    "ttfb",
    "fcp",
    "tbt",
    "speed_index",
    "performance_score",
)
_DIAGNOSTIC_SPECS: tuple[
    tuple[CoreWebVitalName, DiagnosticCategory, str | None],
    ...,
] = (
    ("lcp", "server_response", "server-response-time"),
    ("lcp", "resource_load_delay", "lcp-discovery-insight"),
    ("lcp", "resource_load_duration", None),
    ("lcp", "element_render_delay", None),
    ("lcp", "image_loading_priority", "priority-hints"),
    ("lcp", "image_delivery", "uses-responsive-images"),
    ("lcp", "render_blocking_resources", "render-blocking-resources"),
    ("lcp", "lcp_element_attribution", "largest-contentful-paint-element"),
    ("lcp", "hero_element_timing", None),
    ("inp", "input_delay", None),
    ("inp", "event_processing_duration", None),
    ("inp", "presentation_delay", None),
    ("inp", "long_main_thread_tasks", "long-tasks"),
    ("inp", "javascript_execution", "bootup-time"),
    ("inp", "interaction_responsiveness", "interaction-to-next-paint"),
    ("inp", "lab_blocking_time", "total-blocking-time"),
    ("cls", "images_without_dimensions", "unsized-images"),
    ("cls", "dynamically_inserted_content", None),
    ("cls", "late_loading_fonts", "font-display"),
    ("cls", "advertisements_or_embeds", None),
    ("cls", "unstable_ui_components", None),
    ("cls", "layout_shift_attribution", "layout-shift-elements"),
)
_DIAGNOSTIC_ACTIONS: dict[DiagnosticCategory, str] = {
    "server_response": (
        "Investigate the recorded lab server-response timing with application "
        "and hosting owners; verify the cause before changing caching or rendering."
    ),
    "resource_load_delay": (
        "Review the recorded LCP resource-discovery audit and verify preload and "
        "discovery behavior for the page."
    ),
    "resource_load_duration": (
        "Review the recorded LCP resource-load diagnostic and verify the resource "
        "transfer conditions before selecting an optimization."
    ),
    "image_loading_priority": (
        "Review the reported priority-hints audit and confirm the actual LCP "
        "request before changing loading priority."
    ),
    "image_delivery": (
        "Review the image-delivery audit and verify the actual LCP resource before "
        "changing image delivery."
    ),
    "render_blocking_resources": (
        "Review the reported render-blocking resources and assess critical "
        "rendering dependencies before changing their loading behavior."
    ),
    "lcp_element_attribution": (
        "Inspect the Lighthouse-reported LCP element and correlate it with a "
        "browser trace before changing the element or its loading behavior."
    ),
    "long_main_thread_tasks": (
        "Inspect the reported lab long-task evidence with interaction traces; "
        "long tasks are not measured INP and do not identify a responsible handler."
    ),
    "javascript_execution": (
        "Review the reported JavaScript execution diagnostic and profile real "
        "interactions before selecting a code-level change."
    ),
    "interaction_responsiveness": (
        "Validate responsiveness with real-user field INP and interaction traces; "
        "a Lighthouse lab diagnostic is not field INP."
    ),
    "lab_blocking_time": (
        "Review the measured Lighthouse blocking-time signal and inspect real "
        "interaction traces; TBT is not an INP substitute."
    ),
    "images_without_dimensions": (
        "Review only the images reported by the diagnostic and measure their "
        "layout impact before deciding whether to reserve dimensions."
    ),
    "late_loading_fonts": (
        "Review the reported font-display diagnostic and confirm that font loading "
        "contributes to shifts before changing font strategy."
    ),
    "layout_shift_attribution": (
        "Inspect the reported layout-shift attribution and confirm it with a "
        "browser or field trace before changing the identified component."
    ),
}


class PerformanceEvidenceError(ValueError):
    """Raised when supplied performance provenance contradicts the audit request."""


class PerformanceEvidenceEngine:
    """Normalizes bounded, caller-supplied performance reports without network access."""

    def analyze(self, request: PerformanceAuditRequest) -> PerformanceAuditResponse:
        started = time.perf_counter()
        metric_records: list[PerformanceMetric] = []
        diagnostic_records: list[PerformanceDiagnostic] = []
        references: list[EvidenceReference] = []
        audited_urls: set[str] = set()
        contradictions: set[str] = set()
        fold_provenance_conflicts: set[str] = set()
        limitations = {
            "Evidence is caller-supplied and was not independently authenticated.",
            "No Lighthouse, PageSpeed, CrUX, website, or Claude service was contacted.",
            "Findings describe measurements only; no optimization recommendation is verified.",
        }

        for source in request.evidence_sources:
            evidence_ref = source.evidence_ref
            try:
                (
                    normalized,
                    embedded_audited_url,
                    source_diagnostics,
                ) = _normalize_source(source, evidence_ref)
            except (KeyError, TypeError, ValueError, ValidationError) as exc:
                raise PerformanceEvidenceError(
                    f"evidence source {source.source_id!r} is malformed: {exc}"
                ) from exc
            metric_records.extend(normalized)
            diagnostic_records.extend(source_diagnostics)
            selected_audited_url = source.audited_url or embedded_audited_url
            reference = _evidence_reference(
                source,
                audited_url=selected_audited_url,
                evidence_ref=evidence_ref,
            )
            references.append(reference)
            if fold_page_provenance_issue(reference) is not None:
                fold_provenance_conflicts.add(source.source_id)
            if selected_audited_url is not None:
                audited_urls.add(selected_audited_url)
            if (
                source.audited_url is not None
                and embedded_audited_url is not None
                and source.audited_url != embedded_audited_url
            ):
                contradictions.add(
                    f"Source {source.source_id} metadata audited_url differs from the URL embedded in its report."
                )
            if source.completeness in {"partial", "truncated", "unknown"}:
                limitations.add(
                    f"Source {source.source_id} declares evidence completeness as {source.completeness}."
                )

        if len(audited_urls) > 1:
            contradictions.add(
                "Evidence sources report different audited/final URLs; no URL was selected as authoritative."
            )

        if request.evidence_sources:
            earliest = min(source.captured_at for source in request.evidence_sources)
            latest = max(source.captured_at for source in request.evidence_sources)
            if latest - earliest > timedelta(days=FIELD_FRESHNESS_WINDOW_DAYS):
                contradictions.add(
                    "Evidence capture timestamps span more than 28 days; source freshness and metric comparability require review."
                )
                limitations.add(
                    "The 28-day check is relative to the newest supplied source timestamp, not a claim of current real-world freshness."
                )

        grouped: dict[
            tuple[MetricName, MetricScope, MeasurementType, DeviceStrategy],
            list[PerformanceMetric],
        ] = defaultdict(list)
        for metric in metric_records:
            grouped[
                (
                    metric.metric_name,
                    metric.scope,
                    metric.measurement_type,
                    metric.device_strategy,
                )
            ].append(metric)

        for device in request.device_strategies:
            for metric_name in _FIELD_METRICS:
                grouped.setdefault((metric_name, "page", "field", device), [])
                grouped.setdefault((metric_name, "origin", "field", device), [])
            for metric_name in _LAB_METRICS:
                grouped.setdefault((metric_name, "page", "lab", device), [])

        availability: list[MetricAvailability] = []
        findings: list[PerformanceFinding] = []
        source_completeness: dict[str, EvidenceCompleteness] = {}
        for source in request.evidence_sources:
            source_completeness[source.source_id] = _validated_completeness(
                source.completeness,
                source.source_id,
            )
        group_statuses: dict[
            tuple[MetricName, MetricScope, MeasurementType, DeviceStrategy],
            MetricAvailabilityStatus,
        ] = {}
        for key in sorted(grouped):
            metric_name, scope, measurement_type, device = key
            observations = grouped[key]
            status, reason, evidence_refs, value = _aggregate_observations(
                observations,
                source_completeness,
            )
            group_statuses[key] = status
            availability.append(
                MetricAvailability(
                    metric_name=metric_name,
                    scope=scope,
                    measurement_type=measurement_type,
                    device_strategy=device,
                    status=status,
                    evidence_refs=evidence_refs,
                    reason=reason,
                )
            )
            findings.append(
                _make_finding(
                    key,
                    status,
                    value,
                    evidence_refs,
                    reason,
                )
            )
            if status == "conflicting":
                contradictions.add(
                    f"Conflicting observations exist for {metric_name}/{scope}/{measurement_type}/{device}."
                )

        overall_status = (
            "conflicting"
            if contradictions
            else _overall_cwv_status(
                request.device_strategies,
                group_statuses,
                findings,
            )
        )
        diagnostics = _complete_diagnostic_coverage(
            request.device_strategies,
            diagnostic_records,
        )
        fold_findings, fold_contradictions, fold_limitations = analyze_fold_performance(
            request, findings, references, fold_provenance_conflicts
        )
        contradictions.update(fold_contradictions)
        limitations.update(fold_limitations)
        if fold_contradictions:
            overall_status = "conflicting"
        cwv_assessments = _cwv_assessments(
            request.device_strategies,
            group_statuses,
            findings,
            metric_records,
        )
        opportunities = _optimization_opportunities(
            request.requested_url,
            audited_urls,
            contradictions,
            findings,
            diagnostics,
        )
        serialized = request.model_dump(mode="json", exclude={"write_reports"})
        evidence_sources = serialized.get("evidence_sources")
        if isinstance(evidence_sources, list):
            for source_payload in evidence_sources:
                if (
                    isinstance(source_payload, dict)
                    and source_payload.get("rendered_page_evidence") is None
                ):
                    source_payload.pop("rendered_page_evidence")
        audit_digest = hashlib.sha256(
            json.dumps(
                serialized,
                ensure_ascii=True,
                allow_nan=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()[:16]
        response = PerformanceAuditResponse(
            audit_id=f"PERF-AUDIT-{audit_digest}",
            requested_url=request.requested_url,
            audited_urls=sorted(audited_urls),
            device_strategies=request.device_strategies,
            metrics=metric_records,
            availability=availability,
            findings=findings,
            cwv_assessments=cwv_assessments,
            diagnostics=diagnostics,
            fold_findings=fold_findings,
            optimization_opportunities=opportunities,
            evidence_references=references,
            contradictions=sorted(contradictions),
            limitations=sorted(limitations),
            metadata=PerformanceAuditMetadata(
                metric_registry_version=METRIC_REGISTRY_VERSION,
                source_count=len(references),
                normalized_metric_count=len(metric_records),
                audited_at=max(
                    (source.captured_at for source in request.evidence_sources),
                    default=None,
                ),
                overall_cwv_status=overall_status,
                next_stage_readiness=(
                    "requires_conflict_resolution"
                    if contradictions
                    else (
                        "requires_more_evidence"
                        if overall_status == "insufficient_data"
                        else "ready_for_next_stage_review"
                    )
                ),
            ),
        )
        logger.info(
            "performance_evidence_audit_completed",
            extra={
                "event": "performance_evidence_audit_completed",
                "source_count": len(references),
                "metric_count": len(metric_records),
                "diagnostic_count": len(diagnostics),
                "opportunity_count": len(opportunities),
                "finding_count": len(findings),
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        return response


def _evidence_reference(
    source: PerformanceEvidenceSource,
    *,
    audited_url: str | None,
    evidence_ref: str,
) -> EvidenceReference:
    return EvidenceReference(
        evidence_ref=evidence_ref,
        source_id=source.source_id,
        source_type=source.source_type,
        requested_url=source.requested_url,
        audited_url=audited_url,
        source_audited_url=source.audited_url,
        device_strategy=source.device_strategy,
        captured_at=source.captured_at,
        source_version=source.source_version,
        completeness=source.completeness,
        raw_evidence=source.raw_evidence,
        rendered_page_evidence=source.rendered_page_evidence,
        provenance_note=(
            "Source identity, capture time, and completeness are caller-supplied; "
            "an audited URL may be extracted from the saved report. The evidence "
            "digest detects record changes but does not authenticate its issuer."
        ),
    )


def _normalize_source(
    source: PerformanceEvidenceSource,
    evidence_ref: str,
) -> tuple[list[PerformanceMetric], str | None, list[PerformanceDiagnostic]]:
    if source.source_type == "lighthouse_json":
        lighthouse = source.raw_evidence
        if "lighthouseResult" in lighthouse:
            raise ValueError(
                "lighthouse_json must contain a Lighthouse result, not a PSI wrapper"
            )
        records, audited_url = _normalize_lighthouse(
            source,
            lighthouse,
            evidence_ref,
        )
        return (
            records,
            audited_url,
            _normalize_lighthouse_diagnostics(source, lighthouse, evidence_ref),
        )
    if source.source_type == "pagespeed_insights_json":
        lighthouse = source.raw_evidence.get("lighthouseResult")
        if not isinstance(lighthouse, dict):
            raise TypeError("PageSpeed response must contain lighthouseResult")
        records, audited_url = _normalize_lighthouse(
            source,
            _json_object(lighthouse, "PageSpeed lighthouseResult"),
            evidence_ref,
        )
        field_records, field_audited_url = _normalize_pagespeed_field(
            source,
            evidence_ref,
        )
        if (
            audited_url is not None
            and field_audited_url is not None
            and audited_url != field_audited_url
        ):
            raise PerformanceEvidenceError(
                "PageSpeed lab and field evidence identify different page URLs"
            )
        return (
            [*records, *field_records],
            audited_url or field_audited_url,
            _normalize_lighthouse_diagnostics(
                source,
                _json_object(lighthouse, "PageSpeed lighthouseResult"),
                evidence_ref,
            ),
        )
    if source.source_type == "crux_json":
        records, audited_url = _normalize_crux(source, evidence_ref)
        return records, audited_url, []
    raise ValueError("unsupported source type")


def _normalize_lighthouse(
    source: PerformanceEvidenceSource,
    lighthouse: dict[str, object],
    evidence_ref: str,
) -> tuple[list[PerformanceMetric], str | None]:
    embedded_requested = lighthouse.get("requestedUrl")
    if embedded_requested is not None:
        _require_same_page(
            source.requested_url, embedded_requested, "Lighthouse requestedUrl"
        )
    embedded_audited = _authorized_embedded_url(
        lighthouse.get("finalUrl"),
        "Lighthouse finalUrl",
    )
    audits = lighthouse.get("audits")
    audit_entries = _json_object(audits, "Lighthouse audits")
    categories_value = lighthouse.get("categories", {})
    categories = (
        _json_object(categories_value, "Lighthouse categories")
        if categories_value is not None
        else {}
    )
    category_value = categories.get("performance", {})
    category = (
        _json_object(category_value, "Lighthouse performance category")
        if category_value is not None
        else {}
    )
    score = category.get("score")
    records: list[PerformanceMetric] = []
    for metric_name in _LAB_METRICS:
        if metric_name == "performance_score":
            score_value = _numeric(score)
            if score_value is None:
                records.append(
                    _metric(
                        source,
                        evidence_ref,
                        metric_name,
                        None,
                        "score_0_to_100",
                        "page",
                        "lab",
                        availability="unavailable",
                        reason="Lighthouse performance category score was not supplied.",
                    )
                )
            elif not 0 <= score_value <= 1:
                raise ValueError("Lighthouse performance score must be between 0 and 1")
            else:
                records.append(
                    _metric(
                        source,
                        evidence_ref,
                        metric_name,
                        score_value * 100,
                        "score_0_to_100",
                        "page",
                        "lab",
                    )
                )
            continue
        audit_key = LAB_AUDIT_KEYS[metric_name]
        audit_value = audit_entries.get(audit_key)
        audit = (
            _json_object(audit_value, f"Lighthouse audit {audit_key}")
            if audit_value is not None
            else None
        )
        raw_value = audit.get("numericValue") if audit is not None else None
        if audit is not None and metric_name != "performance_score":
            _validate_lighthouse_metric_unit(metric_name, audit, audit_key)
        value = _numeric(raw_value)
        if value is not None and value < 0:
            raise ValueError(f"Lighthouse {audit_key} value must be nonnegative")
        if metric_name == "inp" and audit is None:
            reason = "Lighthouse does not provide an INP lab metric in this report."
            availability: MetricAvailabilityStatus = "unsupported"
        elif value is None:
            reason = f"Lighthouse audit {audit_key} is missing a numericValue."
            availability = "unavailable"
        else:
            reason = None
            availability = "available"
        records.append(
            _metric(
                source,
                evidence_ref,
                metric_name,
                value if availability == "available" else None,
                _unit(metric_name),
                "page",
                "lab",
                availability=availability,
                reason=reason,
            )
        )
    return records, embedded_audited


def _normalize_lighthouse_diagnostics(
    source: PerformanceEvidenceSource,
    lighthouse: dict[str, object],
    evidence_ref: str,
) -> list[PerformanceDiagnostic]:
    audits = _json_object(lighthouse.get("audits"), "Lighthouse audits")
    diagnostics: list[PerformanceDiagnostic] = []
    duration_categories: set[DiagnosticCategory] = {
        "server_response",
        "resource_load_delay",
        "resource_load_duration",
        "element_render_delay",
        "lcp_element_attribution",
        "long_main_thread_tasks",
        "javascript_execution",
        "interaction_responsiveness",
        "lab_blocking_time",
    }
    for metric_name, category, audit_id in _DIAGNOSTIC_SPECS:
        source_audit_ids: list[str] = []
        status: DiagnosticStatus = "not_assessed"
        observed_value: float | None = None
        observed_item_count: int | None = None
        explanation = "No compatible Lighthouse diagnostic evidence was supplied."
        if audit_id is not None and audits.get(audit_id) is not None:
            source_audit_ids.append(audit_id)
            audit = _json_object(audits[audit_id], f"Lighthouse audit {audit_id}")
            score_value = audit.get("score")
            score = _strict_nonnegative_numeric(
                score_value,
                f"Lighthouse audit {audit_id} score",
                allow_null=True,
            )
            if score is not None and score > 1:
                raise ValueError(f"Lighthouse audit {audit_id} score must not exceed 1")
            score_display_mode = audit.get("scoreDisplayMode")
            if score_display_mode is not None and not isinstance(
                score_display_mode,
                str,
            ):
                raise TypeError(
                    f"Lighthouse audit {audit_id} scoreDisplayMode must be a string"
                )
            numeric_value = _strict_nonnegative_numeric(
                audit.get("numericValue"),
                f"Lighthouse audit {audit_id} numericValue",
                allow_null=True,
            )
            numeric_unit = audit.get("numericUnit")
            if numeric_unit is not None and not isinstance(numeric_unit, str):
                raise TypeError(
                    f"Lighthouse audit {audit_id} numericUnit must be a string"
                )
            details_value = audit.get("details")
            details = (
                _json_object(details_value, f"Lighthouse audit {audit_id} details")
                if details_value is not None
                else {}
            )
            items_value = details.get("items")
            item_count: int | None = None
            if items_value is not None:
                if not isinstance(items_value, list):
                    raise TypeError(
                        f"Lighthouse audit {audit_id} details.items must be an array"
                    )
                if len(items_value) > 1000:
                    raise ValueError(
                        f"Lighthouse audit {audit_id} contains too many diagnostic items"
                    )
                if any(not isinstance(item, dict) for item in items_value):
                    raise TypeError(
                        f"Lighthouse audit {audit_id} items must be objects"
                    )
                item_count = len(items_value)
            if (
                category in duration_categories
                and numeric_unit in {"millisecond", "ms"}
            ) or (category == "server_response" and numeric_unit is None):
                observed_value = numeric_value
            observed_item_count = item_count
            comparable_score = (
                score_display_mode in {None, "numeric", "binary"} and score is not None
            )
            if comparable_score and score is not None and score < 1:
                status = "candidate"
                explanation = (
                    "The supplied Lighthouse audit recorded an opportunity signal; "
                    "this lab evidence does not prove the cause of the field metric."
                )
            elif (
                observed_value is not None
                or (item_count is not None and item_count > 0)
                or comparable_score
            ):
                status = "observed"
                explanation = (
                    "Compatible Lighthouse diagnostic data was supplied; it does "
                    "not by itself establish a field cause."
                )
            else:
                explanation = (
                    "The Lighthouse audit was present but supplied no compatible "
                    "score, timing value, or structured diagnostic items."
                )
        diagnostic_id = _stable_diagnostic_id(
            metric_name,
            category,
            source.device_strategy,
            source.source_id,
            source_audit_ids,
            evidence_ref,
        )
        diagnostics.append(
            PerformanceDiagnostic(
                diagnostic_id=diagnostic_id,
                metric_name=metric_name,
                category=category,
                status=status,
                scope="page",
                measurement_type="lab",
                device_strategy=source.device_strategy,
                source_ids=[source.source_id],
                source_audit_ids=source_audit_ids,
                evidence_refs=[evidence_ref],
                observed_value=observed_value,
                unit="ms" if observed_value is not None else None,
                observed_item_count=observed_item_count,
                explanation=explanation,
                limitations=[
                    "Caller-supplied Lighthouse data is not independently authenticated.",
                    "Lab diagnostics do not prove a field metric's cause.",
                ],
            )
        )
    return diagnostics


def _normalize_pagespeed_field(
    source: PerformanceEvidenceSource,
    evidence_ref: str,
) -> tuple[list[PerformanceMetric], str | None]:
    root = source.raw_evidence
    requested = root.get("id")
    if requested is not None:
        _require_same_page(source.requested_url, requested, "PageSpeed response id")
    loading = root.get("loadingExperience")
    origin_loading = root.get("originLoadingExperience")
    records: list[PerformanceMetric] = []
    for scope_value, section in (("page", loading), ("origin", origin_loading)):
        scope = _validated_metric_scope(scope_value)
        section_object = (
            _json_object(section, f"PageSpeed {scope} loading experience")
            if section is not None
            else None
        )
        if section_object is not None:
            evidence_id = section_object.get("id")
            if evidence_id is not None:
                if scope == "page":
                    _require_same_page(
                        source.requested_url,
                        evidence_id,
                        "PageSpeed page CrUX id",
                        alternate_urls=(source.audited_url,),
                    )
                else:
                    _require_same_origin(
                        source.requested_url,
                        evidence_id,
                        "PageSpeed origin CrUX id",
                        alternate_urls=(source.audited_url,),
                    )
        metrics_value = (
            section_object.get("metrics", {}) if section_object is not None else {}
        )
        metrics = _json_object(metrics_value, f"PageSpeed {scope} metrics")
        for metric_name in _FIELD_METRICS:
            metric_key = FIELD_METRIC_KEYS[metric_name]
            metric_value = metrics.get(metric_key)
            metric_data = (
                _json_object(metric_value, f"PageSpeed metric {metric_key}")
                if metric_value is not None
                else None
            )
            raw_value = (
                metric_data.get("percentile") if metric_data is not None else None
            )
            value = _numeric(raw_value)
            if value is not None and value < 0:
                raise ValueError(
                    f"PageSpeed field metric {metric_key} must be nonnegative"
                )
            if value is None:
                reason = f"PageSpeed {scope} CrUX metric {metric_key} is unavailable."
                status: MetricAvailabilityStatus = "unavailable"
            else:
                reason = None
                status = "available"
            records.append(
                _metric(
                    source,
                    evidence_ref,
                    metric_name,
                    value if status == "available" else None,
                    _unit(metric_name),
                    scope,
                    "field",
                    availability=status,
                    percentile=75,
                    reason=reason,
                )
            )
    return records, None


def _normalize_crux(
    source: PerformanceEvidenceSource,
    evidence_ref: str,
) -> tuple[list[PerformanceMetric], str | None]:
    record_value = source.raw_evidence.get("record", source.raw_evidence)
    record = _json_object(record_value, "CrUX report record")
    key = _json_object(record.get("key", {}), "CrUX record key")
    metrics = _json_object(record.get("metrics", {}), "CrUX record metrics")
    page_url = key.get("url")
    origin_url = key.get("origin")
    if page_url is not None:
        validated_page_url = _canonicalize_performance_url(
            page_url,
            "CrUX page key",
        )
        _require_same_page(
            source.requested_url,
            validated_page_url,
            "CrUX page key",
            alternate_urls=(source.audited_url,),
        )
        scope = _validated_metric_scope("page")
        effective_url = validated_page_url
    elif origin_url is not None:
        _require_same_origin(source.requested_url, origin_url, "CrUX origin key")
        scope = _validated_metric_scope("origin")
        effective_url = None
    else:
        raise ValueError("CrUX record key must identify either a page URL or origin")
    records: list[PerformanceMetric] = []
    for metric_name in _FIELD_METRICS:
        metric_value = metrics.get(FIELD_METRIC_KEYS[metric_name])
        metric_data = (
            _json_object(metric_value, f"CrUX metric {metric_name}")
            if metric_value is not None
            else None
        )
        percentile_data = (
            metric_data.get("percentiles") if metric_data is not None else None
        )
        percentile_object = (
            _json_object(percentile_data, f"CrUX {metric_name} percentiles")
            if percentile_data is not None
            else None
        )
        raw_value = (
            percentile_object.get("p75") if percentile_object is not None else None
        )
        value = _numeric(raw_value)
        if value is not None and value < 0:
            raise ValueError(f"CrUX metric {metric_name} must be nonnegative")
        status: MetricAvailabilityStatus = (
            "available" if value is not None else "unavailable"
        )
        records.append(
            _metric(
                source,
                evidence_ref,
                metric_name,
                value,
                _unit(metric_name),
                scope,
                "field",
                availability=status,
                percentile=75,
                reason=None
                if value is not None
                else f"CrUX {metric_name} p75 was not supplied.",
            )
        )
    return records, effective_url


def _metric(
    source: PerformanceEvidenceSource,
    evidence_ref: str,
    name: MetricName,
    value: float | None,
    unit: MetricUnit,
    scope: MetricScope,
    measurement_type: MeasurementType,
    *,
    availability: MetricAvailabilityStatus = "available",
    percentile: int | None = None,
    reason: str | None = None,
) -> PerformanceMetric:
    return PerformanceMetric(
        metric_name=name,
        value=value,
        unit=unit,
        scope=scope,
        measurement_type=measurement_type,
        percentile=percentile,
        availability=availability,
        device_strategy=source.device_strategy,
        source_id=source.source_id,
        evidence_ref=evidence_ref,
        captured_at=source.captured_at,
        reason=reason,
    )


def _aggregate_observations(
    observations: list[PerformanceMetric],
    source_completeness: dict[
        str,
        EvidenceCompleteness,
    ],
) -> tuple[MetricAvailabilityStatus, str | None, list[str], float | None]:
    available = [
        record for record in observations if record.availability == "available"
    ]
    refs = sorted({record.evidence_ref for record in observations})
    if not observations or not available:
        reasons = sorted({record.reason for record in observations if record.reason})
        return (
            (
                "unsupported"
                if observations
                and all(record.availability == "unsupported" for record in observations)
                else "unavailable"
            ),
            "; ".join(reasons)
            if reasons
            else "No evidence was supplied for this metric.",
            refs,
            None,
        )
    values = {record.value for record in available}
    if (
        observations[0].measurement_type == "field"
        and observations[0].metric_name in _CORE_WEB_VITALS
    ):
        percentiles = {record.percentile for record in available}
        if len(percentiles) > 1:
            return (
                "conflicting",
                "Field observations use different percentiles and cannot be compared.",
                refs,
                None,
            )
    timestamps = [record.captured_at for record in available]
    if len(values) > 1:
        return (
            "conflicting",
            "Supplied sources report different values; no value was selected.",
            refs,
            None,
        )
    complete_records = [
        record
        for record in available
        if source_completeness.get(record.source_id) == "complete"
    ]
    if not complete_records:
        return (
            "unavailable",
            "Metric values were supplied only by evidence sources not marked complete.",
            refs,
            None,
        )
    if (
        observations[0].measurement_type == "field"
        and observations[0].metric_name in _CORE_WEB_VITALS
        and any(record.percentile != 75 for record in complete_records)
    ):
        return (
            "unavailable",
            "Core Web Vitals classifications require field p75 evidence.",
            refs,
            None,
        )
    timestamps = [record.captured_at for record in complete_records]
    if timestamps and max(timestamps) - min(timestamps) > timedelta(
        days=FIELD_FRESHNESS_WINDOW_DAYS
    ):
        return (
            "conflicting",
            "Metric observations were captured more than 28 days apart; review their comparability.",
            refs,
            None,
        )
    complete_refs = sorted({record.evidence_ref for record in complete_records})
    return "available", None, complete_refs, complete_records[0].value


def _complete_diagnostic_coverage(
    devices: list[DeviceStrategy],
    diagnostics: list[PerformanceDiagnostic],
) -> list[PerformanceDiagnostic]:
    completed = list(diagnostics)
    present = {
        (item.metric_name, item.category, item.device_strategy) for item in diagnostics
    }
    for device in devices:
        for metric_name, category, _ in _DIAGNOSTIC_SPECS:
            key = (metric_name, category, device)
            if key in present:
                continue
            completed.append(
                PerformanceDiagnostic(
                    diagnostic_id=_stable_diagnostic_id(
                        metric_name,
                        category,
                        device,
                        "",
                        [],
                        "",
                    ),
                    metric_name=metric_name,
                    category=category,
                    status="not_assessed",
                    scope="page",
                    measurement_type="lab",
                    device_strategy=device,
                    source_ids=[],
                    source_audit_ids=[],
                    evidence_refs=[],
                    explanation=(
                        "No compatible saved Lighthouse diagnostic source was supplied."
                    ),
                    limitations=[
                        "A diagnostic not being assessed is not evidence of good performance."
                    ],
                )
            )
    return sorted(
        completed,
        key=lambda item: (
            item.device_strategy,
            item.metric_name,
            item.category,
            item.source_ids,
        ),
    )


def _cwv_assessments(
    devices: list[DeviceStrategy],
    statuses: dict[
        tuple[MetricName, MetricScope, MeasurementType, DeviceStrategy],
        MetricAvailabilityStatus,
    ],
    findings: list[PerformanceFinding],
    metric_records: list[PerformanceMetric],
) -> list[CoreWebVitalsAssessment]:
    result: list[CoreWebVitalsAssessment] = []
    for scope in ("page", "origin"):
        for device in devices:
            selected_findings = [
                next(
                    (
                        item
                        for item in findings
                        if item.metric_name == metric_name
                        and item.scope == scope
                        and item.measurement_type == "field"
                        and item.device_strategy == device
                    ),
                    None,
                )
                for metric_name in _CORE_WEB_VITALS
            ]
            metric_assessments: list[CoreWebVitalMetricAssessment] = []
            for metric_name, finding in zip(
                _CORE_WEB_VITALS,
                selected_findings,
                strict=True,
            ):
                availability = statuses.get(
                    (metric_name, scope, "field", device),
                    "unavailable",
                )
                percentile = (
                    next(
                        (
                            metric.percentile
                            for metric in metric_records
                            if metric.metric_name == metric_name
                            and metric.scope == scope
                            and metric.measurement_type == "field"
                            and metric.device_strategy == device
                            and metric.availability == "available"
                        ),
                        None,
                    )
                    if availability == "available"
                    else None
                )
                metric_assessments.append(
                    CoreWebVitalMetricAssessment(
                        metric_name=metric_name,
                        status=(
                            _classify_cwv_value(metric_name, finding.value)
                            if scope == "origin"
                            and availability == "available"
                            and finding is not None
                            and finding.value is not None
                            else (
                                finding.status if finding is not None else "unavailable"
                            )
                        ),
                        availability=availability,
                        value=finding.value if finding is not None else None,
                        unit=METRIC_DEFINITIONS[metric_name].unit,
                        percentile=percentile,
                        evidence_refs=finding.evidence_refs if finding else [],
                        reason=(
                            finding.explanation
                            if finding is not None
                            else "No eligible field observation was supplied."
                        ),
                    )
                )
            assessment_status = _aggregate_cwv_assessment(metric_assessments)
            available_count = sum(
                metric.availability == "available" for metric in metric_assessments
            )
            explanation = (
                "Page-level field p75 evidence is required; origin observations are "
                "not substituted for page observations."
                if scope == "page"
                else (
                    "Origin-level field p75 evidence is contextual and is kept "
                    "separate from the page-level assessment."
                )
            )
            result.append(
                CoreWebVitalsAssessment(
                    scope=scope,
                    device_strategy=device,
                    status=assessment_status,
                    available_metric_count=available_count,
                    metrics=metric_assessments,
                    explanation=explanation,
                )
            )
    return result


def _classify_cwv_value(
    metric_name: CoreWebVitalName,
    value: float | None,
) -> FindingStatus:
    if value is None:
        return "unavailable"
    definition = METRIC_DEFINITIONS[metric_name]
    if definition.good_max is None or definition.poor_min is None:
        raise ValueError("Core Web Vitals registry thresholds are incomplete")
    if value <= definition.good_max:
        return "good"
    if value > definition.poor_min:
        return "poor"
    return "needs_improvement"


def _aggregate_cwv_assessment(
    metrics: list[CoreWebVitalMetricAssessment],
) -> OverallCwvStatus:
    if any(metric.availability == "conflicting" for metric in metrics):
        return "conflicting"
    if any(metric.availability != "available" for metric in metrics):
        return "insufficient_data"
    if any(metric.status == "poor" for metric in metrics):
        return "poor"
    if any(metric.status == "needs_improvement" for metric in metrics):
        return "needs_improvement"
    return "good"


def _optimization_opportunities(
    requested_url: str,
    audited_urls: set[str],
    contradictions: set[str],
    findings: list[PerformanceFinding],
    diagnostics: list[PerformanceDiagnostic],
) -> list[PerformanceOpportunity]:
    if contradictions:
        return []
    affected_url = next(iter(audited_urls)) if len(audited_urls) == 1 else requested_url
    opportunities: list[PerformanceOpportunity] = []
    for finding in findings:
        if (
            finding.scope != "page"
            or finding.measurement_type != "field"
            or finding.metric_name not in _CORE_WEB_VITALS
            or finding.status not in {"poor", "needs_improvement"}
        ):
            continue
        supporting = [
            item
            for item in diagnostics
            if item.metric_name == finding.metric_name
            and item.device_strategy == finding.device_strategy
            and item.status in {"candidate", "observed"}
            and item.category in _DIAGNOSTIC_ACTIONS
        ]
        if not supporting:
            continue
        diagnostic_ids = sorted({item.diagnostic_id for item in supporting})
        evidence_refs = sorted(
            {
                *finding.evidence_refs,
                *(ref for item in supporting for ref in item.evidence_refs),
            }
        )
        actions = sorted({_DIAGNOSTIC_ACTIONS[item.category] for item in supporting})
        observed_problem = (
            f"Supplied page-level field p75 {finding.metric_name.upper()} is "
            f"{finding.value:g} {finding.unit} ({finding.status.replace('_', ' ')})."
        )
        supporting_text = " ".join(sorted({item.explanation for item in supporting}))
        proposed_action = " ".join(actions)
        limitations = sorted(
            {
                *(limitation for item in supporting for limitation in item.limitations),
                "The field measurement and lab diagnostic are separate observations; causality is not established.",
                "Human review and an equivalent follow-up field measurement are required.",
            }
        )
        acceptance_test = {
            "lcp": (
                "After any reviewed change, compare page-level mobile/desktop CrUX "
                "LCP p75 over comparable collection windows; do not claim success "
                "from Lighthouse alone."
            ),
            "inp": (
                "After any reviewed change, compare real-user page-level INP p75 "
                "over comparable collection windows; Lighthouse TBT is not an "
                "acceptance substitute."
            ),
            "cls": (
                "After any reviewed change, compare real-user page-level CLS p75 "
                "over comparable collection windows and verify layout-shift attribution."
            ),
        }[finding.metric_name]
        digest = hashlib.sha256(
            "\0".join(
                (
                    affected_url,
                    finding.finding_id,
                    *diagnostic_ids,
                    *evidence_refs,
                    proposed_action,
                )
            ).encode("utf-8")
        ).hexdigest()[:16]
        opportunities.append(
            PerformanceOpportunity(
                opportunity_id=f"PERF-OPP-{digest}",
                affected_url=affected_url,
                device_strategy=finding.device_strategy,
                metric_name=finding.metric_name,
                finding_id=finding.finding_id,
                evidence_refs=evidence_refs,
                diagnostic_ids=diagnostic_ids,
                observed_problem=observed_problem,
                supporting_diagnostic_evidence=supporting_text,
                proposed_action=proposed_action,
                confidence="low",
                limitations=limitations,
                suggested_acceptance_test=acceptance_test,
            )
        )
    return sorted(opportunities, key=lambda item: item.opportunity_id)


def _make_finding(
    key: tuple[MetricName, MetricScope, MeasurementType, DeviceStrategy],
    availability: MetricAvailabilityStatus,
    value: float | None,
    evidence_refs: list[str],
    reason: str | None,
) -> PerformanceFinding:
    name, scope, measurement_type, device = key
    if availability == "conflicting":
        status: FindingStatus = "conflicting"
        explanation = (
            reason or "Conflicting supplied observations require human review."
        )
        title = f"Conflicting {METRIC_DEFINITIONS[name].name} evidence"
    elif availability != "available":
        status = "unavailable"
        explanation = reason or "Required supplied evidence is unavailable."
        title = f"{METRIC_DEFINITIONS[name].name} unavailable"
    elif measurement_type != "field" or scope != "page" or name not in _CORE_WEB_VITALS:
        status = "not_assessed"
        explanation = (
            "This observation is retained as diagnostic evidence; no universal "
            "pass threshold is applied to this measurement."
        )
        title = f"{METRIC_DEFINITIONS[name].name} observed"
    else:
        definition = METRIC_DEFINITIONS[name]
        if value is None or definition.good_max is None or definition.poor_min is None:
            raise ValueError("Core Web Vitals registry thresholds are incomplete")
        if value <= definition.good_max:
            status = "good"
            explanation = f"The supplied p75 value is at or below {definition.good_max:g} {definition.unit}, the versioned good threshold."
        elif value > definition.poor_min:
            status = "poor"
            explanation = f"The supplied p75 value is above {definition.poor_min:g} {definition.unit}, the versioned poor threshold."
        else:
            status = "needs_improvement"
            explanation = (
                f"The supplied p75 value is above {definition.good_max:g} "
                f"and at or below {definition.poor_min:g} {definition.unit}."
            )
        title = f"{definition.name}: {status.replace('_', ' ')}"
    stable_id = hashlib.sha256(
        "\0".join(
            (
                name,
                scope,
                measurement_type,
                device,
                status,
                ",".join(evidence_refs),
                "" if value is None else repr(value),
            )
        ).encode("utf-8")
    ).hexdigest()[:16]
    return PerformanceFinding(
        finding_id=f"PERF-{stable_id}",
        metric_name=name,
        scope=scope,
        measurement_type=measurement_type,
        device_strategy=device,
        status=status,
        value=value,
        unit=METRIC_DEFINITIONS[name].unit,
        threshold_version=METRIC_REGISTRY_VERSION,
        evidence_refs=evidence_refs,
        title=title,
        explanation=explanation,
        human_review_required=status
        in {"conflicting", "poor", "needs_improvement", "unavailable"},
    )


def _overall_cwv_status(
    devices: list[DeviceStrategy],
    statuses: dict[
        tuple[MetricName, MetricScope, MeasurementType, DeviceStrategy],
        MetricAvailabilityStatus,
    ],
    findings: list[PerformanceFinding],
    *,
    scope: MetricScope = "page",
) -> OverallCwvStatus:
    required = [
        statuses.get((name, scope, "field", device), "unavailable")
        for device in devices
        for name in _CORE_WEB_VITALS
    ]
    if any(status == "conflicting" for status in required):
        return "conflicting"
    if any(status != "available" for status in required):
        return "insufficient_data"
    cwv = [
        item
        for item in findings
        if item.scope == scope
        and item.measurement_type == "field"
        and item.metric_name in _CORE_WEB_VITALS
        and item.device_strategy in devices
    ]
    if any(item.status == "poor" for item in cwv):
        return "poor"
    if any(item.status == "needs_improvement" for item in cwv):
        return "needs_improvement"
    return "good"


def _authorized_embedded_url(value: object, label: str) -> str | None:
    if value is None:
        return None
    return _canonicalize_performance_url(value, label)


def _canonicalize_performance_url(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a URL string")
    try:
        return canonicalize_url(value)
    except UrlRejected as exc:
        raise PerformanceEvidenceError(f"{label} is not an authorized URL") from exc


def _validated_metric_scope(value: object) -> MetricScope:
    if value == "page":
        return "page"
    if value == "origin":
        return "origin"
    raise ValueError("metric scope must be 'page' or 'origin'")


def _validated_completeness(
    value: object,
    source_id: str,
) -> EvidenceCompleteness:
    if value == "complete":
        return "complete"
    if value == "partial":
        return "partial"
    if value == "truncated":
        return "truncated"
    if value == "unknown":
        return "unknown"
    raise PerformanceEvidenceError(
        f"evidence source {source_id!r} has an invalid completeness value"
    )


def _require_same_page(
    expected: str,
    actual: object,
    label: str,
    *,
    alternate_urls: tuple[str | None, ...] = (),
) -> None:
    if not isinstance(actual, str):
        raise TypeError(f"{label} must be a URL string")
    actual_url = _authorized_embedded_url(actual, label)
    if actual_url not in {
        expected,
        *(url for url in alternate_urls if url is not None),
    }:
        raise PerformanceEvidenceError(f"{label} does not match the requested page URL")


def _require_same_origin(
    expected: str,
    actual: object,
    label: str,
    *,
    alternate_urls: tuple[str | None, ...] = (),
) -> None:
    if not isinstance(actual, str):
        raise TypeError(f"{label} must be an origin URL string")
    parsed_actual = urlsplit(actual)
    if (
        parsed_actual.path not in {"", "/"}
        or parsed_actual.query
        or parsed_actual.fragment
    ):
        raise PerformanceEvidenceError(
            f"{label} must identify an origin, not a page path"
        )
    actual_origin = _authorized_embedded_url(actual, label)
    actual_parts = urlsplit(actual_origin or "")
    candidate_origins = {(urlsplit(expected).scheme, urlsplit(expected).netloc)}
    candidate_origins.update(
        (urlsplit(url).scheme, urlsplit(url).netloc)
        for url in alternate_urls
        if url is not None
    )
    if (actual_parts.scheme, actual_parts.netloc) not in candidate_origins:
        raise PerformanceEvidenceError(
            f"{label} does not belong to the requested origin"
        )


def _numeric(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        converted = float(value)
    except OverflowError:
        return None
    return converted if math.isfinite(converted) else None


def _strict_nonnegative_numeric(
    value: object,
    label: str,
    *,
    allow_null: bool,
) -> float | None:
    if value is None and allow_null:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a finite nonnegative number")
    try:
        converted = float(value)
    except OverflowError as exc:
        raise ValueError(f"{label} must be finite") from exc
    if not math.isfinite(converted) or converted < 0:
        raise ValueError(f"{label} must be finite and nonnegative")
    return converted


def _validate_lighthouse_metric_unit(
    metric_name: MetricName,
    audit: dict[str, object],
    audit_id: str,
) -> None:
    if audit.get("numericValue") is None:
        return
    numeric_unit = audit.get("numericUnit")
    if numeric_unit is None:
        return
    if not isinstance(numeric_unit, str):
        raise TypeError(f"Lighthouse audit {audit_id} numericUnit must be a string")
    valid_units = {"unitless"} if metric_name == "cls" else {"millisecond", "ms"}
    if numeric_unit not in valid_units:
        expected = "unitless" if metric_name == "cls" else "milliseconds"
        raise ValueError(f"Lighthouse {audit_id} numericUnit must represent {expected}")


def _stable_diagnostic_id(
    metric_name: CoreWebVitalName,
    category: DiagnosticCategory,
    device: DeviceStrategy,
    source_id: str,
    source_audit_ids: list[str],
    evidence_ref: str,
) -> str:
    digest = hashlib.sha256(
        "\0".join(
            (
                metric_name,
                category,
                device,
                source_id,
                ",".join(source_audit_ids),
                evidence_ref,
            )
        ).encode("utf-8")
    ).hexdigest()[:16]
    return f"PERF-DIAG-{digest}"


def _unit(metric_name: MetricName) -> MetricUnit:
    return METRIC_DEFINITIONS[metric_name].unit


def _json_object(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError(f"{label} must be an object")
    result: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise TypeError(f"{label} object keys must be strings")
        result[key] = item
    return result
