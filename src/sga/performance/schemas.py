import hashlib
import json
import math
from datetime import datetime
from typing import Literal

from pydantic import Field, computed_field, field_validator, model_validator

from sga.crawler.errors import UrlRejected
from sga.crawler.urls import canonicalize_url
from sga.schemas import StrictModel

PerformanceSourceType = Literal[
    "lighthouse_json",
    "pagespeed_insights_json",
    "crux_json",
]
DeviceStrategy = Literal["mobile", "desktop"]
MetricName = Literal[
    "lcp",
    "inp",
    "cls",
    "ttfb",
    "fcp",
    "tbt",
    "speed_index",
    "performance_score",
]
MetricScope = Literal["page", "origin"]
MeasurementType = Literal["field", "lab"]
MetricAvailabilityStatus = Literal[
    "available",
    "unavailable",
    "unsupported",
    "conflicting",
]
FindingStatus = Literal[
    "good",
    "needs_improvement",
    "poor",
    "unavailable",
    "conflicting",
    "not_assessed",
]
OverallCwvStatus = Literal[
    "good",
    "needs_improvement",
    "poor",
    "insufficient_data",
    "conflicting",
]
CoreWebVitalName = Literal["lcp", "inp", "cls"]
DiagnosticCategory = Literal[
    "server_response",
    "resource_load_delay",
    "resource_load_duration",
    "element_render_delay",
    "image_loading_priority",
    "image_delivery",
    "render_blocking_resources",
    "lcp_element_attribution",
    "hero_element_timing",
    "input_delay",
    "event_processing_duration",
    "presentation_delay",
    "long_main_thread_tasks",
    "javascript_execution",
    "interaction_responsiveness",
    "lab_blocking_time",
    "images_without_dimensions",
    "dynamically_inserted_content",
    "late_loading_fonts",
    "advertisements_or_embeds",
    "unstable_ui_components",
    "layout_shift_attribution",
]
DiagnosticStatus = Literal["observed", "candidate", "not_assessed"]

MAX_SOURCE_BYTES = 250_000
MAX_TOTAL_SOURCE_BYTES = 4_000_000
MAX_JSON_NODES = 50_000
MAX_JSON_DEPTH = 24
MetricUnit = Literal["ms", "unitless", "score_0_to_100"]
EvidenceCompleteness = Literal["complete", "partial", "truncated", "unknown"]


def canonical_performance_url(value: str) -> str:
    try:
        return canonicalize_url(value)
    except UrlRejected as exc:
        raise ValueError(
            "performance evidence URLs must follow the authorized HTTPS URL policy"
        ) from exc


def _validate_json_tree(value: object, *, maximum_bytes: int) -> None:
    encoded = json.dumps(
        value,
        ensure_ascii=True,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(encoded) > maximum_bytes:
        raise ValueError("raw evidence exceeds the per-source size limit")

    pending: list[tuple[object, int]] = [(value, 0)]
    node_count = 0
    while pending:
        current, depth = pending.pop()
        node_count += 1
        if node_count > MAX_JSON_NODES:
            raise ValueError("raw evidence contains too many JSON values")
        if depth > MAX_JSON_DEPTH:
            raise ValueError("raw evidence nesting exceeds the 24-level limit")
        if isinstance(current, dict):
            if len(current) > 10_000:
                raise ValueError("raw evidence object has too many members")
            for key, child in current.items():
                if not isinstance(key, str) or len(key) > 500:
                    raise ValueError("raw evidence keys must be bounded strings")
                pending.append((child, depth + 1))
        elif isinstance(current, list):
            if len(current) > 10_000:
                raise ValueError("raw evidence array has too many items")
            pending.extend((child, depth + 1) for child in current)
        elif isinstance(current, float) and not math.isfinite(current):
            raise ValueError("raw evidence numbers must be finite")
        elif not (current is None or isinstance(current, (str, int, float, bool))):
            raise ValueError("raw evidence must contain JSON-compatible values only")


class PerformanceEvidenceSource(StrictModel):
    source_type: PerformanceSourceType
    source_id: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9._:-]+$")
    requested_url: str = Field(min_length=1, max_length=2048)
    audited_url: str | None = Field(default=None, min_length=1, max_length=2048)
    device_strategy: DeviceStrategy
    captured_at: datetime
    source_version: str = Field(min_length=1, max_length=100)
    completeness: EvidenceCompleteness = "unknown"
    raw_evidence: dict[str, object] = Field(max_length=10_000)

    @field_validator("requested_url", "audited_url")
    @classmethod
    def validate_authorized_urls(cls, value: str | None) -> str | None:
        return canonical_performance_url(value) if value is not None else None

    @field_validator("captured_at")
    @classmethod
    def capture_time_must_be_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("captured_at must include a timezone")
        return value

    @field_validator("raw_evidence")
    @classmethod
    def validate_bounded_raw_evidence(
        cls,
        value: dict[str, object],
    ) -> dict[str, object]:
        _validate_json_tree(value, maximum_bytes=MAX_SOURCE_BYTES)
        return value

    @computed_field
    @property
    def evidence_ref(self) -> str:
        serialized = json.dumps(
            {
                "source_type": self.source_type,
                "source_id": self.source_id,
                "requested_url": self.requested_url,
                "audited_url": self.audited_url,
                "device_strategy": self.device_strategy,
                "captured_at": self.captured_at.isoformat(),
                "source_version": self.source_version,
                "completeness": self.completeness,
                "raw_evidence": self.raw_evidence,
            },
            ensure_ascii=True,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:24]
        return f"perf-evidence-{digest}"


