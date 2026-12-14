# Guava Trees provider refresh — 4 November 2026

DataForSEO account verification is complete. The verification probe reached task input validation (HTTP 200, envelope 20000, task 40503), and the subsequent live backlink request returned provider records.

The saved provider refresh is `91ddff1b-d882-407c-82fb-119e09803eba`, based on full website audit `4323d1a4-1f86-45a2-a09e-36224b41f1d9`.

- Competitor discovery was requested in United States (2840), India (2356), UAE (2784), and Saudi Arabia (2682), in English. All four comparisons remain unavailable because no candidate homepage met the collector's success requirements. The collector currently rejects a candidate if its crawl reports any failures, including failures alongside a collected page. This limitation needs further investigation; no successful competitor comparison is claimed.
- Backlinks completed: 100 provider records, 62 accepted observations, 38 destinations outside the currently assigned property excluded. These are provider-reported observations, without independent verification, and a bounded sample rather than a complete backlink index.
- Overall status is partial because competitor comparison is incomplete.
- All six crawl specialist outputs, coverage, cross-page evidence, website profile, 21 keyword research batches, and earlier performance evidence are identical to the source report. Only one first-party homepage was collected anew for comparison. Measurement and crawl dates are retained in the Markdown.

The first refresh (`36ba1154-c3ff-4c5f-b262-018ad09442b2`) stopped at property authorization. The DataForSEO backlink index included 38 records outside the assigned property. The adapter now filters those records before analysis, reports the exclusion count and handles an empty accepted sample as unavailable. Property authorization remains required. A second, explicitly initiated refresh produced the saved result above. No automatic paid retries were added.

A new dashboard button, **Refresh competitors / backlinks**, uses the existing authenticated, CSRF-protected, property-scoped retry endpoint with `providers=true`. It creates a new report and leaves the source audit intact.

## Verification

- Full regression suite: 991 passed, 3 skipped. An earlier sandboxed run's four TLS failures passed with loopback socket access.
- Ruff, Python compilation, JavaScript syntax and diff whitespace checks passed.
- Browser-initiated refresh persisted in local history.
- Browser Markdown download matched the generated report byte-for-byte.
- Retained report sections were compared directly to the source.

Artifacts: `guavatrees-provider-refresh-2026-11-04-91ddff1b.md`, corresponding CSV and verification JSON; `PROVIDER_REFRESH_E2E_2026-11-04.json` records preservation and download checks. The remaining competitor collection limitation is recorded in the report instead of presenting an incomplete audit as complete.
