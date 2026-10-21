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
from sga.performance.registry import (
    FIELD_FRESHNESS_WINDOW_DAYS,
    FIELD_METRIC_KEYS,
    LAB_AUDIT_KEYS,
    METRIC_DEFINITIONS,
    METRIC_REGISTRY_VERSION,
)
from sga.performance.schemas import (
    DeviceStrategy,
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
    PerformanceEvidenceSource,
    PerformanceFinding,
    PerformanceMetric,
)

logger = logging.getLogger(__name__)
_FIELD_METRICS: tuple[MetricName, ...] = ("lcp", "inp", "cls", "ttfb", "fcp")
_CORE_WEB_VITALS: tuple[MetricName, ...] = ("lcp", "inp", "cls")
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


class PerformanceEvidenceError(ValueError):
    """Raised when supplied performance provenance contradicts the audit request."""


class PerformanceEvidenceEngine:
    """Normalizes bounded, caller-supplied performance reports without network access."""

    def analyze(self, request: PerformanceAuditRequest) -> PerformanceAuditResponse:
        started = time.perf_counter()
        metric_records: list[PerformanceMetric] = []
        references: list[EvidenceReference] = []
        audited_urls: set[str] = set()
        contradictions: set[str] = set()
        limitations = {
            "Evidence is caller-supplied and was not independently authenticated.",
            "No Lighthouse, PageSpeed, CrUX, website, or Claude service was contacted.",
            "Findings describe measurements only; no optimization recommendation is verified.",
        }

        for source in request.evidence_sources:
            try:
                normalized, embedded_audited_url = _normalize_source(source)
            except (KeyError, TypeError, ValueError, ValidationError) as exc:
                raise PerformanceEvidenceError(
                    f"evidence source {source.source_id!r} is malformed: {exc}"
                ) from exc
            metric_records.extend(normalized)
            selected_audited_url = source.audited_url or embedded_audited_url
            references.append(
                _evidence_reference(
                    source,
                    audited_url=selected_audited_url,
                )
            )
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
        serialized = request.model_dump(mode="json", exclude={"write_reports"})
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
                "finding_count": len(findings),
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        return response


def _evidence_reference(
    source: PerformanceEvidenceSource,
    *,
    audited_url: str | None,
) -> EvidenceReference:
    return EvidenceReference(
        evidence_ref=source.evidence_ref,
        source_id=source.source_id,
        source_type=source.source_type,
        requested_url=source.requested_url,
        audited_url=audited_url,
        device_strategy=source.device_strategy,
        captured_at=source.captured_at,
        source_version=source.source_version,
        completeness=source.completeness,
        raw_evidence=source.raw_evidence,
        provenance_note=(
            "Source identity, capture time, and completeness are caller-supplied; "
            "an audited URL may be extracted from the saved report. The evidence "
            "digest detects record changes but does not authenticate its issuer."
        ),
    )


def _normalize_source(
    source: PerformanceEvidenceSource,
) -> tuple[list[PerformanceMetric], str | None]:
    if source.source_type == "lighthouse_json":
        lighthouse = source.raw_evidence
        if "lighthouseResult" in lighthouse:
            raise ValueError(
                "lighthouse_json must contain a Lighthouse result, not a PSI wrapper"
            )
        return _normalize_lighthouse(source, lighthouse)
    if source.source_type == "pagespeed_insights_json":
        lighthouse = source.raw_evidence.get("lighthouseResult")
        if not isinstance(lighthouse, dict):
            raise TypeError("PageSpeed response must contain lighthouseResult")
        records, audited_url = _normalize_lighthouse(
            source,
            _json_object(lighthouse, "PageSpeed lighthouseResult"),
        )
        field_records, field_audited_url = _normalize_pagespeed_field(source)
        if (
            audited_url is not None
            and field_audited_url is not None
            and audited_url != field_audited_url
        ):
            raise PerformanceEvidenceError(
                "PageSpeed lab and field evidence identify different page URLs"
            )
        return [*records, *field_records], audited_url or field_audited_url
    if source.source_type == "crux_json":
        return _normalize_crux(source)
    raise ValueError("unsupported source type")


def _normalize_lighthouse(
    source: PerformanceEvidenceSource,
    lighthouse: dict[str, object],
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


def _normalize_pagespeed_field(
    source: PerformanceEvidenceSource,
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
        evidence_ref=source.evidence_ref,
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
) -> OverallCwvStatus:
    required = [
        statuses.get((name, "page", "field", device), "unavailable")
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
        if item.scope == "page"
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
