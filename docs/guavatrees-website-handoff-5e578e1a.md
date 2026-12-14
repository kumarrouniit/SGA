# Website change request

Website · https://guavatrees\.com/
Audit · 5e578e1a\-071d\-48b1\-badd\-809a2ac88a0e · completed
Collected responses · 203

Use the saved observations below to implement and verify changes on the website.

## Broken internal links


### HTTP 404 · https://guavatrees\.com/services/mobile\-app\-development/

Candidate replacement · https://guavatrees\.com/services/mobile\-application\-development/
SGA observed a closely matching URL with HTTP 200 and a self-referencing canonical. Confirm the page serves the same intent. If it does, update the links below directly and add an exact-path server-side 301 from the broken URL.
Acceptance check · The links point directly to the replacement. The old URL returns 301 and reaches the replacement in one hop with final HTTP 200.

| Source page | Link text | Current href |
| --- | --- | --- |
| https://guavatrees\.com/blogs/healthcare\-patient\-tracking\-app\-real\-time\-alerts\-hipaa\-compliance/ | mobile app development | /services/mobile\-app\-development/ |
| https://guavatrees\.com/blogs/innovative\-mobile\-apps\-elevate\-brand\-experience/ | innovative mobile applications | /services/mobile\-app\-development/ |
| https://guavatrees\.com/blogs/innovative\-mobile\-apps\-elevate\-brand\-experience/ | mobile app development services | /services/mobile\-app\-development/ |

## Next priorities after broken links

### Performance · Reduce mobile main-thread blocking
- Page · https://guavatrees\.com/
- Baseline · Lighthouse mobile Total Blocking Time 993 ms.
- Change · Profile the longest main-thread tasks. Defer nonessential scripts and split expensive work where the trace shows an opportunity.
- Acceptance check · Repeat the same Lighthouse mobile test and confirm median blocking time improves while navigation and enquiry forms still work.

### Performance · Improve mobile Largest Contentful Paint
- Page · https://guavatrees\.com/
- Baseline · Lighthouse mobile LCP 3.69 s.
- Change · Identify the LCP element in the trace. If it is an image, check its size and request priority. If rendering is delayed, address the blocking work shown in the trace.
- Acceptance check · Repeat the same mobile lab test and confirm median LCP improves.

### Keyword research · Differentiate general and regional service pages
- Evidence · The saved research found shared keyword topics for these page pairs. Search demand and ranking impact require separate validation.
- https://guavatrees\.com/services/ai\-ml\-services/ and https://guavatrees\.com/services/ai\-ml\-services\-in\-dubai/
- https://guavatrees\.com/services/ai\-ml\-services/ and https://guavatrees\.com/services/ai\-ml\-services\-in\-saudi\-arabia/
- https://guavatrees\.com/services/api\-development/ and https://guavatrees\.com/services/api\-development\-in\-dubai/
- https://guavatrees\.com/services/api\-development/ and https://guavatrees\.com/services/api\-development\-in\-saudi\-arabia/
- https://guavatrees\.com/services/cloud\-native\-application\-development/ and https://guavatrees\.com/services/cloud\-native\-application\-development\-in\-dubai/
- Change · Keep the general page focused on the core service. Give each regional page a distinct market-specific title, heading, copy, and relevant proof where supported. Link each page with anchor text that reflects its purpose.
- Acceptance check · Verify that each page has distinct metadata and clear intent. Use Search Console query-to-page data before making consolidation decisions.


## Other prioritized audit actions

### 1. Observed HTTP 404

medium · confirmed\_issue · 1 affected URLs

- https://guavatrees\.com/services/mobile\-app\-development/
- **Change or review** · Verify the intended URL and content owner before deciding whether to restore, redirect, or retain this response\.
- **Acceptance check** · Confirm the intended URL behavior and test the final HTTP response\.

### 2. Internal link destination returned a 4xx

medium · confirmed\_issue · 1 affected URLs

- https://guavatrees\.com/services/mobile\-app\-development/
- **Change or review** · Confirm the destination&\#x27;s intended behavior and update the link only if a correct replacement is verified\.
- **Acceptance check** · Fetch the destination and verify its intended response; if changed, assert the link targets the approved URL \(observed HTTP 404\)\.

### 3. Property domain is unusual for the declared type

warning · advisory · 37 affected URLs

- https://guavatrees\.com/
- https://guavatrees\.com/about\-us/
- https://guavatrees\.com/contact/
- https://guavatrees\.com/products/playtambola\-live/
- https://guavatrees\.com/services/ai\-ml\-services\-in\-dubai/
- **Change or review** · Review the property&\#x27;s Schema\.org domain guidance; domain expectations are advisory, not a rejection of valid markup\.
- **Acceptance check** · Confirm the property&\#x27;s stated domain and verify the term&\#x27;s use against the source context\.

