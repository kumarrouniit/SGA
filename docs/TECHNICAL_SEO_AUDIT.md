# M3 Deterministic Technical SEO Audit

## API

`POST /api/v1/seo/technical-audit` accepts exactly one of:

- `crawl_evidence`: a validated `CrawlResponse` from M2, for offline analysis.
- `crawl_request`: an explicit request to use the M2 crawler. This option
  requires `SGA_CRAWLER_ENABLED=true` and a loopback direct peer. It reuses
  the existing URL allowlist, DNS pinning, redirect validation, robots policy,
  proxy handling, response bounds, and timeouts.

The default and recommended audit path consumes supplied evidence and makes
no network requests. Neither path calls Claude.

Example evidence request:

```json
{
  "crawl_evidence": {
    "requested_url": "https://guavatrees.com/",
    "pages": [],
    "failures": [],
    "request_count": 0,
    "elapsed_ms": 0,
    "completed_at": "2026-10-13T10:00:00Z"
  }
}
```

The response contains deterministic audit and issue IDs, unique pages
analyzed, findings, unavailable checks, a summary, and for each finding:
rule ID, affected URL, evidence status, priority and rationale, observed
evidence, recommendation, confidence, timestamp, limitations, and suggested
acceptance test. Severity is intentionally not escalated to critical based
only on a 404 or missing metadata.

## Rules and evidence boundaries

Implemented rule IDs:

- HTTP: `HTTP_404_OBSERVED`, `HTTP_4XX_OBSERVED`,
  `HTTP_5XX_OBSERVED`, `SITEMAP_URL_HTTP_ERROR_OBSERVED`,
  `REDIRECT_LOOP_OBSERVED`,
  `URL_REDIRECT_OBSERVED`, `REDIRECT_CHAIN_OBSERVED`,
  `REDIRECT_TRACE_INCOMPLETE`, `URL_CHANGED_WITHOUT_REDIRECT_TRACE`.
- Metadata: `TITLE_MISSING_OR_EMPTY`, `TITLE_EMPTY_DECLARATION`,
  `TITLE_LENGTH_ADVISORY`, `TITLE_DUPLICATE`,
  `META_DESCRIPTION_MISSING_OR_EMPTY`,
  `META_DESCRIPTION_EMPTY_DECLARATION`,
  `META_DESCRIPTION_LENGTH_ADVISORY`, `META_DESCRIPTION_DUPLICATE`.
- Headings: `H1_MISSING`, `H1_MULTIPLE_REVIEW`, `EMPTY_HEADING`,
  `HEADING_HIERARCHY_GAP`.
- Canonical/robots: `CANONICAL_MISSING_ADVISORY`,
  `CANONICAL_INVALID_DECLARATION`, `CANONICAL_CONFLICT`,
  `META_ROBOTS_NOINDEX_OBSERVED`, `META_ROBOTS_INDEX_CONFLICT`,
  `META_ROBOTS_NOFOLLOW_OBSERVED`.
- Links: `INTERNAL_LINK_EMPTY_ANCHOR`,
  `INTERNAL_LINK_GENERIC_ANCHOR`, `LINK_GENERIC_ANCHOR_REVIEW`,
  `INTERNAL_LINK_TO_REDIRECT`, `INTERNAL_LINK_TO_CONFIRMED_4XX`.

Title and description length thresholds are advisories, not ranking rules.
Multiple H1 elements are informational review signals. A noindex directive is
shown as an advisory so an intentional exclusion is not automatically treated
as an error. Redirect destinations are observations; the audit cannot infer
whether a redirect or URL change is intended.

Internal links are marked as returning 4xx only if the target itself appears
in collected page or fetch-failure evidence with that status. Unfetched links
are not called broken; the response marks internal destination status
verification unavailable when needed. Sitemap URL observations are available
as partial crawl-discovery evidence, but `site_discovery_complete` and
`crawl_coverage_complete` remain false; the audit does not claim exhaustive
sitemap or site coverage. Sitemap contents are not retained, so sitemap
consistency checks remain explicitly unavailable. `robots.txt` content is not
included in the M2 response. A sitemap URL is flagged only when the same crawl
contains a directly observed 4xx/5xx response for that URL; unvisited sitemap
entries are not classified as broken. The implementation does not claim Google
indexing status or Google's selected canonical.

## Determinism, limits, and reports

The engine deduplicates pages by requested URL, sorts findings by rule/URL/ID,
and derives IDs from normalized URL, rule, and stable evidence discriminators.
Finding timestamps come from crawl completion or page-fetch timestamps. Legacy
or empty evidence is handled as unavailable; malformed values are rejected by
Pydantic validation. Input page, list, and text sizes are bounded by the M2
evidence schema, and one audit runs at a time per application process.

Report files are generated locally from saved evidence, never by triggering a
production crawl:

```sh
uv run python scripts/generate_technical_seo_reports.py crawl-evidence.json \
  --output-dir reports/technical-audit
```

The three output names are `technical_seo_audit.json`,
`TECHNICAL_SEO_REPORT.md`, and `SEO_IMPLEMENTATION_PLAN.md`. Performance
measurements can be repeated without network access or Claude:

```sh
uv run python scripts/benchmark_technical_audit.py
```

The benchmark uses synthetic evidence with the maximum 10 pages and 2,000
internal links. It measures analysis time and traced Python memory on the
machine where it is run. One observed run on the reported Intel Core i5,
8 GB MacBook Pro (Python 3.12.11, macOS x86_64) took 181.498 ms at the median
and 290.606 ms at p95 over 25 iterations, with 1,068,347 bytes peak traced
Python memory. This is an offline synthetic workload measurement, not a
production crawl or a before/after optimization claim; timings vary by host
load and runtime.
