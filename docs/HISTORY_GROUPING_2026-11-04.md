# Grouped audit history

Full website audits now appear first, newest first within that group. Other standalone audits follow. Automatic keyword-research batches are excluded from the main list before pagination and appear in an expandable section beneath their original source audit. Each batch is labelled with its number, execution status and first-page URL. Opening a batch retains its existing link back to the source audit.

Migration 0005 adds indexed audit kind and parent metadata. Existing reports, including compressed reports, were classified without changing their stored report JSON. The private database had 73 reports: five full website audits, 20 other standalone audits and 48 supporting research reports. All 73 report hashes were unchanged after migration. The fresh Guava Trees audit has 21 attached batches. Full report updates remain standalone entries; previously successful research reused by an update remains linked from that report's existing research section and owned by its original audit.

History and child-list endpoints return summary fields only. They require active property assignments. Child listings and counts additionally require the child's property to match the parent. Individual report access and export authorization remain unchanged. No reports were deleted and no website crawl or provider request was started during verification.

Verification: 987 regression tests passed (three skipped), the focused legacy backfill test passed, and a disposable PostgreSQL/HTTPS end-to-end test passed. It covered website-first pagination, exclusion of child rows, nested child pagination, cross-property child isolation, nonexistent parents and access revocation. Browser verification confirmed Guava Trees first, all 21 expanded batch buttons, opening batch 1, and returning to its source audit.

Artifacts: [isolated end-to-end checks](HISTORY_GROUPING_E2E_2026-11-04.json), [deployment preservation checks](HISTORY_GROUPING_DEPLOYMENT_2026-11-04.json), [browser screenshot](history-grouping-2026-11-04.jpg).
