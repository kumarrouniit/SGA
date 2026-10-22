# M9.1 Core Web Vitals Intelligence

M9.1 extends the M9.0 saved-evidence foundation with deterministic LCP, INP,
and CLS assessments, source-linked Lighthouse diagnostics, cautious candidate
investigation opportunities, and JSON/Markdown reporting. It accepts only
caller-supplied Lighthouse, PageSpeed Insights, or CrUX JSON. It does not fetch
URLs, invoke a browser, contact Google or Anthropic, crawl a site, or make
website changes.

## Architecture and trust boundary

The FastAPI route delegates through `MainAgent` to the SEO Agent's
`PerformanceEvidenceEngine`. That engine has no HTTP client and is not routed
through the Claude model router. M9.1 extends the existing endpoint and response
contract; it adds no independently routed LLM. The API retains the existing
single-worker service policy and applies a dedicated nonblocking audit slot.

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
- Page-level field LCP, INP, and CLS are threshold-classified only from eligible
p75 evidence. Separate origin-level context assessments may be reported but
never replace missing page evidence.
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
- A per-scope, per-device assessment reports its eligible metric coverage.
  Page and origin assessments remain separate; mobile and desktop are never
  averaged together.
- An overall `good` status is returned only when page-level field p75 values
  exist for all three Core Web Vitals on every requested device. Missing,
  unsupported, or conflicting required metrics produce `insufficient_data` or
  `conflicting`, never an overall pass.
- TBT, long tasks, JavaScript execution, and other Lighthouse diagnostics are
  retained as lab evidence only. They are not converted into INP or treated as
  proof of a responsible event handler. LCP subpart timings are not generated
  when the source does not provide compatible measured values. An LCP element
  is recognized only through its explicit Lighthouse audit, not inferred from
  image size or markup.
- A source must explicitly declare `completeness: "complete"` before its
  supplied metric values can support an assessment. Partial, truncated, and
  unknown-completeness values remain in the normalized evidence but do not
  establish an available aggregate result.

The JSON response preserves the bounded raw source records, normalized
observations, per-device/page-origin CWV assessments, diagnostic coverage,
source references, metric availability, contradictions, and limitations.
Diagnostics are `observed`, `candidate`, or `not_assessed`; a diagnostic being
unassessed is not a passing result. Candidate opportunities require both a
non-good page field CWV finding and a compatible source-linked diagnostic.
They identify a proposed investigation, use low confidence, require human
review, and include an evidence-based acceptance test. They do not claim a
verified cause or guaranteed performance or ranking improvement.

During normalization, each source evidence digest is computed once and reused
for that source's metric, diagnostic, and provenance records; request
serialization independently includes its computed digest when forming the
stable audit ID.

The report renders CWV status and metric coverage, diagnostic states, candidate
opportunities, evidence IDs, limitations, and follow-up acceptance tests.
Untrusted source snippets are not inserted into diagnostic prose; Markdown
content is escaped, and the existing approved-root, fixed-filename writer and
symlink protections remain in force.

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

The benchmark retains the M9.0 one/five/ten-report, partial, 200 KB, and mixed
device scenarios and adds complete CWV, five/ten independent page audits,
field-plus-lab diagnostics, missing and conflicting evidence, fold evidence at
mobile and desktop viewports, and aggregate report rendering. It reports median
and p95 batch runtime, peak traced Python allocations, fixture size,
request/report counts, Python/platform versions, and provider calls. These
synthetic results measure local processing only; they do not represent live
PageSpeed, Lighthouse, CrUX, or website latency.
The API accepts one requested page per audit and up to 20 evidence sources;
the source-batch benchmark includes that schema maximum and does not imply
that the endpoint accepts a multi-page batch request.

Scoped static analysis (with the project interpreter):

```sh
uv tool run --from pyright pyright --pythonpath .venv/bin/python \
  src/sga/performance src/sga/api.py src/sga/agents/main_agent.py \
  src/sga/agents/seo_agent.py tests/test_performance_evidence.py \
  scripts/benchmark_performance_evidence.py
uv run --locked --no-sync ruff format --check .
```

Full offline verification:

```sh
uv run --locked --no-sync pytest -q -rs
uv run --locked --no-sync ruff check .
```

## M9.2 rendered fold evidence

M9.2 is an additive extension to `POST /api/v1/seo/performance-evidence-audit`.
The existing `MainAgent` → SEO Agent → `PerformanceEvidenceEngine` path and
report writer are reused. No new route, LLM request, network client, browser
automation, or collection service is added. Existing requests may omit
`rendered_page_evidence`; their audit and evidence SHA-256 references retain
their pre-M9.2 digest inputs.

