# Guava Trees research and Lighthouse recovery

The audit `4d3a3f56-fdb1-4077-88a0-4778737775cc` had one missing keyword research batch (batch 3) and no valid Lighthouse measurement. Both checks succeeded during isolated reproduction. The original diagnostics discarded the worker error code and Lighthouse runtime details, so the exact original cause cannot be established retrospectively. No permanent website defect is inferred from those failed collection attempts.

Changes deployed to the private Mac service:

- Automatic research retries a transient HTTP 409/500/503/504 worker failure once. Each attempt retains the existing Linux memory, runtime, cancellation and isolation controls. Authentication, authorization, validation and oversized-input failures are not retried. Successful batches carry their source audit ID and batch index; failed batches retain index and safe failure category. Worker error codes are now included in structured logs.
- Lighthouse retries a browser/trace/process failure once with a fresh proxy and disposable Chrome profile, within a shared 150-second collection deadline. Invalid configuration, rejected destinations and invalid evidence are not treated as recoverable browser failures. Runtime codes and process exit status are retained without exposing browser output or credentials. DNS pinning, TLS validation and final-property URL checks remain enforced.
- The dashboard provides **Retry research / performance**. Its authenticated, CSRF-protected, property-scoped endpoint is `POST /api/v1/audit-runs/{run_id}/retry-checks`. It creates a new report, validates the saved child-report lineage, reuses successful research batches, and runs missing batches and unavailable performance measurement. It does not repeat the original crawl or invoke paid competitor/backlink providers. Reports label the retained crawl date and updated checks explicitly.

The updated run is `05b76b95-0364-4a79-9078-2a56b459b71d`. It started November 3, 2026 at 20:41:57 IST and finished at 20:44:01 IST. The original audit and all six original specialist outputs, crawl coverage, website profile and site-wide comparisons were verified unchanged. Twenty research batches were reused and batch 3 was rerun successfully: **21/21 batches, 203 page responses covered, zero failed research batches**.

A new real mobile homepage Lighthouse measurement completed. This run measured performance **43/100**, LCP **4.64 seconds**, TBT **4.11 seconds** and CLS **0**. These are lab results for one page, not site-wide measurements or real-user Core Web Vitals. INP is explicitly unsupported by this lab report. A successful measurement does not mean good website performance; lab scores can vary with conditions.

The updated overall status remains **partial** solely because competitor and backlink data sources are unconnected. No research or performance failure remains. The report retains the confirmed 404 at `/services/mobile-app-development/` as the first action from the original crawl; this retry did not revisit or alter that URL.

Validation: **981 passed, 3 skipped** in the full regression suite; Ruff and JavaScript syntax checks passed. The deployed retry endpoint rejected an unauthenticated request with HTTP 401. Fourteen saved-run/export checks passed, including source preservation, batch identifiers, coverage and an exact SHA-256 match between the browser-downloaded Markdown and the verified export.

Artifacts:

- [Updated Markdown report](guavatrees-recovered-2026-11-03-05b76b95.md)
- [All grouped actions and affected URLs](guavatrees-recovered-2026-11-03-05b76b95.csv)
- [Verification JSON](guavatrees-recovered-2026-11-03-05b76b95.json)
- [Browser screenshot](guavatrees-recovered-2026-11-03-05b76b95.png)
