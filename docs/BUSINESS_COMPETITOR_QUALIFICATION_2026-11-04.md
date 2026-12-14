# Guava Trees: business competitors and service comparisons

The final verified run is `82c662cc-a4a6-4c68-bc1b-f0c6dda40eee`. All four configured markets completed, with no failed execution checks. Use this report rather than intermediate research attempts: stricter offering qualification removed a marketing-agency false positive and replaced a roundup with actual service pages.

| Search market | Evidence-qualified businesses | Selected service pages |
| --- | --- | --- |
| USA | Fingent; MindInventory | 4 |
| India | SpaceToTech | 2 |
| UAE | Mplussoft UAE | 1 |
| Saudi Arabia | Concetto Labs; Nimap Infotech | 3 |

These are six public-website-qualified competitors and ten service pages, sampled from English-language discovery. Qualification is based on published software-delivery statements, a shared observed service and customer segment, and explicit market wording or operating presence. It is not independent company verification, proof of market share, or an exhaustive competitor list. The market is the research/customer market; companies need not be headquartered there.

## Implementation

`business_competitors.py` collects the Guava Trees custom-software development baseline, discovers candidates per configured market through DataForSEO, and collects comparable service and business-context pages. It retains source URLs, observation times, customer/service/market excerpts and a separate software-delivery citation.

Publishers, directories, social platforms, marketing for software companies, and ranked developer roundups are excluded from the business/service comparison. Positive service-delivery evidence is required; keyword overlap alone is insufficient. Named-provider self-descriptions are supported alongside first-person delivery statements. Regional service URLs and sitemap-discovered service pages can be selected under the same host and crawl policies.

The existing specialist qualifies the supplied profiles and compares the selected service pages. All accepted businesses have `direct_competitor` classification with medium confidence from cited website claims. Unavailable evidence remains `not_assessed` or `candidate`; the comparison record count is not the count of fully assessed dimensions. No ranking, demand, conversion, or superiority claim was added.

Service-business full-site automatic audits use this qualification path. Saved audits also have a **Compare business competitors** action. Failed-market discovery can be expanded individually, preserving completed market batches and other audit results.

## Correctness and safety fixes

- Combined first-party evidence records the latest actual crawl completion rather than keeping the older homepage completion time.
- JSON-LD whitespace is preserved so its source-reference hash validates against the same markup that was extracted. Tests confirm that changed markup still fails provenance validation.
- Exact observed regional service URLs can be collected even when a homepage is unavailable; public DNS, robots, TLS, response limits and property authorization remain enforced.
- Paid search evidence is retained and reused. Successful country batches are preserved during failed-country retries. The final recovery expanded only USA discovery, revalidated UAE from saved search evidence, and retained India/Saudi results.
- One intermediate Saudi request returned provider `40101`, an upstream search-engine error. SGA records that separately from account verification and does not automatically repeat paid tasks.

## Verification

- Full regression suite: **1,015 passed, three skipped**.
- All four markets have direct classifications, delivery citations, actual service URLs and service-page comparison records.
- Selected pages pass explicit service-intent filters; the Lengreo marketing match and the SpaceToTech roundup were not retained as comparable service pages. SpaceToTech qualified on its actual service URLs.
- The original six crawl specialists, 203-page coverage, website profile, global comparisons, 21 research batches, performance evidence and backlink evidence are unchanged.
- Retained India and Saudi batches match their preceding saved results exactly.
- Protected browser reports show qualified companies and service links. The downloaded Markdown is verified separately in `BUSINESS_COMPETITOR_E2E_2026-11-04.json`.

Final artifacts: `guavatrees-business-competitors-2026-11-04-82c662cc.md`, its CSV and verification JSON; `BUSINESS_COMPETITOR_E2E_2026-11-04.json` contains qualification facts and preservation checks.

DataForSEO references: [live organic search](https://docs.dataforseo.com/v3/serp/google/organic/live/advanced/) and [upstream error 40101](https://dataforseo.com/help-center/what-does-the-40101-error-mean).
