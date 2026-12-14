# Specialist dashboard integration — 2 November 2026

**Later update:** the protected local Lima worker is now installed and advanced
keyword research is enabled. See `KEYWORD_RESEARCH_MAC_DEPLOYMENT.md`. The
platform-unavailable statements below describe the earlier integration stage.

This completes the first dashboard-integration stage, not the entire product roadmap.
The private HTTPS Mac service has been updated. No migration was required; existing
saved four-module reports remain readable alongside the new reports.

## Count and execution paths

The source has **10 specialist analysis modules**. The crawler and generic SEO
analyzer are two additional supporting capabilities, giving **12 broader
capabilities**. MainAgent and SEOAgent coordinate work; they are not extra SEO
specialists. The product outline groups keyword analysis and advanced keyword
research under a single discipline, which can also explain differing counts.

| Dashboard specialist | Python package | Current input and availability |
| --- | --- | --- |
| Technical SEO | technical_audit | Shared crawl; Mac supported |
| On-page | onpage_audit | Shared crawl; Mac supported |
| Internal links | link_audit | Shared crawl; Mac supported |
| Keywords | keyword_audit | Shared crawl; Mac supported |
| Advanced content | advanced_content | Shared crawl; deterministic Mac mode |
| Structured data | structured_data | Shared crawl; deterministic Mac mode |
| Competitor intelligence | competitor_intelligence | Supplied request JSON; Mac supported |
| Backlink intelligence | backlink_audit | Supplied request JSON; Mac supported |
| Performance | performance | Supplied request JSON; Mac supported |
| Advanced keyword research | keyword_research_v2 | Supplied request JSON; protected Linux/systemd worker required |

The dashboard offers all six shared-crawl specialists together or individually.
The four evidence-based modules have input schemas available from the selector.
The research action is disabled on macOS; its backend continues to fail closed
without a supported worker. Nine specialist engines are locally executable with
suitable evidence; this does not mean every check has the evidence it needs.

Evidence-based submissions use `SpecialistRunRequest`:

```json
{
  "module": "performance",
  "requested_url": "https://guavatrees.com/",
  "evidence": {
    "requested_url": "https://guavatrees.com/",
    "evidence_sources": []
  }
}
```

This minimal example intentionally has no performance measurements. It reports
missing evidence; it does not fetch Lighthouse or invent scores. Competitor and
backlink requests require their corresponding structured evidence. A schema file
is a description of the required input, not evidence to upload unchanged.

All runs use the same PostgreSQL-backed history, property authorization, CSRF
protection and bounded admission. Before saving an evidence submission, its
requested URL and all first-party evidence scope must belong to one assigned
property. Paid semantic inference and server-file report writes are rejected in
dashboard submissions. Reports render as text and remain downloadable as JSON.

## Verification

- Full regression run: 900 passed, 3 skipped; four TLS socket tests were blocked
  by sandbox permissions. Rerunning the TLS file with loopback permission passed
  all 7 tests. No application failure remained from that run.
- Expanded workflow regression file: all 15 tests passed, covering six-module
  execution, selection, partial failures, authorization, supplied performance,
  real competitor/backlink engines, paid-inference rejection and Mac worker limits.
- Isolated PostgreSQL/HTTPS end-to-end verification passed login/CSRF, ten-module
  catalog, shared audit, specialist persistence, cross-property denial, restart
  recovery, revocation and logout checks. A live one-page crawl also passed.
  Evidence: `SPECIALIST_DASHBOARD_E2E_2026-11-02.json`.
- Actual signed-in Chrome session: old four-module report remained readable;
  research run button disabled; performance upload visible; five-page Guava Trees
  shared audit completed with six results, 308 findings and zero crawl failures.
- Actual saved run: `08028550-be56-4dd9-95bf-fe4eee3eb09c`. Refresh reopened the
  same report. Advanced-content and structured-data filters showed their findings.
- Screenshot: `specialist-dashboard-report.jpg`.

Findings include advisory, inferred and unavailable-evidence entries. The total
is not a count of independently verified SEO defects or guaranteed ranking gains.

## Remaining priorities toward the full product

1. Provide a protected runtime for advanced keyword research while retaining
   worker isolation and resource limits. A Linux VM/worker is the current supported
   design; a Mac-specific safe supervisor would require separate implementation.
2. Replace manual evidence preparation with guided input/import workflows and
   authorized provider integrations for performance, competitors, backlinks and
   search analytics. Provider accounts/data are not configured by this change.
3. Broaden the crawler's exact-host authorization beyond Guava Trees, including
   an explicit same-property alias enrollment workflow, while preserving SSRF controls.
4. Build unified prioritization and comparison across saved runs, then scheduled
   jobs, cancellation/retry and operational retention/backup controls.
5. Add optional semantic AI orchestration with explicit budget controls, then
   release verification across all supported runtimes and populated evidence sources.

The platform remains a private beta until these product and operational gaps are
closed. This stage adds working specialist access and saved reporting, not live
provider discovery or a complete autonomous SEO service.
