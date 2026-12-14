import hashlib
import json
import math
from datetime import datetime
from typing import Literal

from pydantic import Field, computed_field, field_validator, model_validator

from sga.crawler.errors import UrlRejected
from sga.crawler.urls import canonical_public_url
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
FoldFindingStatus = Literal[
    "observed",
    "candidate",
    "not_assessed",
    "insufficient_evidence",
]
FoldFindingSeverity = Literal["informational", "low", "medium", "high", "unknown"]
FoldFindingCategory = Literal[
    "viewport",
    "hero_primary_loading",
    "lcp_discovery_priority",
    "render_blocking_resources",
    "critical_image_dimensions",
    "critical_font_loading",
    "layout_shift_evidence",
    "below_fold_image_loading",
    "deferred_noncritical_resources",
    "early_noncritical_downloads",
    "resource_volume",
    "critical_lcp_lazy_loading",
]
FOLD_FINDING_CATEGORIES: tuple[FoldFindingCategory, ...] = (
    "viewport",
    "hero_primary_loading",
    "lcp_discovery_priority",
    "render_blocking_resources",
    "critical_image_dimensions",
    "critical_font_loading",
    "layout_shift_evidence",
    "below_fold_image_loading",
    "deferred_noncritical_resources",
    "early_noncritical_downloads",
    "resource_volume",
    "critical_lcp_lazy_loading",
)
FoldResourceType = Literal[
    "image",
    "script",
    "stylesheet",
    "font",
    "other",
]
FoldElementRole = Literal["hero", "primary_content", "other", "unknown"]
FoldPosition = Literal["above_fold", "crosses_fold", "below_fold", "unknown"]
FoldLoadingBehavior = Literal[
    "eager",
    "lazy",
    "defer",
    "async",
    "preload",
    "none",
    "unknown",
]
FoldFetchPriority = Literal["high", "auto", "low", "unknown"]
FoldImageFormat = Literal[
    "avif", "webp", "jpeg", "png", "gif", "svg", "other", "unknown"
]
FoldEvidenceMethod = Literal[
    "rendered_browser",
    "browser_trace",
    "performance_trace",
]


