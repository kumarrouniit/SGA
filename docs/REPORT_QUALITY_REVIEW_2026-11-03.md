# Review verification and report-quality changes

The supplied ChatGPT screenshots and Claude review describe saved run `021daa9d-61c3-47e9-8f22-6f89cb6fa6f8`, started 3 November 2026 at 13:20 and finished at 13:24 IST. Its stored status is **partial**. The original Markdown file in Downloads is **187,124,781 bytes**.

## Verified findings

- The run collected 203 responses and had **22 failed specialist batches**: structured data 20, links 1, keywords 1. Claude's figure of 15 was not supported by the saved report.
- Structured-data analysis completed only its first ten-page batch. No global comparison pass or measured performance report was present in that historical run. These execution failures and batch comparison limitations were fixed in later releases; an old report does not change retroactively.
- The export mixed readable findings with complete serialized evidence, producing an impractical file. The raw run contained 6,117 observations dominated by repeated rule instances.
- Content claims included a general 5x delivery claim and a 10x result on a particular case-study page in the later saved crawl. Different scopes and baselines can explain different numbers; this evidence does not establish a factual contradiction.
- The old crawler did use robots rules and sitemaps for access/discovery. Its report failed to retain sufficient policy/document evidence; this differs from never fetching them.
- No connected ranking, search-to-lead attribution or AI-citation visibility evidence is present. These must remain unassessed, not represented as measured results or inferred revenue losses.

## Implemented changes

- Compact Markdown with explicit per-specialist coverage, failed checks, a prioritized action plan, owners, potential consequences, acceptance checks and examples. Complete source evidence stays in JSON.
- Grouped Actions CSV preserves every action and affected source/destination URL. Repeated navigation/template findings are grouped instead of appearing as thousands of distinct urgent fixes.
- Browser report preview uses a compact authorized endpoint rather than transferring the complete evidence bundle on every open or poll.
- New full-site runs record successful/failed batches and processed page responses per specialist. Historical runs report the counts actually retained by their modules, or mark them unknown.
- Robots response text/status/capture time and parsed sitemap documents/URL declarations are retained in new crawl evidence. Search-engine indexing remains a separate unassessed dependency.
- Extracted keyword filtering rejects standalone years, trailing-stopword fragments, navigation phrases and the generic standalone word “checklist”; meaningful phrases such as “security checklist” remain eligible. Retained phrases are still observed candidates rather than proof of demand.
- Claim checks quote numeric and promotional statements and ask for baselines, time periods, context and supporting sources. Known ARIA/image-labelled links are not treated as empty-anchor problems solely because visible text is absent.
- Unknown terms outside the bundled schema subset are labelled unassessed; repeated passages and character-count thresholds remain contextual advisories.

The historical report was reformatted to **61,716 bytes** and **52 grouped actions**. Its partial status and original failures were retained. The CSV is 637,858 bytes. This is not a fresh website audit; the separate end-to-end verification checks the current implementation.

## Still dependent on other evidence or implementation

Search Console rankings, GA4 enquiries/conversions, live competitor/backlink provider access, full semantic content judgment, dedicated GEO/AEO coverage and AI citation tracking are not created by reformatting a report. Dedicated hreflang/HTTP-header audits and llms.txt review also remain gaps; this release does not claim them as completed. No overall SEO score is invented: such a score would require a declared scoring methodology and coverage treatment, not arbitrary weights.


## Subscription clarification

Report correctness and usable exports are software responsibilities, not subscription-tier benefits. SGA currently uses its own local login and configured Claude API, not a ChatGPT Plus inference connection. Eligible Plus plan usage in participating apps requires a supported Sign in with ChatGPT integration: https://developers.openai.com/siwc/quickstart . Eligible Claude Max plans can claim API credits after linking a Console organization: https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers . Neither supplies external Search Console, GA4 or backlink-index evidence automatically. No billing account was inspected or changed.
