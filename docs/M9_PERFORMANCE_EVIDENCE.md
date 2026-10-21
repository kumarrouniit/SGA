# M9.0 Performance Evidence Foundation

M9.0 accepts only saved, caller-supplied Lighthouse, PageSpeed Insights, or
CrUX JSON. It performs deterministic local normalization and field Core Web
Vitals assessment. It does not fetch URLs, invoke a browser, contact Google or
Anthropic, crawl a site, or make website changes.

## Architecture and trust boundary

The FastAPI route delegates through `MainAgent` to the SEO Agent's
`PerformanceEvidenceEngine`. That engine has no HTTP client and is not routed
through the Claude model router. The API retains the existing single-worker
service policy and applies a dedicated nonblocking audit slot.

Input requested, audited, Lighthouse final, PageSpeed, and CrUX URLs use the M2
HTTPS URL authorization and canonicalization contract. Only
`guavatrees.com` and `www.guavatrees.com` are accepted. Evidence records are
caller-provided data, not proof of issuer identity: source IDs, capture times,
versions, and completeness labels are not authenticated. Each record receives
a stable SHA-256-derived evidence reference; this detects changes to the record
but does not authenticate it.

Each JSON source is limited to 250 KB, 24 levels of nesting, and 50,000 JSON
values. A request accepts up to 20 unique sources and 4 MB total raw evidence.
The route also has the existing bounded JSON middleware (10 MB, maximum
nesting 32). Unknown application contract fields are rejected.

## API

`POST /api/v1/seo/performance-evidence-audit`

Example shape (the saved report content is supplied inline; no remote URL is
read):

```json
{
  "requested_url": "https://guavatrees.com/services",
  "device_strategies": ["mobile"],
  "write_reports": false,
  "evidence_sources": [
    {
      "source_type": "pagespeed_insights_json",
      "source_id": "saved-psi-2026-10-01",
      "requested_url": "https://guavatrees.com/services",
      "audited_url": "https://guavatrees.com/services",
      "device_strategy": "mobile",
      "captured_at": "2026-10-01T12:00:00Z",
      "source_version": "PageSpeed Insights response version supplied by caller",
      "completeness": "complete",
      "raw_evidence": {
        "lighthouseResult": {
          "requestedUrl": "https://guavatrees.com/services",
          "finalUrl": "https://guavatrees.com/services",
          "categories": {"performance": {"score": 0.91}},
          "audits": {
            "largest-contentful-paint": {"numericValue": 2400},
            "cumulative-layout-shift": {"numericValue": 0.08},
            "server-response-time": {"numericValue": 320},
            "first-contentful-paint": {"numericValue": 1600},
            "total-blocking-time": {"numericValue": 90},
            "speed-index": {"numericValue": 2100}
          }
        },
        "loadingExperience": {
          "id": "https://guavatrees.com/services",
          "metrics": {
            "largest_contentful_paint": {"percentile": 2400},
            "interaction_to_next_paint": {"percentile": 180},
            "cumulative_layout_shift": {"percentile": 0.08}
          }
        },
        "originLoadingExperience": {
          "id": "https://guavatrees.com/",
          "metrics": {}
        }
      }
    }
  ]
}
```

`device_strategies` defaults to `["mobile"]`. It can include both `mobile` and
`desktop`; each source must declare one requested strategy. Evidence requested
URLs must match the audit URL after M2 canonicalization. Any `write_reports`
request requires an explicitly configured, pre-existing
`SGA_REPORT_OUTPUT_ROOT`. The API writes only the two fixed filenames below,
under `performance-evidence/<stable-audit-id>/`, using the approved-root
writer:

- `performance_evidence_audit.json`
- `PERFORMANCE_EVIDENCE_REPORT.md`

The response returns relative report paths, not arbitrary caller-selected
paths. Without report writing the endpoint is side-effect-free apart from
normal in-memory processing.

Malformed source JSON, unsupported shapes, unauthorized URLs, or source URL
identity mismatches return `422`. Oversized request bodies return `413`.
Simultaneous performance audits are bounded; a busy slot returns `503`.
Report writing without an approved root returns `503`.