### 4. Verify promotional and factual claims

medium · hypothesis · 29 affected URLs

- https://guavatrees\.com/
- https://guavatrees\.com/about\-us/
- https://guavatrees\.com/blogs/ai\-mistakes\-that\-hurt\-your\-brand\-review\-guide/
- https://guavatrees\.com/blogs/essential\-features\-construction\-management\-software\-2026/
- https://guavatrees\.com/blogs/how\-custom\-healthcare\-software\-is\-transforming\-medical\-practices/
- **Change or review** · Have the owner verify each claim by documenting its metric, baseline, period, scope and supporting source\. Distinguish general claims from project\-specific results; different figures under different conditions are not automatically contradictory\.
- **Acceptance check** · Recheck the affected URLs after an approved change; confirm the intended behaviour and rerun the relevant audit\.

### 5. Property value does not match a known range

warning · advisory · 24 affected URLs

- https://guavatrees\.com/services/ai\-ml\-services\-in\-dubai/
- https://guavatrees\.com/services/ai\-ml\-services\-in\-saudi\-arabia/
- https://guavatrees\.com/services/ai\-ml\-services/
- https://guavatrees\.com/services/api\-development\-in\-dubai/
- https://guavatrees\.com/services/api\-development\-in\-saudi\-arabia/
- **Change or review** · Review the observed value against the cited Schema\.org range before changing the markup\.
- **Acceptance check** · Validate each value against a current Schema\.org range and preserve unsupported extensions for human review\.

### 6. Structured\-data claim has conflicting observations

warning · advisory · 4 affected URLs

- https://guavatrees\.com/authors/
- https://guavatrees\.com/authors/basit\-azeem\-sheikh/
- https://guavatrees\.com/authors/gopika\-sodani/
- https://guavatrees\.com/authors/saurabh\-namdev/
- **Change or review** · Have a human compare this claim with visible content and suitable authoritative evidence; do not remove it solely because evidence is missing\.
- **Acceptance check** · Confirm the cited source and timestamp, resolve any explicit conflict, and record human approval or leave the claim unverified\.

### 7. Anchor label points to multiple destinations across the website

low · advisory · 197 affected URLs

- https://guavatrees\.com/
- https://guavatrees\.com/about\-us/
- https://guavatrees\.com/authors/
- https://guavatrees\.com/authors/basit\-azeem\-sheikh/
- https://guavatrees\.com/authors/gopika\-sodani/
- **Change or review** · Review whether anchor labels distinguish the destination topics clearly\.
- **Acceptance check** · Recheck the affected URLs after an approved change; confirm the intended behaviour and rerun the relevant audit\.

### 8. Keyword appears on multiple pages across the website

low · hypothesis · 196 affected URLs

- https://guavatrees\.com/
- https://guavatrees\.com/about\-us/
- https://guavatrees\.com/authors/
- https://guavatrees\.com/authors/basit\-azeem\-sheikh/
- https://guavatrees\.com/authors/gopika\-sodani/
- **Change or review** · Compare page purpose and obtain query\-to\-page performance data before treating overlap as ranking cannibalization\.
- **Acceptance check** · Recheck the affected URLs after an approved change; confirm the intended behaviour and rerun the relevant audit\.

### 9. Review long sentences for clarity

low · advisory · 191 affected URLs

- https://guavatrees\.com/
- https://guavatrees\.com/about\-us/
- https://guavatrees\.com/authors/basit\-azeem\-sheikh/
- https://guavatrees\.com/authors/gopika\-sodani/
- https://guavatrees\.com/authors/saurabh\-namdev/
- **Change or review** · Read the flagged sentences in context and split or clarify only where meaning improves\.
- **Acceptance check** · Recheck the affected URLs after an approved change; confirm the intended behaviour and rerun the relevant audit\.

### 10. Repeated passage across the website

low · advisory · 151 affected URLs

- https://guavatrees\.com/about\-us/
- https://guavatrees\.com/authors/
- https://guavatrees\.com/authors/basit\-azeem\-sheikh/
- https://guavatrees\.com/authors/gopika\-sodani/
- https://guavatrees\.com/authors/saurabh\-namdev/
- **Change or review** · Inspect shared author biographies, navigation and reusable components before changing text\. Keep intentional repetition; differentiate only where pages need distinct, useful main content\.
- **Acceptance check** · Recheck the affected URLs after an approved change; confirm the intended behaviour and rerun the relevant audit\.

### 11. Duplicated paragraph block candidate

low · advisory · 119 affected URLs