class PerformanceAuditRequest(StrictModel):
    requested_url: str = Field(min_length=1, max_length=2048)
    device_strategies: list[DeviceStrategy] = Field(
        default_factory=lambda: ["mobile"],
        min_length=1,
        max_length=2,
    )
    evidence_sources: list[PerformanceEvidenceSource] = Field(
        default_factory=list,
        max_length=20,
    )
    write_reports: bool = False

    @field_validator("requested_url")
    @classmethod
    def validate_requested_url(cls, value: str) -> str:
        return canonical_performance_url(value)

    @field_validator("device_strategies")
    @classmethod
    def validate_unique_devices(
        cls, value: list[DeviceStrategy]
    ) -> list[DeviceStrategy]:
        if len(set(value)) != len(value):
            raise ValueError("device_strategies must not contain duplicates")
        return value

    @model_validator(mode="after")
    def validate_source_consistency_and_size(self) -> "PerformanceAuditRequest":
        source_ids = [source.source_id for source in self.evidence_sources]
        evidence_refs = [source.evidence_ref for source in self.evidence_sources]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("evidence source IDs must be unique")
        if len(evidence_refs) != len(set(evidence_refs)):
            raise ValueError("duplicate evidence records are not permitted")
        if any(
            source.requested_url != self.requested_url
            for source in self.evidence_sources
        ):
            raise ValueError(
                "each evidence source requested_url must match the audit requested_url"
            )
        if any(
            source.device_strategy not in self.device_strategies
            for source in self.evidence_sources
        ):
            raise ValueError(
                "every evidence source device_strategy must be requested by the audit"
            )
        total_bytes = sum(
            len(
                json.dumps(
                    source.raw_evidence,
                    ensure_ascii=True,
                    allow_nan=False,
                    separators=(",", ":"),
                ).encode("utf-8")
            )
            for source in self.evidence_sources
        )
        if total_bytes > MAX_TOTAL_SOURCE_BYTES:
            raise ValueError("combined raw evidence exceeds the 4 MB request limit")
        return self


class PerformanceMetric(StrictModel):
    metric_name: MetricName
    value: float | None
    unit: MetricUnit
    scope: MetricScope
    measurement_type: MeasurementType
    percentile: int | None = Field(default=None, ge=1, le=100)
    availability: MetricAvailabilityStatus
    device_strategy: DeviceStrategy
    source_id: str
    evidence_ref: str
    captured_at: datetime
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_metric_shape(self) -> "PerformanceMetric":
        if self.availability == "available":
            if self.value is None or not math.isfinite(self.value) or self.value < 0:
                raise ValueError(
                    "available metric values must be finite and nonnegative"
                )
        elif self.value is not None:
            raise ValueError("unavailable metric values must be null")
        if self.measurement_type == "field" and self.percentile is None:
            raise ValueError("field metrics require an explicit percentile")
        if self.metric_name == "cls" and self.unit != "unitless":
            raise ValueError("CLS must use the unitless unit")
        if self.metric_name == "performance_score" and self.unit != "score_0_to_100":
            raise ValueError("performance_score must use score_0_to_100")
        if self.metric_name not in {"cls", "performance_score"} and self.unit != "ms":
            raise ValueError("this metric must use milliseconds")
        return self


class MetricAvailability(StrictModel):
    metric_name: MetricName
    scope: MetricScope
    measurement_type: MeasurementType
    device_strategy: DeviceStrategy
    status: MetricAvailabilityStatus
    evidence_refs: list[str] = Field(max_length=20)
    reason: str | None = Field(default=None, max_length=500)


class EvidenceReference(StrictModel):
    evidence_ref: str
    source_id: str
    source_type: PerformanceSourceType
    requested_url: str
    audited_url: str | None
    device_strategy: DeviceStrategy
    captured_at: datetime
    source_version: str
    completeness: EvidenceCompleteness
    raw_evidence: dict[str, object] = Field(max_length=10_000)
    provenance_note: str


