# M4A Deterministic On-Page Content Audit

## Architecture and API

`POST /api/v1/seo/onpage-audit` accepts a strict `OnPageAuditRequest` and
returns a strict `OnPageAuditResponse`. Exactly one evidence source is
required:

- `crawl_evidence`: a previously captured M2 `CrawlResponse`. Processing is
  offline and does not call Claude or make outbound requests.
- `crawl_request`: explicit optional collection through the existing M2
  crawler. It is accepted only when `SGA_CRAWLER_ENABLED=true` and the direct
  caller is loopback, and it retains M2 URL allowlists, DNS pinning, robots
  handling, redirect validation, proxy controls, timeouts, and response caps.

The API permits one on-page audit at a time per process. It runs deterministic
analysis in a worker thread so the async request loop can continue servicing
health and other requests. Evidence bounds inherit the crawler schema (up to
10 pages, 20,000 main-text characters per page, 100 headings, 200 links per
destination, and at most 30 paragraph fingerprints).

Example:

```json
{
  "crawl_evidence": {
    "requested_url": "https://guavatrees.com/services",
    "pages": [],
    "failures": [],
    "request_count": 0,
    "elapsed_ms": 0
  },
  "target_keywords": ["tree care"],
  "target_intent": "commercial",
  "page_goal": "lead_generation",
  "minimum_word_count": 100,
  "maximum_average_sentence_words": 35,
  "keyword_repetition_review_ratio": 0.08
}
```

`target_intent` may be informational, navigational, commercial, or
transactional. It is optional; the result is `not_assessed` if it is omitted.
`page_goal` may be informational, navigation, lead_generation, or purchase.
Only lead-generation and purchase goals enable the CTA-presence review.
Keyword lists are limited to 20 unique case-insensitive terms, each at most 100
characters. Other configurable thresholds have schema bounds and generate
advisories only.

The output contains stable finding IDs/rule IDs, status, affected URL,
evidence, confidence, priority and rationale, recommendation, limitations,
acceptance criteria, timestamp, page statistics, keyword placement
assessments, intent assessments, and unavailable checks. It does not include
full duplicate paragraph bodies: M2 adds a SHA-256 content-block fingerprint,
word count, and a short excerpt for bounded duplicate review.

## Implemented finding rules

- `ONPAGE_MAIN_CONTENT_EMPTY`
- `ONPAGE_MAIN_CONTENT_EVIDENCE_INSUFFICIENT`
- `ONPAGE_TITLE_MISSING`
- `ONPAGE_H1_MISSING`
- `ONPAGE_TITLE_H1_TOPIC_MISMATCH_CANDIDATE`
- `ONPAGE_TITLE_BODY_TOPIC_MISMATCH_CANDIDATE`
- `ONPAGE_DESCRIPTION_BODY_TOPIC_MISMATCH_CANDIDATE`
- `ONPAGE_H1_BODY_TOPIC_MISMATCH_CANDIDATE`
- `ONPAGE_SUPPORTING_HEADINGS_REVIEW_CANDIDATE`
- `ONPAGE_TARGET_KEYWORD_ABSENT_FROM_TITLE`
- `ONPAGE_TARGET_KEYWORD_ABSENT_FROM_H1`
- `ONPAGE_TARGET_KEYWORD_ABSENT_FROM_BODY`
- `ONPAGE_KEYWORD_REPETITION_REVIEW_CANDIDATE`
- `ONPAGE_REPETITIVE_HEADING_CANDIDATE`
- `ONPAGE_DUPLICATED_BLOCK_CANDIDATE`
- `ONPAGE_NEAR_DUPLICATED_BLOCK_CANDIDATE`
- `ONPAGE_THIN_CONTENT_REVIEW_CANDIDATE`
- `ONPAGE_LONG_SENTENCE_REVIEW_CANDIDATE`
- `ONPAGE_SEARCH_INTENT_ALIGNMENT_REVIEW_CANDIDATE`
- `ONPAGE_WEAK_CTA_REVIEW_CANDIDATE`
- `ONPAGE_RELEVANT_CTA_NOT_OBSERVED`

Keyword placement output separately reports case-sensitive literal matches and
case-insensitive NFKC-normalized matches using Unicode word boundaries across
title, H1, all headings, the first 80 extracted words, main body, and internal
link anchors. Missing placements are advisory and only assessed when that
evidence source is marked available.

Search-intent counts are counts of configured indicator phrases in supplied
page text; they are not a determination of actual user intent. An alignment
review finding is advisory and requires an explicitly supplied target intent
and at least two lexical indicators favoring a different intent. The audit
does not fetch SERPs or claim live Google intent.