Each optional `rendered_page_evidence` object is attached to its existing
source and therefore inherits that source's device, timestamp, completeness,
URL, and evidence reference. The validated object records:

- A bounded capture ID and declared rendered-browser or trace method.
- Viewport width/height, DPR, measured fold boundary, and optional
  above-fold-paint time.
- Explicit hero and primary-content visibility, optional LCP resource ID, and
  bounded resource/layout-shift records.
- Resource identity/type/role, rendered coordinates and fold classification,
  criticality, loading behavior, priority, render-blocking status, dimensions,
  image format, and discovery/request/load times where available.
- Whether resource and shift inventories are complete, with a bounded total
  resource count.

Coordinates must agree with the declared fold position. Unknown rendered
position is allowed only without coordinates. Source HTML order is never used
to infer visibility. Source/page/device scoping is preserved; mobile and
desktop are assessed separately. Lab CWV observations remain distinct from
field p75 values. Layout-shift traces may be linked to page field CLS on the
same device but do not establish causality.

Response validation recomputes evidence-reference digests and the audit ID
from the response provenance, rejects duplicate source/reference identifiers,
and prevents evidence links from crossing requested URL or device boundaries.
It reconstructs the bounded fold inputs from those references and recomputes
fold findings, rejecting serialized status promotions or evidence links that do
not match the source-derived assessment.
When rendered evidence from a device identifies more than one audited final
page, fold findings for that device abstain rather than combine the pages.
Rendered fold findings also abstain when a source has no provable page URL,
its declared audited URL conflicts with its normalized report URL, or its
CrUX record is origin-scoped rather than page-scoped. URL comparisons use the
existing authorized canonicalizer; origin-level CWV evidence cannot establish
rendered page geometry.
These consistency checks do not authenticate a caller or the truth of supplied
measurements.

The response supplies one stable `fold_findings` item per requested device and
category:

| Category | Evidence evaluated |
|---|---|
| `viewport` | Rendered viewport, DPR, and fold boundary |
| `hero_primary_loading` | Explicit hero/primary visibility |
| `lcp_discovery_priority` | LCP identity, discovery time, and fetch priority |
| `render_blocking_resources` | Explicit CSS/script render-blocking signals |
| `critical_image_dimensions` | Dimensions and declared format of critical/LCP images |
| `critical_font_loading` | Critical font loading mode and completion timing |
| `layout_shift_evidence` | Supplied layout-shift events and trace completeness |
| `below_fold_image_loading` | Explicitly below-fold, noncritical image loading, dimensions, and format |
| `deferred_noncritical_resources` | Noncritical script scheduling and blocking signals |
| `early_noncritical_downloads` | Explicitly noncritical requests before above-fold paint |
| `resource_volume` | Complete inventory count; more than 30 is a local review heuristic |
| `critical_lcp_lazy_loading` | Whether the explicitly identified LCP resource is lazy-loaded |

States are `observed`, `candidate`, `not_assessed`, and
`insufficient_evidence`. Missing, partial, or contradictory rendered evidence
does not become a positive performance result. Candidate severity reflects a
supplied signal only and every candidate includes evidence references,
limitations, an acceptance test, and a human-reviewed proposed action.
Lazy-loading suggestions are limited to explicitly below-fold noncritical
images; their dimensions and declared formats are included, and the LCP asset
is assessed separately. Early-download candidates require an explicit
noncritical label, request start, and above-fold paint timing. More than 30
resources is not a web standard or proof of excess. No finding claims that a
resource caused LCP, INP, or CLS or guarantees an optimization outcome.
An inventory count alone does not prove that image criticality, fold position,
font criticality, or script criticality is known; those absence findings remain
insufficient when the corresponding resource attributes are missing.

M9.2 adds focused positive, candidate, incomplete, contradictory, boundary,
device-isolation, report, API-path, and no-network tests to
`tests/test_performance_evidence.py`. To run the full offline regression and
lint:

```sh
uv run --locked --no-sync pytest -q -rs
uv run --locked --no-sync ruff check .
uv run --locked --no-sync ruff format --check .
```

The synthetic benchmark's fold scenarios are local/offline and report no
provider calls. Use the 20-iteration command above for the documented workload.

## Scope boundary

M9.2 analyzes caller-supplied saved evidence only. It does not implement live
collection, browser rendering or interaction traces, independent evidence
authentication, causal verification, remediation execution, or website/CMS
changes. A declared capture method, timestamp, completeness label, and evidence
digest are not authenticated proof of issuer identity.