class PerformanceFinding(StrictModel):
    finding_id: str = Field(pattern=r"^PERF-[a-f0-9]{16}$")
    metric_name: MetricName
    scope: MetricScope
    measurement_type: MeasurementType
    device_strategy: DeviceStrategy
    status: FindingStatus
    value: float | None
    unit: MetricUnit
    threshold_version: str
    evidence_refs: list[str] = Field(max_length=20)
    title: str = Field(min_length=1, max_length=160)
    explanation: str = Field(min_length=1, max_length=800)
    human_review_required: bool


class CoreWebVitalMetricAssessment(StrictModel):
    metric_name: CoreWebVitalName
    status: FindingStatus
    availability: MetricAvailabilityStatus
    value: float | None
    unit: MetricUnit
    percentile: int | None
    evidence_refs: list[str] = Field(max_length=20)
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_field_percentile(self) -> "CoreWebVitalMetricAssessment":
        if self.availability == "available":
            if (
                self.value is None
                or not math.isfinite(self.value)
                or self.value < 0
                or self.percentile != 75
            ):
                raise ValueError(
                    "assessed CWV metrics require a finite nonnegative field p75"
                )
        elif self.value is not None or self.percentile is not None:
            raise ValueError(
                "unavailable CWV metrics cannot contain values or percentiles"
            )
        if self.availability != "available" and self.status in {
            "good",
            "needs_improvement",
            "poor",
        }:
            raise ValueError(
                "unavailable CWV evidence cannot receive a threshold class"
            )
        return self


class CoreWebVitalsAssessment(StrictModel):
    scope: MetricScope
    device_strategy: DeviceStrategy
    status: OverallCwvStatus
    available_metric_count: int = Field(ge=0, le=3)
    required_metric_count: Literal[3] = 3
    metrics: list[CoreWebVitalMetricAssessment] = Field(min_length=3, max_length=3)
    explanation: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def validate_coverage_count(self) -> "CoreWebVitalsAssessment":
        if self.available_metric_count != sum(
            metric.availability == "available" for metric in self.metrics
        ):
            raise ValueError("available_metric_count must match metric availability")
        if {item.metric_name for item in self.metrics} != {"lcp", "inp", "cls"}:
            raise ValueError("each assessment must contain LCP, INP, and CLS once")
        all_available = self.available_metric_count == self.required_metric_count
        all_good = all(item.status == "good" for item in self.metrics)
        if self.status == "good" and not (all_available and all_good):
            raise ValueError("a good aggregate requires all three good field metrics")
        if self.status in {"needs_improvement", "poor"} and not all_available:
            raise ValueError(
                "threshold aggregate classifications require all three field metrics"
            )
        if self.status == "insufficient_data" and all_available:
            raise ValueError("complete CWV coverage cannot be marked insufficient")
        return self


class PerformanceDiagnostic(StrictModel):
    diagnostic_id: str = Field(pattern=r"^PERF-DIAG-[a-f0-9]{16}$")
    metric_name: CoreWebVitalName
    category: DiagnosticCategory
    status: DiagnosticStatus
    scope: MetricScope
    measurement_type: MeasurementType
    device_strategy: DeviceStrategy
    source_ids: list[str] = Field(max_length=20)
    source_audit_ids: list[str] = Field(max_length=10)
    evidence_refs: list[str] = Field(max_length=20)
    observed_value: float | None = None
    unit: MetricUnit | None = None
    observed_item_count: int | None = Field(default=None, ge=0, le=1000)
    explanation: str = Field(min_length=1, max_length=500)
    limitations: list[str] = Field(max_length=10)

    @model_validator(mode="after")
    def validate_diagnostic_evidence(self) -> "PerformanceDiagnostic":
        if self.scope != "page" or self.measurement_type != "lab":
            raise ValueError(
                "supported Lighthouse diagnostics must remain page-scoped lab evidence"
            )
        if self.status == "not_assessed" and (
            self.observed_value is not None or self.observed_item_count not in {None, 0}
        ):
            raise ValueError("not_assessed diagnostics cannot contain observations")
        if self.observed_value is not None:
            if not math.isfinite(self.observed_value) or self.observed_value < 0:
                raise ValueError("diagnostic values must be finite and nonnegative")
            if self.unit is None:
                raise ValueError("observed diagnostic values require a unit")
        if self.status != "not_assessed" and not self.evidence_refs:
            raise ValueError("assessed diagnostics require source evidence references")
        if self.status != "not_assessed" and not self.source_ids:
            raise ValueError("assessed diagnostics require a source ID")
        return self


