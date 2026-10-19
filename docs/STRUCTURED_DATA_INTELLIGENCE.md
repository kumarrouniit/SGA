# Structured Data Intelligence (M8.0)

## Scope and safety

`POST /api/v1/seo/structured-data-audit` validates only supplied M2 crawl
evidence by default. Its optional crawl-request form is available only when
`SGA_CRAWLER_ENABLED=true`, with the existing loopback-caller, HTTPS M2 host
allowlist, DNS pinning, robots, redirect, timeout, response-size and concurrency
controls. No model, external context, or Schema.org resource is fetched. The
audit is deterministic and read-only; recommendations are for human review.

M2 does not retain entire HTML documents. The crawler now retains bounded
structured-markup fragments only: at most 40 fragments and 100 KB per page,
with each fragment capped at 20,000 characters. Older saved crawl responses
remain valid and are marked as lacking structured-markup source evidence.
Truncated capture is reported rather than treated as complete evidence.

## M8.0 parser and validation subset

- **JSON-LD:** bounded JSON objects, arrays, `@graph`, nested typed entities,
  multiple types and IDs/references are normalized. Duplicate object keys,
  invalid JSON constants, malformed JSON and empty blocks are reported.
  Schema.org contexts are recognized locally; custom and remote contexts are
  never downloaded or expanded.
- **Microdata:** captured `itemscope`, `itemtype`, `itemprop`, `itemid`, nested
  scopes and common attribute-backed values are interpreted. `itemref` is
  reported unavailable because the analyzer does not follow references
  outside a captured fragment.
- **RDFa:** the supported local subset is `typeof`, `property`, `vocab`,
  `prefix`, `resource` and `about`, including nested typed property resources.
  `rel`, `rev`, `inlist`, `datatype`, undeclared prefixes and other unsupported
  semantics are marked unavailable. This is not a complete RDFa processor.

The normalized model retains page timestamp and source-block references. The
M8.0 versioned vocabulary subset covers selected properties for Article,
BreadcrumbList, LocalBusiness, Offer, Organization, Person, PostalAddress,
Product, Service, WebPage and WebSite. It checks only known value shapes,
does not require optional properties, and treats unmapped vocabulary as
unavailable rather than invalid. It does not implement Google rich-result
eligibility, comprehensive Schema.org validation, search-feature policy, or
content truth verification.

Entity IDs and finding IDs are stable hashes of observed scope and evidence.
Same-identifier conflicting declarations and unresolved local references are
reported for review; cycles are permitted. There is no remote dereferencing.
Input boundaries are 10 pages per crawl, 40 markup blocks and 100 KB of
structured markup per page, 20,000 characters per block, 12 nested entity
levels, 1,000 entities per audit, 100 properties per entity, and a 10 MB HTTP
body.

## Reports

`sga.structured_data.reports.write_reports(audit, output_dir,
approved_root=settings.report_output_root)` writes exactly:

- `structured_data_audit.json`
- `STRUCTURED_DATA_REPORT.md`
- `STRUCTURED_DATA_IMPLEMENTATION_PLAN.md`

The configured root must exist. Writes use the shared approved-root path
security helper and reject traversal, out-of-root destinations and symlink
components. Markdown escapes untrusted property values. Reports contain only
validated audit output; they do not write schema markup or alter a website.

## Offline tests and benchmark

```sh
uv run --locked --no-sync pytest -q tests/test_structured_data.py
uv run --locked --no-sync python scripts/benchmark_structured_data.py --iterations 100
```

The synthetic benchmark reports Python and OS information, page/entity/input
counts, median and p95 latency, and peak traced allocations separately for
single JSON-LD, multiple blocks, graph, mixed Microdata/JSON-LD, RDFa,
malformed input and the maximum markup-size boundary. It is offline and does
not represent live crawl or provider performance.
