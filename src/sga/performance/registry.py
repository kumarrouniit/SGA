from dataclasses import dataclass

from sga.performance.schemas import MetricName, MetricUnit

METRIC_REGISTRY_VERSION = "core-web-vitals-2024-01"
FIELD_FRESHNESS_WINDOW_DAYS = 28


@dataclass(frozen=True)
class MetricDefinition:
    name: str
    unit: MetricUnit
    good_max: float | None = None
    poor_min: float | None = None


METRIC_DEFINITIONS: dict[MetricName, MetricDefinition] = {
    "lcp": MetricDefinition("Largest Contentful Paint", "ms", 2500, 4000),
    "inp": MetricDefinition("Interaction to Next Paint", "ms", 200, 500),
    "cls": MetricDefinition("Cumulative Layout Shift", "unitless", 0.10, 0.25),
    "ttfb": MetricDefinition("Time to First Byte", "ms"),
    "fcp": MetricDefinition("First Contentful Paint", "ms"),
    "tbt": MetricDefinition("Total Blocking Time", "ms"),
    "speed_index": MetricDefinition("Speed Index", "ms"),
    "performance_score": MetricDefinition(
        "Lighthouse performance score", "score_0_to_100"
    ),
}

FIELD_METRIC_KEYS = {
    "lcp": "largest_contentful_paint",
    "inp": "interaction_to_next_paint",
    "cls": "cumulative_layout_shift",
    "ttfb": "experimental_time_to_first_byte",
    "fcp": "first_contentful_paint",
}

LAB_AUDIT_KEYS = {
    "lcp": "largest-contentful-paint",
    "inp": "interaction-to-next-paint",
    "cls": "cumulative-layout-shift",
    "ttfb": "server-response-time",
    "fcp": "first-contentful-paint",
    "tbt": "total-blocking-time",
    "speed_index": "speed-index",
}
