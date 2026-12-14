# Competitor homepage collection repair

The deployed result is `17369cc4-a615-47dc-a574-fd469d3c8040`: execution completed with four successful market batches and no failed checks. The browser-downloaded Markdown matches the generated report byte-for-byte (112,056 bytes).

## What changed

- A valid HTTP 2xx homepage with extracted text is retained when an auxiliary sitemap request fails. The auxiliary failures remain in the evidence manifest.
- Redirects between a candidate's bare and www hostname are accepted within the same explicitly scoped public host pair.
- Empty pages, non-success page responses, cross-domain destinations, unverifiable robots policies, private addresses and TLS failures remain rejected.
- If the domain-overlap lookup yields no usable homepage, one bounded DataForSEO live organic search uses an observed phrase from the first-party homepage, with the requested market and English language. All title segments and headings are considered, so brand-only segments cannot hide the service phrase.
- Google redirect wrappers are resolved from explicit destination URLs or SERP breadcrumbs. Opaque redirect tokens are not treated as hostnames. The candidate still passes normal public DNS, robots and TLS checks.
- Up to ten search results are considered and at most three distinct candidate homepages are retained per market. No automatic paid retries were introduced. Connection notices now state the possible additional billable fallback per market.
- Bounded search response fields are retained with the report so parsing repairs can reuse paid evidence. Previously saved failed domain discovery is also reused.
- Homepage comparison mode records observable heading structure and extracted-text extent. It leaves service coverage unassessed and does not manufacture business profiles, competitive qualifications, ranking conclusions or content gaps.
- Selective provider retries preserve completed backlinks and successful market batches; the final retry requested only the missing US market. The dashboard identifies competitor coverage as market-based rather than an unknown page count.

## Live result and practical scope

| Search market | Collected candidate homepage | Observed comparisons | Service coverage |
| --- | --- | --- | --- |
| USA | www.websitemagazine.com | 2 | Not assessed |
| India | www.sw-xperts.com | 2 | Not assessed |
| UAE | www.einforma.com | 2 | Not assessed |
| Saudi Arabia | softwareexperts.pro | 2 | Not assessed |

All four used the homepage phrase `Software Experts`. A search-market filter is not evidence of a company's location or direct business competition. Some results are publishers or directories. The report explicitly retains insufficient business qualification; these are sampled search-result homepage comparisons, not a verified list of direct competitors. The collector is functional, while deeper business qualification and comparable service-page evidence remain necessary for a full competitive strategy.

## Verification

- 1,005 regression tests passed, three skipped. Ruff, JavaScript syntax and whitespace checks passed.
- Collector tests cover auxiliary failures, www redirects, invalid pages, domain restrictions, market-filtered fallback, opaque Google links and preserving successful markets.
- Final live history status: completed; competitors 4/4 markets, four successful and zero failed batches.
- Eight observed comparison rows and four explicit unassessed service-coverage rows are in the Markdown.
- India, UAE and Saudi Arabia batches were preserved exactly during the final US retry.
- Crawl specialist outputs, 203-page coverage, research, performance, backlink evidence, global comparisons and website type were preserved exactly from the preceding report.
- The browser Markdown download's SHA-256 matches the generated file. See `COMPETITOR_COLLECTOR_E2E_2026-11-04.json` for per-market and preservation assertions.

Earlier failed attempts remain in history. One intermediate retry began from the original audit selected in the dashboard and repeated the backlink request; this was identified during execution. Later retries explicitly selected the latest source report and retained completed evidence.

Artifacts: `guavatrees-competitors-fixed-2026-11-04-17369cc4.md`, corresponding CSV and JSON, and `competitor-collector-fixed-2026-11-04.jpg`.

DataForSEO references: [Live organic endpoint](https://docs.dataforseo.com/v3/serp/google/organic/live/advanced/) and [Google redirect behavior](https://dataforseo.com/help-center/track-rankings-with-serp-api).