class PerformanceOpportunity(StrictModel):
    opportunity_id: str = Field(pattern=r"^PERF-OPP-[a-f0-9]{16}$")
    status: Literal["candidate"] = "candidate"
    affected_url: str
    device_strategy: DeviceStrategy
    metric_name: CoreWebVitalName
    finding_id: str = Field(pattern=r"^PERF-[a-f0-9]{16}$")
    evidence_refs: list[str] = Field(min_length=1, max_length=20)
    diagnostic_ids: list[str] = Field(min_length=1, max_length=20)
    observed_problem: str = Field(min_length=1, max_length=500)
    supporting_diagnostic_evidence: str = Field(min_length=1, max_length=500)
    proposed_action: str = Field(min_length=1, max_length=500)
    confidence: Literal["low", "medium", "high"]
    limitations: list[str] = Field(min_length=1, max_length=10)
    human_review_required: Literal[True] = True
    suggested_acceptance_test: str = Field(min_length=1, max_length=500)

    @field_validator("affected_url")
    @classmethod
    def validate_affected_url(cls, value: str) -> str:
        return canonical_performance_url(value)


class PerformanceAuditMetadata(StrictModel):
    metric_registry_version: str
    source_count: int = Field(ge=0, le=20)
    normalized_metric_count: int = Field(ge=0, le=1000)
    audited_at: datetime | None
    overall_cwv_status: OverallCwvStatus
    next_stage_readiness: Literal[
        "ready_for_next_stage_review",
        "requires_more_evidence",
        "requires_conflict_resolution",
    ]


class PerformanceAuditResponse(StrictModel):
    audit_id: str = Field(pattern=r"^PERF-AUDIT-[a-f0-9]{16}$")
    requested_url: str
    audited_urls: list[str] = Field(max_length=20)
    device_strategies: list[DeviceStrategy] = Field(min_length=1, max_length=2)
    metrics: list[PerformanceMetric] = Field(max_length=1000)
    availability: list[MetricAvailability] = Field(max_length=1000)
    findings: list[PerformanceFinding] = Field(max_length=1000)
    cwv_assessments: list[CoreWebVitalsAssessment] = Field(max_length=4)
    diagnostics: list[PerformanceDiagnostic] = Field(max_length=1000)
    optimization_opportunities: list[PerformanceOpportunity] = Field(max_length=1000)
    evidence_references: list[EvidenceReference] = Field(max_length=20)
    contradictions: list[str] = Field(max_length=100)
    limitations: list[str] = Field(max_length=100)
    metadata: PerformanceAuditMetadata
    report_files: dict[str, str] = Field(default_factory=dict, max_length=2)

    @model_validator(mode="after")
    def validate_cwv_evidence_links(self) -> "PerformanceAuditResponse":
        known_refs = {item.evidence_ref for item in self.evidence_references}
        known_findings = {item.finding_id: item for item in self.findings}
        known_diagnostics = {item.diagnostic_id: item for item in self.diagnostics}
        if any(
            reference not in known_refs
            for item in self.diagnostics
            for reference in item.evidence_refs
        ):
            raise ValueError("diagnostics must reference supplied evidence")
        for opportunity in self.optimization_opportunities:
            finding = known_findings.get(opportunity.finding_id)
            if (
                finding is None
                or finding.metric_name != opportunity.metric_name
                or finding.device_strategy != opportunity.device_strategy
                or finding.scope != "page"
                or finding.measurement_type != "field"
                or finding.status not in {"poor", "needs_improvement"}
            ):
                raise ValueError(
                    "opportunities must link to a non-good page field CWV finding"
                )
            if not set(opportunity.evidence_refs).issubset(known_refs):
                raise ValueError("opportunities must reference supplied evidence")
            if any(
                diagnostic_id not in known_diagnostics
                or known_diagnostics[diagnostic_id].metric_name
                != opportunity.metric_name
                or known_diagnostics[diagnostic_id].device_strategy
                != opportunity.device_strategy
                or known_diagnostics[diagnostic_id].status
                not in {"candidate", "observed"}
                for diagnostic_id in opportunity.diagnostic_ids
            ):
                raise ValueError(
                    "opportunities must link to candidate diagnostics for the same metric and device"
                )
            diagnostic_refs = {
                reference
                for diagnostic_id in opportunity.diagnostic_ids
                for reference in known_diagnostics[diagnostic_id].evidence_refs
            }
            if not diagnostic_refs.issubset(opportunity.evidence_refs):
                raise ValueError(
                    "opportunities must include supporting diagnostic evidence references"
                )
            if opportunity.affected_url not in {
                self.requested_url,
                *self.audited_urls,
            }:
                raise ValueError(
                    "opportunity URLs must match the requested or audited page"
                )
        return self
