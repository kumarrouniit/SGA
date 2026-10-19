# Structured Data Intelligence (M8.3)

## Scope and safety

`POST /api/v1/seo/structured-data-audit` validates only supplied M2 crawl
evidence by default. Its optional crawl-request form is available only when
`SGA_CRAWLER_ENABLED=true`, with the existing loopback-caller, HTTPS M2 host
allowlist, DNS pinning, robots, redirect, timeout, response-size and concurrency
controls. Deterministic validation makes no model calls. The audit is
read-only; recommendations are for human review.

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

The normalized model retains page timestamp and source-block references.

## M8.1 Schema.org validation

The offline vocabulary subset is versioned as `schema.org-v30.1-supported-subset.2`,
reviewed on 2026-10-19 against the official versioned [Schema.org V30.1
vocabulary](https://schema.org/version/30.1/), the [Schema.org release
information](https://schema.org/docs/releases.html), the [current JSON-LD
vocabulary snapshot](https://schema.org/version/latest/schemaorg-current-https.jsonld),
and referenced term definitions. The registry describes selected type
inheritance, property domains, and expected ranges for Organization,
LocalBusiness, Service, WebPage, WebSite, Article, BlogPosting, BreadcrumbList,
FAQPage, HowTo, their nested entities, and supporting properties.
The supported subset also includes `AggregateRating` and selected Review and
rating properties used by the claim-verification checks. These terms allow
shape validation; they do not establish rating or review authenticity.

Recognized ranges include text, HTTP(S) URLs, ISO dates/date-times, numeric
values, and bounded nested entity types. Domain mismatches and property shape
problems are review findings, not proof that Schema.org markup is invalid:
Schema.org is not treated as a closed-world validation language. Unknown
Schema.org terms are advisory and extension vocabularies are marked
unvalidated; neither is rejected because it is absent from this subset.
Unresolved/remote contexts are not downloaded or expanded.

The registry records the verified supersession of `employees` by `employee`
as an advisory finding, with a reference to the official
[employees term page](https://schema.org/employees). No other term is marked
deprecated unless an official term definition in the bundled subset explicitly
identifies a replacement. Type/property data is intentionally partial and the
review date is not an upstream promise that the snapshot is current forever.

## M8.1 Google Search policy

Google rules are isolated from Schema.org range validation in a separate
registry, versioned `google-search-central-snapshot-2026-10-19.1`. The sources
are the official [Search feature
gallery](https://developers.google.com/search/docs/appearance/structured-data/search-gallery),
[Organization](https://developers.google.com/search/docs/appearance/structured-data/organization),
[Local business](https://developers.google.com/search/docs/appearance/structured-data/local-business),
[Article](https://developers.google.com/search/docs/appearance/structured-data/article),
and [Breadcrumb](https://developers.google.com/search/docs/appearance/structured-data/breadcrumb)
documentation. The policy window is 180 days; when it expires, Google policy
checks become unavailable until the documentation is reviewed and the bundled
date is explicitly refreshed.

- Organization has no Google-required properties; applicable properties are
  recommendations only.
- LocalBusiness requires `name` and a usable `PostalAddress`-typed `address`
  for its documented feature. A plain address string does not satisfy that
  Google-specific shape requirement.
  No particular LocalBusiness subtype is inferred for Guava Trees.
- Article/BlogPosting has no required properties in the current guide; `headline`,
  `image`, dates, `author`, and `publisher` are recommended.
- Breadcrumb requires an `itemListElement` list with at least two ordered
  `ListItem` entries. Positions and labels are checked; `item` can be omitted
  for the final entry.
- The FAQPage and HowTo feature pages currently redirect. Historical Google
  guidance described restricted/desktop-only display, but the analyzer marks
  current availability `NOT_ASSESSED` and requires a policy review rather than
  claiming eligibility.
- No Google rich-result feature is asserted for Schema.org `Service`,
  `WebPage`, or `WebSite`. Their general Schema.org markup may still be useful.

Missing recommended properties are informational, never fatal. The checks do
not guarantee display, ranking, feature eligibility, or truthfulness. All
business identity, address, contact, service, editorial, and navigation claims
remain subject to human comparison with visible content and source evidence.
M8.1 does not infer Google policy from model output or fetch a policy at
runtime.

## M8.2 visible-content claim assessments

Each in-scope declared claim is represented in the additive
`claim_assessments` response field. An assessment records a stable claim ID,
entity ID, source page, structured property path and value, M8.2 rule version,
source references, M2 observation timestamps, evidence sufficiency,
limitations, a human-review action, and an acceptance test. The statuses are
`supported`, `conflicting_evidence`, `review_required`, and `not_assessed`.

`supported` means only that a supplied structured-data value has a direct match
in bounded M2 page evidence such as the extracted title, heading, visible text,
link, image, or canonical URL. It is not independent verification of the
underlying business or editorial fact. If a value is absent from bounded text,
the result is review-required or not-assessed, never a contradiction by
default. Conflicts are reported for explicit contradictory page metadata,
publication/modification dates, or same-identifier entity declarations. Nested entity values and external references remain
structured and are not flattened or fetched. Cross-page references are not
required to resolve in this audit; only unresolved same-page fragment
references retain the existing diagnostic.

The audit reuses the M2 source fields also consumed by M4A/M6 (title, headings,
text, content blocks, metadata, links, images and timestamps). Optional saved
M4A and M6 audit responses may be supplied alongside the exact saved crawl
evidence. Their page URLs and audit timestamps are checked against that crawl;
matching source references are attached only as related review pointers and
never upgrade a claim's M2 status. These derived audit payloads are caller
supplied and are not independently authenticated. Ratings and
reviews remain `review_required` even if a matching string appears, because
the available page text alone is not reliable corroboration. Article
publication/modification dates are compared only with explicit page text and
never inferred from the crawl timestamp. Breadcrumb structural validation
remains distinct from navigation-visibility verification.

The result JSON includes all claim assessments. Markdown report and
implementation-plan output include status, evidence references and
limitations, escaped using the existing safe renderer. Claim values missing
evidence are not recommended for deletion. Existing request fields and deterministic behavior are unchanged; the claim
assessments and optional derived-evidence inputs are additive.

## M8.3 optional semantic review

The existing endpoint accepts the additive `use_claude_semantics` boolean.
It defaults to `false`; legacy M8.0–M8.2 requests therefore remain
deterministic and make zero provider calls. When explicitly enabled, the
existing Main Agent delegates to the structured-data agent, which runs the
deterministic engine first and preserves those findings if credentials,
capabilities, budget, provider availability, or output validation prevents
semantic completion.

Single-page claim review routes through the approved Balanced model at medium
effort. Multi-page or multi-entity reviews route through Advanced at high
effort. The existing registry, structured-output validator, shared
process-local budget coordinator, single inference slot, retry/timeout
controls, and one-worker deployment restriction are reused. There is no
model-selection request. Multi-process durable budget coordination is not
implemented; deployment must remain single-worker/single-host for these
in-process limits.

Semantic advisories are separate from deterministic findings. The strict
output schema restricts recommendations and limitation statements; each
summary must be a continuous excerpt from cited bounded evidence. Evidence
references must be included in the prompt and resolve to the advisory's page;
optional entity IDs must resolve to that page as well. Cross-page references,
unsupported summaries, unsupported Google eligibility claims, and malformed
outputs fail closed to deterministic results. Caller-supplied excerpts remain
unverified and are not independent facts. Truncated excerpts and incomplete
source extraction are explicitly represented in the prompt. Every accepted
advisory requires human review and cannot override the local Schema.org or
Google policy registries.

The JSON audit and Markdown report include semantic status and, when available,
model tier, approved model ID, effort, token usage, estimated/reconciled cost,
latency and retry count. The implementation plan lists semantic review steps
but never generates or publishes markup.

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
uv run --locked --no-sync pytest -q tests/test_structured_data_agent.py
uv run --locked --no-sync pytest -q
uv run --locked --no-sync ruff check .
uv run --locked --no-sync python scripts/benchmark_structured_data.py --iterations 100
```

The synthetic benchmark reports Python and OS information, page/entity/input
counts (including markup and visible-text bytes), median and p95 latency, and
peak traced allocations for Organization, LocalBusiness, Service, WebPage,
WebSite, Article, BlogPosting, BreadcrumbList, FAQPage, HowTo, large and
conflicting entity graphs, conflicting metadata, unavailable content and
markup extraction, maximum visible-text and markup-size boundaries, unsupported
and malformed vocabulary, and mixed formats. It is offline and does not
represent live crawl or provider performance.