- https://guavatrees\.com/authors/
- https://guavatrees\.com/authors/basit\-azeem\-sheikh/
- https://guavatrees\.com/authors/gopika\-sodani/
- https://guavatrees\.com/authors/saurabh\-namdev/
- https://guavatrees\.com/blogs/
- **Change or review** · Inspect shared author biographies, navigation and reusable components before changing text\. Keep intentional repetition; differentiate only where pages need distinct, useful main content\.
- **Acceptance check** · A reviewer confirms each repeated block is intentional or removes/revises only genuinely redundant copy\.

### 12. Review generic or jargon\-heavy wording

low · hypothesis · 71 affected URLs

- https://guavatrees\.com/
- https://guavatrees\.com/about\-us/
- https://guavatrees\.com/authors/basit\-azeem\-sheikh/
- https://guavatrees\.com/blogs/
- https://guavatrees\.com/blogs/agile\-vs\-waterfall\-vs\-devops\-sdlc\-methodology/
- **Change or review** · Replace only wording that lacks concrete, page\-specific information with substantiated examples or precise language\.
- **Acceptance check** · Recheck the affected URLs after an approved change; confirm the intended behaviour and rerun the relevant audit\.

### 13. Near\-duplicate paragraph candidate

low · advisory · 17 affected URLs

- https://guavatrees\.com/
- https://guavatrees\.com/case\-studies/
- https://guavatrees\.com/case\-studies/app\-marketplace\-openchannel\-io/
- https://guavatrees\.com/industries/industrial\-automation/
- https://guavatrees\.com/services/
- **Change or review** · Inspect shared author biographies, navigation and reusable components before changing text\. Keep intentional repetition; differentiate only where pages need distinct, useful main content\.
- **Acceptance check** · A reviewer compares the full source paragraphs and confirms whether they provide distinct value\.

### 14. Repeated main\-content passage

low · advisory · 10 affected URLs

- https://guavatrees\.com/about\-us/
- https://guavatrees\.com/blogs/
- https://guavatrees\.com/blogs/page/2/
- https://guavatrees\.com/blogs/page/3/
- https://guavatrees\.com/blogs/saas\-application\-security\-common\-risks\-prevention/
- **Change or review** · Inspect shared author biographies, navigation and reusable components before changing text\. Keep intentional repetition; differentiate only where pages need distinct, useful main content\.
- **Acceptance check** · Recheck the affected URLs after an approved change; confirm the intended behaviour and rerun the relevant audit\.

### 15. Empty heading element observed

low · confirmed\_issue · 2 affected URLs

- https://guavatrees\.com/
- https://guavatrees\.com/about\-us/
- **Change or review** · Review the empty heading elements and remove them or provide meaningful accessible text\.
- **Acceptance check** · Assert that each heading in the rendered page has meaningful text for its purpose\.

### 16. Internal link points to an observed redirect

low · confirmed\_issue · 2 affected URLs

- https://guavatrees\.com/how\-custom\-healthcare\-software\-is\-transforming\-medical\-practices/
- https://guavatrees\.com/how\-to\-choose\-the\-right\-platform\-for\-your\-app/
- **Change or review** · Review whether the internal link can point directly to the approved final destination\.
- **Acceptance check** · Verify the link target and redirect behavior against the approved URL map\.

### 17. Heading hierarchy gap for review

low · advisory · 72 affected URLs

- https://guavatrees\.com/blogs/agile\-vs\-waterfall\-vs\-devops\-sdlc\-methodology/
- https://guavatrees\.com/blogs/ai\-mistakes\-that\-hurt\-your\-brand\-review\-guide/
- https://guavatrees\.com/blogs/ai\-ml\-transforming\-enterprise\-software\-2026/
- https://guavatrees\.com/blogs/ai\-powered\-mobile\-app\-trends\-driving\-business\-growth\-in\-2025/
- https://guavatrees\.com/blogs/ai\-powered\-software\-development\-building\-smarter\-custom\-solutions/
- **Change or review** · Review heading levels for a logical document outline; do not change levels solely for visual styling\.
- **Acceptance check** · Inspect the rendered document outline and verify a logical heading sequence\.

### 18. Review heading level order

low · advisory · 66 affected URLs

- https://guavatrees\.com/blogs/agile\-vs\-waterfall\-vs\-devops\-sdlc\-methodology/
- https://guavatrees\.com/blogs/ai\-mistakes\-that\-hurt\-your\-brand\-review\-guide/
- https://guavatrees\.com/blogs/ai\-ml\-transforming\-enterprise\-software\-2026/
- https://guavatrees\.com/blogs/ai\-powered\-mobile\-app\-trends\-driving\-business\-growth\-in\-2025/
- https://guavatrees\.com/blogs/ai\-powered\-software\-development\-building\-smarter\-custom\-solutions/
- **Change or review** · Review the outline and use nested heading levels to express section relationships\.
- **Acceptance check** · Recheck the affected URLs after an approved change; confirm the intended behaviour and rerun the relevant audit\.