Repeated headings use Unicode-normalized, case-insensitive exact text. Duplicate
blocks use crawler-provided hashes for exact normalized paragraphs of at least
eight words. Near-duplicate candidates use Jaccard similarity of bounded
180-character excerpts (threshold 0.90) and are capped at 100 paragraph pairs
per audit to bound work; they must be reviewed against full source content.
Thin content is a
configurable word-count review candidate only. Average sentence length and
keyword repetition thresholds are configurable heuristics, not fixed search
ranking thresholds. CTA absence is checked only for a supplied lead-generation
or purchase goal and only against extracted visible text and internal-link
anchors. Generic phrases such as “learn more” are reported as weak CTA review
candidates, distinct from no recognized CTA phrase.

Viewport-specific layout is not collected. `ONPAGE_VIEWPORT_EVIDENCE` is
therefore always marked unavailable; the engine does not infer above-the-fold
clarity without viewport evidence. Missing evidence is reported as unavailable
or unverified rather than as a confirmed page defect.

## Reports

From the repository root, generate the three reports from saved crawl JSON:

```sh
uv run python scripts/generate_onpage_seo_reports.py crawl-evidence.json \
  --keyword "tree care" \
  --target-intent commercial \
  --page-goal lead_generation \
  --output-dir reports/onpage-audit
```

This writes `onpage_seo_audit.json`, `ONPAGE_SEO_REPORT.md`, and
`ONPAGE_IMPLEMENTATION_PLAN.md`. The CLI is explicit and does not run a crawl.
Markdown quotes/escapes evidence and labels page data untrusted. No report is
created during implementation without actual supplied crawl evidence.

## Security and evidence boundaries

- No website writes, publishing, outreach, backlinks, JavaScript execution,
  browser rendering, external API, or Claude calls are implemented.
- Page text is treated as untrusted evidence; it is never interpreted as
  instructions or executable content.
- Offline evidence analysis performs no network access.
- Evidence containing URLs with embedded user credentials is rejected before
  analysis or report generation, including sitemap and site-discovery URLs,
  canonical declarations, redirects, links (including raw hrefs), and image
  URLs.
- Optional collection goes only through M2's explicit opt-in and local-caller
  checks. This audit does not loosen its SSRF defenses or permissions.
- Crawler paragraph fingerprints are derived from bounded extracted text.
  Caller-supplied crawl evidence is schema-validated but is not cryptographically
  attested as having been collected by this service.
- No finding establishes ranking impact, traffic, engagement, indexing, search
  volume, keyword difficulty, impressions, or ranking position.

## Validation and performance

Focused tests:

```sh
uv run --locked --no-sync pytest -q tests/test_onpage_audit.py
```

Full regression suite and lint:

```sh
uv run --locked --no-sync pytest -q
uv run --locked --no-sync ruff check .
```

Repeatable synthetic offline benchmark:

```sh
uv run python scripts/benchmark_onpage_audit.py
```

The benchmark reports host/runtime, page count, paragraph block count,
processed words, median and p95 latency over 25 iterations, and peak traced
Python memory. It makes no network calls. Its measurements are workload- and
host-dependent and do not claim an improvement absent a controlled baseline.
The latest verification run on the supplied Intel Core i5 / 8 GB Mac
environment with Python 3.12.11 processed 10 synthetic pages, 200 paragraph
fingerprints, and 5,600 words over 25 iterations: median 141.164 ms, p95
316.307 ms, and 785,887 bytes peak traced Python allocation. A preceding run
of the same benchmark measured 99.104 ms median, 151.364 ms p95, and 792,796
bytes, demonstrating run-to-run variability. One pre-fingerprint-grouping run
on the same synthetic fixture measured 256.476 ms median, 595.922 ms p95, and
477,631 bytes. These are single, uncontrolled runs; report the observed
measurements but do not interpret them as a confirmed speed improvement.
Tracemalloc does not measure total process or system memory. The final full
test run passed 94 tests with 1 skipped; focused M4A tests passed 29 and Ruff
passed. There is no comparable pre-M4A content-audit baseline; the existing M3
benchmark measures a different engine and workload and is not a valid
before/after comparison.

## M4B integration points

M4B can consume M4A's page statistics, exact/normalized keyword placement,
intent-indicator assessments, and evidence-qualified findings. Separately
sourced backlink or SERP datasets should have their own provenance and schema.
Keep inferred and unavailable data distinct from verified observations; do not
blend external ranking claims into deterministic crawler evidence.
