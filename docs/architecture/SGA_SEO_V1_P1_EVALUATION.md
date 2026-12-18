# Phase 1 · Evidence and analytical evaluation

**Independent professional accuracy and usefulness — NOT VERIFIED.** No independent SEO reviewer, production site, search-engine-selected canonical, search performance data or intervention outcomes were available. These are synthetic engineering checks. Counts overlap across dimensions and must not be added together.

## Expected versus observed

The test names below refer to `tests/test_investigation.py`. Each actual result was asserted against supplied evidence. One test can contain multiple checks.

| Scenario | Expected | Actual |
|---|---|---|
| test_access, four policies | Googlebot override allows the private path, path-specific disallow restricts access, absent and malformed rules are unknown or invalid | Four matched. The disallowed page had no noindex directive. One sitemap reference in the allowed case |
| test_directives, three headers | Googlebot exclusion, other-agent ignored, contradictory directives conflict | Explicitly non-indexable, technically indexable, conflicting |
| test_chain | HTTP to HTTPS across 301, 302, 307 and 308 ends at a verified 200. Alias needs review. A truncated path or loop cannot prove health | Four hops retained, alias unresolved, destination missing and loop flagged |
| test_error, three targets | Relative declaration resolves to the observed 404, 410 or 503. Only the first two support high exclusion priority | Each status and target reference matched. Two high priorities |
| test_transport, four attempts | Connection error, connect timeout, header wait and body wait retain exception and stage. Stray 404 on a transport failure cannot prove absence | Four insufficient results without a target 404 diagnosis |
| test_canonicals | Divergent HTML, duplicate HTML, cross-page noindex and HTML versus HTTP disagreement | Conflict, duplicate, excluded target and conflict |
| test_incomplete | Missing extraction, stale page, stale policy and repeated 200/410 | Unresolved, stale, stale and conflicting |
| test_scope, five inputs | Reject scheme-relative, foreign host, embedded username, file scheme and whitespace | All rejected |
| test_claim_guard | Reject false eligibility, altered status, substituted declaration and schema with unsupported selection and revenue | Four rejected. The schema mutation combines two fields |
| test_scoped_sources | Reject foreign policy, qualify 503 policy, handle whitespace noindex and time-dependent headers | Rejected, unavailable, excluded and unresolved |
| test_priorities | Exclusion before insufficient target, healthy row receives no review | Two linked approval-required reviews in that order |
| test_workflow, two private runs | Wrong property, other workflow key and extra control fail. Duplicate provisioning is idempotent. Only the reviewer can grant. Stable result read after completion | Both passed. The observed 410 supported assessment of the target. The unseen target remained partial. Neither action was dispatchable |
| test_holdout, six cases | See below | Six matching diagnosis and target-category pairs |

### Frozen population

`tests/investigation_holdout.json` SHA-256 `6d2e4325b84b51ba8291329c19bd7f3cb80d930bf0319429d0562fb19d48043a`. Frozen before running this population. No expectations changed or production logic tuned after its run. The developer wrote the cases, so this is a regression holdout with limited independence.

| Policy, response, directive | Expected and observed eligibility | Expected and observed target prefix |
|---|---|---|
| Allow, 200, index | Technically indexable | self |
| Disallow, 200, none supplied | Potentially restricted | self |
| Allow, 200, none directive | Explicitly non-indexable | unobserved |
| Allow, 410, none supplied | Explicitly non-indexable | self |
| Allow, 503, none supplied | Insufficient | self |
| Allow, 200, index and noindex | Conflicting | unobserved |

## Quality gates

| Dimension | Denominator | Errors or gaps |
|---|---:|---|
| Factual correctness | 3 target status cases and 4 transport cases | 0/7 failed their status or non-conflation assertions |
| Evidence sufficiency | 2 end-to-end decisions | 0/2 mismatches against supplied coverage |
| Technical diagnostic accuracy | 6 frozen classifications | 0/6 synthetic mismatches |
| Canonical interpretation | 6 frozen target prefixes | 0/6 mismatches. Limited to self and unseen targets here. Redirects, errors and conflicting declarations tested separately |
| Recommendation validity | 2 reviews in test_priorities | 0/2 missing reference equality, reason, verification or manual approval |
| Prioritization | 1 mixed three-row comparison | 0/1 order or suppression errors. No economic calibration |
| Uncertainty | 4 transport attempts and 1 missing-target workflow | 0/5 unjustified decisive results |
| Unsupported claims | 4 deliberate mutations | 0/4 accepted. Real unsupported claim frequency remains unknown |
| Report usefulness | 2 reports checked for 15 headings, source references and replay equality | 0/2 structural failures. Zero expert reviews, so usefulness is unverified |

