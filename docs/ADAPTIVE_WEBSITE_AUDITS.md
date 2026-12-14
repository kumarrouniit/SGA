# Website-aware audits on the private Mac deployment

Open https://127.0.0.1:8000/, sign in, expand **Add a website**, paste its public HTTPS URL, and add it. Select the website, keep **Full website** and **Automatic audit**, then run the audit. Download Markdown or Actions CSV from the report.

Administrators can enroll public DNS hostnames from the dashboard. Enrollment atomically registers the exact hostname and its www alias and assigns the new property to that administrator. Existing registrations cause a conflict; the operation does not take over another property's hostname or change other accounts' access. This is local workspace enrollment, not Google Search Console ownership verification. Operators still need an administrator's assignment.

SGA infers a website profile from successful collected pages, observed internal URL paths, page language and JSON-LD types. Supported profiles are ecommerce, SaaS, service business, local business, publisher, documentation, portfolio and nonprofit. Two independent signal families are required to select a type. Repetition across many blog pages does not increase a signal's weight. When the homepage has at least two independent signals, its purpose takes precedence over industries discussed in articles or product examples on other pages; competing homepage purposes lower confidence. Offer markup alone is not an ecommerce signal because service businesses can publish offers too. Insufficient evidence produces **unknown**, with general checks rather than a fabricated business strategy. Classification and recommendations are deterministic; they do not call Claude or incur AI charges.

During full-site discovery, SGA prioritizes relevant paths within the same crawl depth: product/catalogue pages for stores, pricing/features for SaaS, service/case-study/contact pages for service businesses, and corresponding sections for the other profiles. Other reachable links remain in the queue. The final profile is derived from all successful collected pages, not from the first batch alone.

The report shows the inferred type, confidence, secondary purposes, source URLs and observed signals, an assumed business goal, and recommended focus areas. Grouped actions explain their review order. Confirmed technical crawl/indexing problems take precedence across website types. Within the same severity, affected pages relevant to the inferred goal receive preference. Classification never converts a hypothesis or advisory into a verified defect, and severity remains tied to the original evidence. Existing reports retain their original coverage and do not acquire a profile without a fresh audit.

The six crawl specialists still run on every collected page; type detection adapts discovery and action order rather than silently skipping checks. Global comparisons span all collected successful pages. Automatic keyword research and local Lighthouse work for newly enrolled domains. Competitor and backlink data still need their connected provider; absent credentials remain unavailable. Search Console, analytics, purchase completion, form submission, indexing confirmation and AI-answer visibility are not inferred from page text. Recommended focus areas do not mean every business-specific workflow has been tested.

## Crawl and access limits

Only public HTTPS sites with valid TLS are supported. Robots rules, DNS/IP pinning, redirect scope and property authorization remain enforced. Private addresses, credentials in URLs, nonstandard ports, unrelated hosts and login-only content are excluded. Public syntax validation in an evidence schema does not grant crawl permission: handlers require a current assignment to one active property before network access or analysis, and bind its exact hosts to that audit's execution context. Independent audits do not share a mutable host allowlist.

Full-site mode currently allows 500 pages, 1,000 attempts, depth 50 and 15 minutes, with existing discovery and sitemap limits. JavaScript-only navigation, robots exclusions, unlinked pages and larger sites can leave incomplete coverage. The report records those limits; “full website” does not guarantee every URL on an arbitrary site was collected.

## Verification on November 3, 2026

A disposable database and authenticated HTTPS service enrolled `https://books.toscrape.com/`, a domain outside the original two-site allowlist. The audit collected 12 pages, identified ecommerce from catalogue links and purchase language, ran two successful batches for each of the six crawl specialists, compared all 12 pages globally, completed two protected keyword-research batches and a real mobile Lighthouse homepage measurement. There were no failed crawl-specialist or research batches. The report remained partial because this intentionally bounded crawl stopped at 12 pages and competitor/backlink connections were absent.

The verification checked duplicate enrollment conflicts, denial before enrollment, administrator-only registration, unassigned-account denial, saved browser report data, priority explanations, Markdown/CSV export, history across restart, revocation and logout. It used no operator password and did not add the test property to the user's real database.

Evidence: [verification JSON](ADAPTIVE_WEBSITE_E2E_2026-11-03.json) and [example Markdown report](ADAPTIVE_WEBSITE_E2E_2026-11-03.md). The private LaunchAgent was restarted after confirming there were no running audits; `/health` and the new dashboard assets were verified over the existing trusted TLS certificate.

Final regression suite: **969 passed, 3 skipped**. Ruff checks, dashboard JavaScript syntax validation and `git diff --check` passed.