### 19. Verify time\-sensitive statements

low · hypothesis · 39 affected URLs

- https://guavatrees\.com/authors/basit\-azeem\-sheikh/
- https://guavatrees\.com/authors/gopika\-sodani/
- https://guavatrees\.com/authors/saurabh\-namdev/
- https://guavatrees\.com/blogs/
- https://guavatrees\.com/blogs/agile\-vs\-waterfall\-vs\-devops\-sdlc\-methodology/
- **Change or review** · Ask the statement owner to verify dated information against an approved source before describing it as current\.
- **Acceptance check** · Recheck the affected URLs after an approved change; confirm the intended behaviour and rerun the relevant audit\.

### 20. Duplicate meta descriptions across the website

low · advisory · 8 affected URLs

- https://guavatrees\.com/blogs/
- https://guavatrees\.com/blogs/page/2/
- https://guavatrees\.com/blogs/page/3/
- https://guavatrees\.com/blogs/page/4/
- https://guavatrees\.com/blogs/page/5/
- **Change or review** · Review the pages together and preserve distinct page purposes before proposing changes\.
- **Acceptance check** · Recheck the affected URLs after an approved change; confirm the intended behaviour and rerun the relevant audit\.

### 21. Redirect destination observed

low · advisory · 6 affected URLs

- https://guavatrees\.com/custom\-software\-development\-in\-usa\-concept\-to\-code/
- https://guavatrees\.com/how\-custom\-healthcare\-software\-is\-transforming\-medical\-practices/
- https://guavatrees\.com/how\-to\-choose\-the\-right\-platform\-for\-your\-app/
- https://guavatrees\.com/importance\-of\-agile\-methodology\-in\-modern\-software\-development/
- https://guavatrees\.com/the\-role\-of\-ux\-ui\-design\-in\-modern\-app\-development/
- **Change or review** · Review whether each destination is intentional and preserves the requested resource\.
- **Acceptance check** · Test each redirect response, destination, and final response against the approved URL map\.

### 22. Review heading hierarchy

low · advisory · 1 affected URLs

- https://guavatrees\.com/
- **Change or review** · Review the heading outline for a clear page\-level heading and logically nested sections\.
- **Acceptance check** · Recheck the affected URLs after an approved change; confirm the intended behaviour and rerun the relevant audit\.

### 23. Page label and visible content mismatch candidate

low · advisory · 1 affected URLs

- https://guavatrees\.com/technologies/ai\-ml/
- **Change or review** · Manually verify that the page title, description, heading, and visible content accurately represent the same page purpose\.
- **Acceptance check** · A reviewer confirms the page label and visible content accurately describe the same intended topic\.

### 24. Title and H1 topic mismatch candidate

low · advisory · 1 affected URLs

- https://guavatrees\.com/
- **Change or review** · Manually verify that the title and primary heading describe the same page topic\.
- **Acceptance check** · A reviewer confirms the title and H1 accurately describe the same intended page\.

### 25. Link Anchor Relevance Review

info · advisory · 198 affected URLs

- https://guavatrees\.com/
- https://guavatrees\.com/about\-us/
- https://guavatrees\.com/authors/
- https://guavatrees\.com/authors/basit\-azeem\-sheikh/
- https://guavatrees\.com/authors/gopika\-sodani/
- **Change or review** · Review the link in context and use a clear, accurate label if the current text does not explain its destination\.
- **Acceptance check** · A reviewer confirms the link label is accurate, understandable, and relevant to the destination\.

This section lists up to 25 actions and five example URLs per action. Use the audit report for the remaining findings.

## Coverage limits

Identical source, anchor and href combinations are listed once. Update every matching occurrence. Link instructions reflect collected HTML and observed destination responses. Crawl limits and unavailable checks can leave gaps.
- Website discovery stopped: discovery\_exhausted\. Audited 203 pages from 203 discovered URLs\.
- Full website mode follows public internal links and sitemaps; unlinked URLs, login\-only pages and JavaScript\-only links may be undiscoverable\.
- Local crawl limits: 500 pages, 1,000 attempted URLs, depth 50 and 15 minutes\. Robots exclusions and request failures are reported as incomplete coverage\.
- Discovery is bounded to 200 internal links per page, five sitemap files and 2,000 discovered URLs\.
- Page checks run in batches of 10\. A separate global pass compares metadata, identical content, paragraph fingerprints, link relationships and observed keywords across all collected pages\.
- Competitor, backlink, measured performance and advanced keyword research require separate evidence\. No paid AI calls are made\.
