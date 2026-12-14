# Full website audits

In the private dashboard, choose **Full website · discover all reachable pages**, enter the site's homepage, and run the shared six-specialist audit. The report remains in history and supports Markdown and JSON downloads.

Discovery follows authorized internal links and robots-declared sitemaps across multiple levels. It deduplicates the crawl queue and preserves the existing robots, public DNS, TLS and property boundaries. Current local resource limits are 500 collected pages, 1,000 attempted URLs, depth 50 and 15 minutes. Each page contributes up to 200 internal links; sitemap discovery is limited to five files and 2,000 URLs. Unlinked, authenticated and JavaScript-only URLs may not be discovered.

The report records discovered/attempted counts, audited URLs, crawl failures and why discovery stopped. A limit or crawl failure produces a partial report. Completion means discovery exhausted the visible queue and the requested specialists ran; it does not prove every URL that exists was discovered.

Specialists analyze page-level evidence in batches of up to ten pages. Each batch uses an actual page in its requested scope, preserving structured-data identity validation. Internal-link findings can refer to up to 2,010 affected source/destination URLs, rather than incorrectly assuming a ten-page batch has at most ten destinations.

A separate indexed pass compares every successfully collected page across batch boundaries. It groups duplicate titles/descriptions, identical extracted content and repeated paragraph fingerprints; builds the global inbound/outbound link graph with redirect aliases; reviews repeated anchor destinations; and checks every retained observed keyword against every collected page. Global findings replace the corresponding batch findings, so a page linked from another batch does not retain a misleading batch orphan warning. Reports expose the global graph, affected URLs and `all_collected_pages` scope in `site_comparisons`.

Keyword overlap is lexical evidence, not proof of ranking cannibalization. Exact text/fingerprint comparisons do not establish semantic equivalence. Unavailable extraction remains a coverage limitation rather than proof that a link or passage is absent. Competitor, backlink, measured performance and advanced keyword research remain separate evidence workflows.

Large site reports are compressed losslessly in the database and expanded for browser and Markdown downloads. Limits are 24 MB of stored compressed data and 250 MB of expanded report data. Interrupted runs are retained as interrupted; start another audit to retry.

API: submit `POST /api/v1/audit-runs` with:

```json
{"crawl_request":{"url":"https://playtambola.live/","full_site":true,"max_pages":500,"max_depth":50}}
```

The sample crawl modes retain their ten-page and depth-two bounds. Full website audits use durable history rather than the synchronous workflow endpoint.