## Normalization and assessment

- Lighthouse Result JSON is normalized as lab evidence only: LCP, CLS, FCP,
  TTFB (Lighthouse server-response-time audit), TBT, Speed Index, and the
  performance category score. Lighthouse lab observations are never labeled
  field measurements. Lighthouse INP is marked unavailable/unsupported when
  absent.
- PageSpeed Insights `lighthouseResult` is normalized as lab evidence.
  `loadingExperience.metrics` is retained as page-level CrUX field evidence;
  `originLoadingExperience.metrics` is separately retained as origin-level
  field evidence. Both use the supplied CrUX percentile as p75. Origin data is
  never substituted for page-specific evidence.
- CrUX record JSON supports page-keyed (`key.url`) and origin-keyed
  (`key.origin`) field metric records, using explicit `percentiles.p75`.
- Supported metrics are LCP and INP in milliseconds, CLS unitless, plus TTFB,
  FCP, TBT, Speed Index, and Lighthouse performance score as diagnostic
  observations. Missing values remain unavailable; they are never changed to
  zero or inferred from another metric.
- Conflicting values or capture windows more than 28 days apart require
  review. No value is selected as the winning observation. The timestamp
  comparison is relative to the supplied evidence only; it does not establish
  real-world freshness.
- Only page-level field LCP, INP, and CLS have threshold classifications.
  Threshold registry version `core-web-vitals-2024-01` uses:

  | Metric | Good | Needs improvement | Poor |
  |---|---:|---:|---:|
  | LCP | <= 2,500 ms | > 2,500 to 4,000 ms | > 4,000 ms |
  | INP | <= 200 ms | > 200 to 500 ms | > 500 ms |
  | CLS | <= 0.10 | > 0.10 to 0.25 | > 0.25 |

  Thresholds follow the web.dev Core Web Vitals assessment guidance:
  [LCP](https://web.dev/articles/lcp),
  [INP](https://web.dev/articles/inp),
  [CLS](https://web.dev/articles/cls).
- An overall `good` status is returned only when page-level field p75 values
  exist for all three Core Web Vitals on every requested device. Missing,
  unsupported, or conflicting required metrics produce `insufficient_data` or
  `conflicting`, never an overall pass.
- A source must explicitly declare `completeness: "complete"` before its
  supplied metric values can support an assessment. Partial, truncated, and
  unknown-completeness values remain in the normalized evidence but do not
  establish an available aggregate result.

The JSON response preserves the bounded raw source records, normalized
observations, source references, metric availability, contradictions, and
limitations. It does not emit optimization advice. Findings ask for human
review and do not claim verified remediation.

## Configuration

No M9-specific environment flag or provider credential is introduced.
`SGA_REPORT_OUTPUT_ROOT` is the existing approved root and must point to a
directory created and protected by the operator. `ANTHROPIC_API_KEY` is not
needed for this endpoint. `SGA_CRAWLER_ENABLED` does not affect this endpoint;
it never invokes the crawler.

## Tests and offline benchmark

Focused tests:

```sh
uv run --locked --no-sync pytest -q -rs tests/test_performance_evidence.py
```

Offline synthetic benchmark:

```sh
uv run --locked --no-sync python scripts/benchmark_performance_evidence.py \
  --iterations 20
```

The benchmark covers one, five, and ten saved reports; partial and missing
evidence; a 200 KB raw fixture; and mixed mobile/desktop sources. It reports
median and p95 normalization runtime, peak traced Python allocations, fixture
size, Python/platform versions, and provider calls. These synthetic results
measure local JSON processing only and do not represent live PageSpeed,
Lighthouse, CrUX, or website latency.

Full offline verification:

```sh
uv run --locked --no-sync pytest -q -rs
uv run --locked --no-sync ruff check .
```

## Scope boundary

M9.0 provides evidence contracts, adapters, metric availability and baseline
field CWV classifications. It does not implement rendering analysis,
above-the-fold/below-the-fold analysis, optimization heuristics, live data
collection, or M9.1-M9.7 functionality.