The evaluation checks specified properties. It does not exhaustively validate all words in the report. No claim of traffic, ranking or revenue change is warranted. The recommendation policy can prioritize intentional removals and duplicate reviews for a source and its target. It does not infer preferred destinations, value pages or deduplicate fixes across a whole property.

## Redacted sample from the completed investigation

Only the fixture domain is replaced with example.invalid. Digests refer to the original synthetic data.

# Technical SEO investigation

## Executive summary

- Objective satisfied across 2 observations. 2 manual reviews. No change authorized.
- pages[0] • canonical points to an excluded destination. Target assessment cross / explicitly non-indexable / 410.
- pages[1] • exclusion observed. Target assessment self / explicitly non-indexable / 410.

## Objective and scope

- technical seo indexability and canonical investigation
- example.invalid, www.example.invalid • market in

## Evidence inventory and coverage

- pages[0] `https://example.invalid/` at 2026-12-14 23:00:00+00:00 • pages[0], robots_evidence[0], pages[1]
- pages[1] `https://example.invalid/old` at 2026-12-14 23:00:00+00:00 • pages[1], robots_evidence[0]

## Technical health

- pages[0] • canonical points to an excluded destination (observed, high). Discovery or consolidation may be impaired.
- pages[1] • exclusion observed (observed, high). Discovery or consolidation may be impaired.

## Robots and crawl access

- pages[0] Googlebot policy allow, 1 sitemap references. Captured 2026-12-15T00:00:00+00:00. Actual crawling unknown.
- pages[1] Googlebot policy allow, 1 sitemap references. Captured 2026-12-15T00:00:00+00:00. Actual crawling unknown.

## HTTP and redirects

- pages[0] 200 
- pages[1] 410 

## Indexability

- pages[0] technically indexable • recognized directives none shown
- pages[1] explicitly non-indexable • recognized directives none shown

## Canonicalization

- pages[0] declared https://example.invalid/old • target cross / explicitly non-indexable / 410 • selected unknown
- pages[1] declared https://example.invalid/old • target self / explicitly non-indexable / 410 • selected unknown

## Confirmed defects

- pages[0] • canonical points to an excluded destination in this capture

## Conflicts and evidence gaps

- None established.

## Prioritized recommendations

- P1 pages[0] • Confirm which URL should consolidate signals, then inspect the target status and directives before changing the declaration before proposing changes. Exclusion may be intentional. Confirm page purpose first. Avoid pointing consolidation signals at an excluded target.
- P1 pages[1] • Recheck each hop and final HTTP status and verify each declared target with authorized evidence before proposing changes. Exclusion may be intentional. Confirm page purpose first. Distinguish intentional removal from a broken route.

## Risks and dependencies

- pages[0] • Changing intentional exclusions or redirects can expose private paths or break navigation. Review pages[0], robots_evidence[0], pages[1]. Human approval required.
- pages[1] • Changing intentional exclusions or redirects can expose private paths or break navigation. Review pages[1], robots_evidence[0]. Human approval required.

## Verification procedures

- pages[0] Confirm which URL should consolidate signals, then inspect the target status and directives before changing the declaration.
- pages[1] Recheck each hop and final HTTP status and verify each declared target with authorized evidence.
- Compare fresh captures after any approved change against owner intent.

## Unresolved questions

- Which pages should be discoverable and which destinations are preferred?

## Provenance and limitations

- Synthetic fixture 334dd175ddd8898a5962188bab2a04f39e17a584172bee42de14c5ac0bed707f registered 2026-12-15 00:00:00+00:00. Technical artifact 047627b53bf07040f3eef5b476389dd3af8a1e597bbd74b03c1a9f1d862e55b1.
- Seven-day window. No proof of search engine selection, indexing, implementation or business outcomes.
