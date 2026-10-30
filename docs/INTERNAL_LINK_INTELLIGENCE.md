# Internal Link Intelligence (M4B)

`POST /api/v1/seo/link-audit` runs deterministic, read-only analysis on M2
`CrawlResponse` evidence. Offline evidence is the default and does not invoke
the crawler, make HTTP requests, or call Claude.

Exactly one input source is required: `crawl_evidence` or `crawl_request`.
The optional crawler mode follows the existing M2 enable flag, authorized
hostname allowlist, loopback-caller check, DNS pinning, robots policy, and
bounded crawl limits. Link-audit request bodies are capped at 10 MB and only
one audit runs at a time in each process.

## Offline request

```json
{
  "crawl_evidence": {
    "requested_url": "https://guavatrees.com/",
    "pages": [],
    "failures": [],
    "request_count": 0,
    "elapsed_ms": 0
  },
  "target_topic_mappings": [
    {
      "url": "https://guavatrees.com/tree-pruning",
      "keywords": ["tree pruning"]
    }
  ],
  "brand_names": ["Guava Trees"]
}
```

`target_topic_mappings` are caller-attested topic evidence. Exact- and
partial-match classifications are not produced without a supplied target
keyword mapping. Without it, descriptive anchors remain descriptive. Anchor
relevance uses page titles, extracted headings, URL paths, available content
summaries/text, and supplied topic evidence; when those do not provide a
reliable basis, relevance is `not_assessed`.

## Evidence and analysis

Every graph observation records the source, raw href, validated normalized
destination, anchor label, `rel` tokens, context when extracted, source
fetch/crawl timestamps, verification status, and any matching M3 issue IDs.
Normalization removes fragments but preserves query strings. Page-level graph
statistics count outgoing links from successfully extracted source pages and
incoming links from verified source observations. Observations from pages
without successful link extraction remain visible but do not affect the
verified graph.

Anchor classes are branded, exact match, partial match, generic, naked URL,
image alternative text, empty, and other descriptive. Image alt text is taken
only from the crawled `<img alt>` evidence; ARIA and title labels are preserved
separately. The audit records natural-variation, ambiguity, and possible
misleading-label review candidates qualitatively; it enforces no density or
distribution percentages.

The request rejects URL credentials across supplied crawl URLs, sitemap and
discovery entries, canonical and redirect evidence, internal and outbound
links (including raw hrefs), image URLs, structured-markup source URLs, crawl
failures, and topic mappings before analysis or report generation.

`rel` is preserved as normalized tokens. An empty token list means no
qualifying `rel` attribute. `nofollow`, `sponsored`, `ugc`, and combinations
are recorded; a `dofollow` token is never required and `nofollow` is not by
itself an error.

M3 remains the source of confirmed 4xx and observed-redirect issue IDs.
M4B stores those references with the graph observation instead of creating
duplicate destination findings. Unvisited destinations are `unverified`, not
broken. No new HTTP requests are made to resolve them.

Pages without observed incoming links are `orphan_candidate` unless the
evidence explicitly contains a complete site-discovery set and successful
complete link extraction for every discovered page. The M2 crawler does not
claim site-discovery or crawl-coverage completeness by default; page evidence
also explicitly records when the per-page link cap truncated extraction. Its
normal output cannot produce a confirmed orphan.

## Saved-evidence reports

Generate all three reports from a saved M2 crawl JSON:

```sh
uv run python scripts/generate_link_intelligence_reports.py crawl-evidence.json \
  --output-dir reports/link-audit
```

The command writes `link_intelligence_audit.json`,
`LINK_INTELLIGENCE_REPORT.md`, and `LINK_IMPLEMENTATION_PLAN.md`. A saved M4B
audit response can also be passed to render the reports without re-analysis.
Markdown strings are JSON-quoted and HTML-escaped so crawled text cannot create
new headings, links, or instruction-like report content. Report generation is
offline.

The implementation plan ties each recommendation to source/destination URLs,
priority rationale, implementation guidance, and acceptance tests. Human
approval is required before any future code or content change; the system does
not insert links or modify a website.

## Offline benchmark

Run the synthetic 10-page / 2,000-link benchmark (25 iterations):

```sh
uv run python scripts/benchmark_link_intelligence.py
```

It reports the Python/runtime platform, median and P95 audit time, and peak
traced Python allocations. It is an uncontrolled synthetic measurement, not a
before/after comparison or a live-site performance claim.

Focused tests:

```sh
uv run --locked --no-sync pytest -q tests/test_link_audit.py tests/test_crawler.py
```