class FoldResourceEvidence(StrictModel):
    resource_id: str = Field(
        min_length=1,
        max_length=80,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    resource_type: FoldResourceType
    element_role: FoldElementRole = "unknown"
    rendered_position: FoldPosition = "unknown"
    top_px: float | None = Field(default=None, ge=0, le=100_000)
    bottom_px: float | None = Field(default=None, ge=0, le=100_000)
    critical: bool | None = None
    loading_behavior: FoldLoadingBehavior = "unknown"
    fetch_priority: FoldFetchPriority = "unknown"
    render_blocking: bool | None = None
    width_px: int | None = Field(default=None, ge=1, le=100_000)
    height_px: int | None = Field(default=None, ge=1, le=100_000)
    image_format: FoldImageFormat = "unknown"
    discovered_at_ms: float | None = Field(default=None, ge=0, le=86_400_000)
    request_start_ms: float | None = Field(default=None, ge=0, le=86_400_000)
    loaded_at_ms: float | None = Field(default=None, ge=0, le=86_400_000)

    @model_validator(mode="after")
    def validate_rendered_position(self) -> "FoldResourceEvidence":
        numeric_values = (
            self.top_px,
            self.bottom_px,
            self.discovered_at_ms,
            self.request_start_ms,
            self.loaded_at_ms,
        )
        if any(
            value is not None and not math.isfinite(value) for value in numeric_values
        ):
            raise ValueError("resource timing and position values must be finite")
        if (self.top_px is None) != (self.bottom_px is None):
            raise ValueError("resource top_px and bottom_px must be supplied together")
        if (
            self.top_px is not None
            and self.bottom_px is not None
            and self.top_px > self.bottom_px
        ):
            raise ValueError("resource top_px must not exceed bottom_px")
        if self.resource_type != "image" and (
            self.width_px is not None
            or self.height_px is not None
            or self.image_format != "unknown"
        ):
            raise ValueError("image dimensions and format apply only to images")
        if (self.width_px is None) != (self.height_px is None):
            raise ValueError("image width_px and height_px must be supplied together")
        if (
            self.request_start_ms is not None
            and self.loaded_at_ms is not None
            and self.request_start_ms > self.loaded_at_ms
        ):
            raise ValueError("resource request_start_ms must not exceed loaded_at_ms")
        if (
            self.discovered_at_ms is not None
            and self.request_start_ms is not None
            and self.discovered_at_ms > self.request_start_ms
        ):
            raise ValueError("resource discovery must not follow request start")
        if self.rendered_position == "unknown":
            if self.top_px is not None:
                raise ValueError(
                    "unknown fold position cannot include rendered coordinates"
                )
        elif self.top_px is None:
            raise ValueError("known fold position requires rendered coordinates")
        return self


class FoldLayoutShiftEvidence(StrictModel):
    shift_id: str = Field(
        min_length=1,
        max_length=80,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    score: float = Field(ge=0, le=1)
    occurred_at_ms: float = Field(ge=0, le=86_400_000)
    rendered_position: FoldPosition
    attributed_element_id: str | None = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def validate_finite_shift_values(self) -> "FoldLayoutShiftEvidence":
        if not math.isfinite(self.score) or not math.isfinite(self.occurred_at_ms):
            raise ValueError("layout shift evidence values must be finite")
        return self


class FoldPageEvidence(StrictModel):
    capture_id: str = Field(
        min_length=1,
        max_length=80,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    method: FoldEvidenceMethod
    viewport_width_px: int = Field(ge=1, le=10_000)
    viewport_height_px: int = Field(ge=1, le=10_000)
    device_pixel_ratio: float = Field(gt=0, le=10)
    fold_boundary_y_px: float = Field(ge=0, le=10_000)
    above_fold_paint_at_ms: float | None = Field(
        default=None,
        ge=0,
        le=86_400_000,
    )
    hero_visible: bool | None = None
    primary_content_visible: bool | None = None
    lcp_resource_id: str | None = Field(default=None, max_length=80)
    resources: list[FoldResourceEvidence] = Field(default_factory=list, max_length=100)
    resource_inventory_complete: bool = False
    total_resource_count: int | None = Field(default=None, ge=0, le=10_000)
    layout_shifts: list[FoldLayoutShiftEvidence] = Field(
        default_factory=list,
        max_length=200,
    )
    layout_shift_trace_complete: bool = False

    @model_validator(mode="after")
    def validate_page_evidence(self) -> "FoldPageEvidence":
        if not all(
            math.isfinite(value)
            for value in (
                self.device_pixel_ratio,
                self.fold_boundary_y_px,
            )
        ) or (
            self.above_fold_paint_at_ms is not None
            and not math.isfinite(self.above_fold_paint_at_ms)
        ):
            raise ValueError("viewport and paint timing values must be finite")
        if self.fold_boundary_y_px > self.viewport_height_px:
            raise ValueError("fold boundary must be within the rendered viewport")
        resource_ids = [item.resource_id for item in self.resources]
        if len(resource_ids) != len(set(resource_ids)):
            raise ValueError("fold resource IDs must be unique within a capture")
        if (
            self.lcp_resource_id is not None
            and self.lcp_resource_id not in resource_ids
        ):
            raise ValueError("LCP resource ID must identify a supplied resource")
        if self.resource_inventory_complete and self.total_resource_count is None:
            raise ValueError(
                "complete resource inventory requires total_resource_count"
            )
        if (
            self.resource_inventory_complete
            and self.total_resource_count is not None
            and self.total_resource_count < len(self.resources)
        ):
            raise ValueError(
                "complete resource count cannot be less than supplied resource evidence"
            )
        for resource in self.resources:
            if resource.top_px is None or resource.bottom_px is None:
                if resource.rendered_position != "unknown":
                    raise ValueError(
                        "rendered coordinates are required for a known fold position"
                    )
                continue
            if resource.bottom_px > self.viewport_height_px * 100:
                raise ValueError("resource coordinates exceed the supported page range")
            expected_position: FoldPosition
            if resource.bottom_px <= self.fold_boundary_y_px:
                expected_position = "above_fold"
            elif resource.top_px >= self.fold_boundary_y_px:
                expected_position = "below_fold"
            else:
                expected_position = "crosses_fold"
            if resource.rendered_position != expected_position:
                raise ValueError(
                    "rendered position must agree with measured coordinates and fold boundary"
                )
        return self


def canonical_performance_url(value: str) -> str:
    try:
        return canonical_public_url(value)
    except UrlRejected as exc:
        raise ValueError(
            "performance evidence URLs must follow the authorized HTTPS URL policy"
        ) from exc


def _evidence_reference_digest(
    *,
    source_type: PerformanceSourceType,
    source_id: str,
    requested_url: str,
    audited_url: str | None,
    device_strategy: DeviceStrategy,
    captured_at: datetime,
    source_version: str,
    completeness: EvidenceCompleteness,
    raw_evidence: dict[str, object],
    rendered_page_evidence: FoldPageEvidence | None,
) -> str:
    payload: dict[str, object] = {
        "source_type": source_type,
        "source_id": source_id,
        "requested_url": requested_url,
        "audited_url": audited_url,
        "device_strategy": device_strategy,
        "captured_at": captured_at.isoformat(),
        "source_version": source_version,
        "completeness": completeness,
        "raw_evidence": raw_evidence,
    }
    if rendered_page_evidence is not None:
        payload["rendered_page_evidence"] = rendered_page_evidence.model_dump(
            mode="json"
        )
    serialized = json.dumps(
        payload,
        ensure_ascii=True,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:24]
    return f"perf-evidence-{digest}"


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
    rendered_page_evidence: FoldPageEvidence | None = None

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
        return _evidence_reference_digest(
            source_type=self.source_type,
            source_id=self.source_id,
            requested_url=self.requested_url,
            audited_url=self.audited_url,
            device_strategy=self.device_strategy,
            captured_at=self.captured_at,
            source_version=self.source_version,
            completeness=self.completeness,
            raw_evidence=self.raw_evidence,
            rendered_page_evidence=self.rendered_page_evidence,
        )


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
        source_sizes: list[int] = []
        for source in self.evidence_sources:
            raw_size = len(
                json.dumps(
                    source.raw_evidence,
                    ensure_ascii=True,
                    allow_nan=False,
                    separators=(",", ":"),
                ).encode("utf-8")
            )
            fold_size = (
                len(source.rendered_page_evidence.model_dump_json().encode("utf-8"))
                if source.rendered_page_evidence is not None
                else 0
            )
            source_size = raw_size + fold_size
            if source_size > MAX_SOURCE_BYTES:
                raise ValueError(
                    "combined raw and rendered evidence exceeds the per-source size limit"
                )
            source_sizes.append(source_size)
        total_bytes = sum(source_sizes)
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
    evidence_ref: str = Field(pattern=r"^perf-evidence-[a-f0-9]{24}$")
    source_id: str = Field(
        min_length=1,
        max_length=120,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    source_type: PerformanceSourceType
    requested_url: str = Field(min_length=1, max_length=2048)
    audited_url: str | None = Field(default=None, min_length=1, max_length=2048)
    source_audited_url: str | None = Field(default=None, min_length=1, max_length=2048)
    device_strategy: DeviceStrategy
    captured_at: datetime
    source_version: str = Field(min_length=1, max_length=100)
    completeness: EvidenceCompleteness
    raw_evidence: dict[str, object] = Field(max_length=10_000)
    rendered_page_evidence: FoldPageEvidence | None = None
    provenance_note: str = Field(min_length=1, max_length=500)

    @field_validator("requested_url", "audited_url", "source_audited_url")
    @classmethod
    def validate_reference_urls(cls, value: str | None) -> str | None:
        return canonical_performance_url(value) if value is not None else None

    @model_validator(mode="after")
    def validate_reference_integrity(self) -> "EvidenceReference":
        if self.captured_at.tzinfo is None or self.captured_at.utcoffset() is None:
            raise ValueError("evidence reference timestamp must include a timezone")
        _validate_json_tree(self.raw_evidence, maximum_bytes=MAX_SOURCE_BYTES)
        expected_ref = _evidence_reference_digest(
            source_type=self.source_type,
            source_id=self.source_id,
            requested_url=self.requested_url,
            audited_url=self.source_audited_url,
            device_strategy=self.device_strategy,
            captured_at=self.captured_at,
            source_version=self.source_version,
            completeness=self.completeness,
            raw_evidence=self.raw_evidence,
            rendered_page_evidence=self.rendered_page_evidence,
        )
        if self.evidence_ref != expected_ref:
            raise ValueError("evidence reference digest does not match its provenance")
        return self


def fold_page_provenance_issue(reference: EvidenceReference) -> str | None:
    if reference.rendered_page_evidence is None:
        return None
    if reference.audited_url is None:
        return "rendered evidence has no page-level audited URL"
    if (
        reference.source_audited_url is not None
        and reference.source_audited_url != reference.audited_url
    ):
        return "declared and normalized audited URLs conflict"

    embedded_url: object | None = None
    if reference.source_type == "lighthouse_json":
        embedded_url = reference.raw_evidence.get("finalUrl")
    elif reference.source_type == "pagespeed_insights_json":
        lighthouse = reference.raw_evidence.get("lighthouseResult")
        loading_experience = reference.raw_evidence.get("loadingExperience")
        lighthouse_url = (
            lighthouse.get("finalUrl") if isinstance(lighthouse, dict) else None
        )
        page_url = (
            loading_experience.get("id")
            if isinstance(loading_experience, dict)
            else None
        )
        if lighthouse_url is not None and page_url is not None:
            try:
                if _canonical_embedded_url(lighthouse_url) != _canonical_embedded_url(
                    page_url
                ):
                    return "PageSpeed lab and page-level field URLs conflict"
            except (TypeError, ValueError):
                return "PageSpeed contains an invalid page-level URL"
        embedded_url = lighthouse_url if lighthouse_url is not None else page_url
    elif reference.source_type == "crux_json":
        record = reference.raw_evidence.get("record", reference.raw_evidence)
        key = record.get("key") if isinstance(record, dict) else None
        page_url = key.get("url") if isinstance(key, dict) else None
        if page_url is None:
            return "CrUX evidence is not page-scoped"
        embedded_url = page_url

    if embedded_url is None:
        if reference.source_audited_url is None:
            return "source does not establish a page-level audited URL"
        return None
    try:
        normalized_embedded_url = _canonical_embedded_url(embedded_url)
    except (TypeError, ValueError):
        return "source page URL is invalid or unprovable"
    if normalized_embedded_url != reference.audited_url:
        return "source page URL does not match the audited page"
    return None


def _canonical_embedded_url(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("embedded page URL must be a string")
    return canonical_performance_url(value)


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


class FoldPerformanceFinding(StrictModel):
    finding_id: str = Field(pattern=r"^PERF-FOLD-[a-f0-9]{16}$")
    category: FoldFindingCategory
    status: FoldFindingStatus
    device_strategy: DeviceStrategy
    evidence_refs: list[str] = Field(max_length=20)
    resource_ids: list[str] = Field(max_length=200)
    related_cwv_finding_ids: list[str] = Field(max_length=10)
    severity: FoldFindingSeverity
    observation: str = Field(min_length=1, max_length=500)
    severity_rationale: str = Field(min_length=1, max_length=500)
    limitations: list[str] = Field(min_length=1, max_length=10)
    proposed_action: str = Field(min_length=1, max_length=500)
    suggested_acceptance_test: str = Field(min_length=1, max_length=500)
    human_review_required: Literal[True] = True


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
    fold_findings: list[FoldPerformanceFinding] = Field(
        default_factory=list,
        max_length=48,
    )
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
        refs_by_id = {item.evidence_ref: item for item in self.evidence_references}
        if len(refs_by_id) != len(self.evidence_references) or len(
            {item.source_id for item in self.evidence_references}
        ) != len(self.evidence_references):
            raise ValueError("evidence references and source IDs must be unique")
        if any(
            item.requested_url != self.requested_url
            or item.device_strategy not in self.device_strategies
            for item in self.evidence_references
        ):
            raise ValueError(
                "evidence provenance must match this audit URL and requested devices"
            )
        expected_audited_urls = sorted(
            {
                item.audited_url
                for item in self.evidence_references
                if item.audited_url is not None
            }
        )
        if self.audited_urls != expected_audited_urls:
            raise ValueError("audited URLs must match the normalized source provenance")
        serialized_sources: list[dict[str, object]] = []
        for reference in self.evidence_references:
            source_payload = reference.model_dump(
                mode="json",
                exclude={"provenance_note", "source_audited_url"},
            )
            source_payload["audited_url"] = reference.source_audited_url
            if source_payload.get("rendered_page_evidence") is None:
                source_payload.pop("rendered_page_evidence")
            serialized_sources.append(source_payload)
        audit_payload = {
            "requested_url": self.requested_url,
            "device_strategies": self.device_strategies,
            "evidence_sources": serialized_sources,
        }
        expected_audit_id = hashlib.sha256(
            json.dumps(
                audit_payload,
                ensure_ascii=True,
                allow_nan=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()[:16]
        if self.audit_id != f"PERF-AUDIT-{expected_audit_id}":
            raise ValueError("audit ID does not match its evidence provenance")

        def validate_reference_devices(
            references: list[str],
            device: DeviceStrategy,
            *,
            source_id: str | None = None,
        ) -> bool:
            return all(
                reference in refs_by_id
                and refs_by_id[reference].device_strategy == device
                and (source_id is None or refs_by_id[reference].source_id == source_id)
                for reference in references
            )

        if any(
            not validate_reference_devices(
                [item.evidence_ref],
                item.device_strategy,
                source_id=item.source_id,
            )
            for item in self.metrics
        ):
            raise ValueError("metric evidence must match its source and device")
        if any(
            not validate_reference_devices(item.evidence_refs, item.device_strategy)
            for item in self.findings
        ):
            raise ValueError("finding evidence cannot cross device boundaries")
        if any(
            not validate_reference_devices(item.evidence_refs, item.device_strategy)
            for item in self.diagnostics
        ):
            raise ValueError("diagnostic evidence cannot cross device boundaries")
        if any(
            not validate_reference_devices(item.evidence_refs, item.device_strategy)
            for item in self.optimization_opportunities
        ):
            raise ValueError("opportunity evidence cannot cross device boundaries")
        if any(
            not validate_reference_devices(
                metric.evidence_refs, assessment.device_strategy
            )
            for assessment in self.cwv_assessments
            for metric in assessment.metrics
        ):
            raise ValueError("Core Web Vitals evidence cannot cross device boundaries")
        fold_source_devices = {
            item.evidence_ref: item.device_strategy
            for item in self.evidence_references
            if item.rendered_page_evidence is not None
        }
        fold_keys = [
            (item.device_strategy, item.category) for item in self.fold_findings
        ]
        expected_fold_keys = {
            (device, category)
            for device in self.device_strategies
            for category in FOLD_FINDING_CATEGORIES
        }
        if (
            len(fold_keys) != len(set(fold_keys))
            or set(fold_keys) != expected_fold_keys
            or len({item.finding_id for item in self.fold_findings})
            != len(self.fold_findings)
        ):
            raise ValueError(
                "fold findings must contain each category exactly once per requested device"
            )
        known_fold_refs = {
            item.evidence_ref
            for item in self.evidence_references
            if item.rendered_page_evidence is not None
        }
        if any(
            reference not in known_refs or reference not in known_fold_refs
            for item in self.fold_findings
            for reference in item.evidence_refs
        ):
            raise ValueError(
                "fold findings must reference sources with rendered page evidence"
            )
        if any(
            fold_source_devices[reference] != item.device_strategy
            for item in self.fold_findings
            for reference in item.evidence_refs
        ):
            raise ValueError("fold findings cannot reference another device's evidence")
        from sga.performance.fold_analysis import analyze_fold_performance

        reconstructed_sources = [
            PerformanceEvidenceSource(
                source_type=reference.source_type,
                source_id=reference.source_id,
                requested_url=reference.requested_url,
                audited_url=reference.source_audited_url,
                device_strategy=reference.device_strategy,
                captured_at=reference.captured_at,
                source_version=reference.source_version,
                completeness=reference.completeness,
                raw_evidence=reference.raw_evidence,
                rendered_page_evidence=reference.rendered_page_evidence,
            )
            for reference in self.evidence_references
        ]
        reconstructed_request = PerformanceAuditRequest(
            requested_url=self.requested_url,
            device_strategies=self.device_strategies,
            evidence_sources=reconstructed_sources,
        )
        provenance_conflicts = {
            reference.source_id
            for reference in self.evidence_references
            if fold_page_provenance_issue(reference) is not None
        }
        expected_fold_findings, _, _ = analyze_fold_performance(
            reconstructed_request,
            self.findings,
            self.evidence_references,
            provenance_conflicts,
        )
        expected_by_key = {
            (item.device_strategy, item.category): item.model_dump(mode="json")
            for item in expected_fold_findings
        }
        actual_by_key = {
            (item.device_strategy, item.category): item.model_dump(mode="json")
            for item in self.fold_findings
        }
        if actual_by_key != expected_by_key:
            raise ValueError(
                "fold findings do not match the evidence-derived page provenance and assessment"
            )
        if any(
            item.status == "candidate"
            and (
                not item.evidence_refs
                or item.severity in {"informational", "unknown"}
                or not item.human_review_required
            )
            for item in self.fold_findings
        ):
            raise ValueError(
                "candidate fold findings require evidence, severity, and human review"
            )
        if any(
            finding_id not in known_findings
            or known_findings[finding_id].metric_name != "cls"
            or known_findings[finding_id].scope != "page"
            or known_findings[finding_id].measurement_type != "field"
            or known_findings[finding_id].device_strategy != item.device_strategy
            for item in self.fold_findings
            for finding_id in item.related_cwv_finding_ids
        ):
            raise ValueError(
                "fold CLS correlations must link to page-level field CLS findings on the same device"
            )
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
