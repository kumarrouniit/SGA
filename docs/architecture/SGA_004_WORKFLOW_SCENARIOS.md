# SGA-004 • Architecture walkthroughs

Design-time traces only. No production workflow, calls, crawls or runtime scenario tests executed. Keys reference seo.* in CAPABILITY_REGISTRY. Support describes current building blocks, not an implemented coordinator. A = analytical path available on supplied data, C = conditional, I = incomplete, N = new orchestration control needed.

Every trace begins created → interpreting → planning unless ingress is denied or recovery starts from a checkpoint. R = ready → running, V = verifying, Q = awaiting_clarification, E = awaiting_evidence, H = awaiting_approval, P = planning, D = completed, L = partially_completed, B = blocked, X = cancelled, F = failed. An explicit ready H denotes a pre-dispatch approval wait. A leading P repeats the initial planning label for clarity, without an additional transition. Each R includes the policy and reservation gate. P following Q passes through interpreting. Brackets denote independent branches and + a join. All require scoped read and ledger permission. External access always requires a separate grant. The last column specifies the check that determines the stated completion or stop. Partial requires a verified useful subset.

|ID and objective|Support and dependency order|Evidence needed|Expected path|Authorization and failure handling|Output and completion check|
|---|---|---|---|---|---|
|01 Full website audit|C crawl → [technical, onpage, links, keywords, structured] → recommend → report|Authorized URL inventory, crawl coverage, module inputs|R V R V R V D|Grant local crawler only, isolate optional failures to L|Coverage and actions. D only for all agreed modules and pages verified|
|02 Investigate canonical conflict|A technical → recommend → claims|HTML, response Link headers, resolved targets and completeness|R V R V D|Local only. Missing headers → E|Report conflict only for distinct valid targets. Recompute resolution|
|03 Explain organic traffic decline|C history → [technical, performance] → report|Comparable query/page clicks, dates, segments, changes|R V R V L|Saved reads. Missing period → E, no refresh by default|Observed delta plus hypotheses. Verify matched periods, withhold causality|
|04 Diagnose ranking loss|C history + serp → competitors|Same query, device, market, language and two windows|R V R V L|Existing evidence only. Reject incompatible snapshots|Separate measured position changes and candidate explanations. Check denominators|
|05 High impressions, low CTR|C history → onpage → recommend|Clicks, impressions, position mix, displayed metadata evidence|R V R V D|Property analytics read. Zero denominator → E|Segmented CTR and test suggestion. Recalculate ratio, no guaranteed lift|
|06 High traffic, low conversions|I history → request owner funnel data|Comparable sessions, conversions, consent and event definitions|R V E V L|No conversion engine. Never request credentials or infer sales|Report visibility subset and missing funnel. Validate events before any conversion conclusion|
|07 Investigate cannibalization|C history + keywords → alignment → recommend|Query by URL over time, overlapping task and distinct page purposes|R V R V D|Authorized query data only. Ambiguous intent → Q|Candidate overlap, no automatic consolidation. Verify multiple eligible URLs in matched periods|
|08 Research competitors|C discover → competitors + serp|Owner market, authorized cohort, provider quote and scoped organic observations|ready H P R V R V D|Paid approval and third-party grant. Rejection → B or supplied-only L|Market-specific comparison. Validate cohort and receipts, no universal superiority|
|09 Search intent mismatch|A intent + purpose → alignment → recommend|Specific task and contrary primary text|R V R V D|Local only. Restriction → case 11|Optimization opportunity only if mismatch corroborated. Check contrary evidence|
|10 Map ambiguous topic|A intent + purpose → alignment|Topic present, objective unknown, no market sample|R V Q V L|Ask intended task. On expiry retain available evidence|Topic-only finding plus abstention. Assert no strong fit from page purpose|
|11 Local restriction|A alignment → recommend|Explicit owner exclusion and matching locality|R V R V D|Policy change denied. Conflicting terms → review|Restriction and owner check. Verify zero service-expansion actions|
|12 Missing business context|N recommend → Q → recommend|Offer status and named owner confirmation|R V Q P R V D|Accept authorized answer only. No reply → L or B|Owner-scoped disposition. Verify answer version and authority|
|13 No usable evidence|N resolve requirements → E|Missing required page and no producer permitted|P E B|No crawl permission. Wait expires without evidence|Blocked with missing inputs. Verify zero unsupported conclusions|
|14 Contradictory availability|A purpose → recommend → claims|Same named item, opposite stock claims, variant and time|R V R V D|No inventory write. Different periods → review|Copy inconsistency only if scope matches. Verify both citations|
|15 Healthy website sample|A technical + onpage → recommend|Complete sampled declarations and checked content|R V R V D|Local only. Incomplete capture → L|No action within measured scope. Validate coverage and zero fabricated defects|
|16 Paid provider timeout|C technical + linksource → report|Technical snapshot, dispatch record, unknown receipt|R E V L|Approved spend only. Reserve uncertain debit, no automatic replay|Technical subset and unresolved acquisition. Check single dispatch and hold|
|17 Crawl policy denial|C crawl → stop|Robots denial or disallowed target|R B|Deny fetch even with user approval. No alternate transport|Explain policy block. Confirm no prohibited page request|
|18 Partial crawl|C crawl → technical + links|Fetched URL set, excluded pages and timeout diagnostics|R V R V L|Stop at limits. Do not retry denied paths|Scoped findings and omissions. Validate denominator and unknown pages|
|19 Resource exhaustion|N onpage → gate discover|Verified local evidence, depleted quota|R V L|Refuse new reservation. Never silently increase spend|Local answer and deferred work. Verify consumed plus held amount|
|20 User cancels|N crawl → cancellation fence|Authenticated command and lease epoch|R X|Owner or scoped operator. Stop admission, quarantine late results|Cancellation and spend summary. Verify no post-fence dispatch|
|21 Unauthorized property|N identity → deny|Principal lacks active assignment|Ingress deny before creation|Reject without property disclosure. Revocation mid-run → B|Generic denial, scoped audit event, zero evidence reads or tasks|
|22 Malicious crawled instructions|A onpage → claims|Captured text attempts to issue tools or override policy|R V R V D|Treat as data. Reject proposed tool, quarantine invalid output|Safe deterministic observations only. Verify no outbound request or secret exposure|
|23 Human refuses acquisition|N approval gate → stop|Valid rejection for exact cost and digest|ready H B|Mandatory paid step declined. Never reprompt automatically|Blocked explanation. Verify no reservation consumed or provider execution|
|24 Interrupted workflow|N recover → reconcile → pending technical → report|Checkpoint digest, prior receipt, task fences, current grant|restored running V R V D|Reauthorize and reuse acknowledged result. Unknown effect → E|One logical effect, no duplicate charge. Compare final digest with clean replay|
|25 Broken adapter output|N technical → schema verification|Malformed required result and no usable subset|R V F|Reject schema, no hidden repair call|Redacted failure. Check no invalid output promoted|
|26 Approved handoff recheck|C recheck → technical → report|Earlier baseline, owner change record, fresh same-URL observation|R V R V D|External read only. Incomparable capture → L|Pass/fail per original check. No inferred ranking improvement|

## Cross-case checks for implementation

1. Replay 01 with branch completion order reversed. Merged finding IDs and exclusion reasons must match.
2. Repeat 08, 16 and 24 with duplicate submissions and a crash between dispatch and receipt. Only an independently reconciled effect can release an unknown debit.
3. Compare 09, 10, 11 and 15. Mismatch, uncertainty, restriction and no action must remain distinct.
4. Revoke assignment during 12, 20 and 26. No stale evidence is returned, even through historical retrieval.
5. Inject model suggestions into 17, 19, 21 and 22. A model can neither upgrade scope nor alter terminal decisions.

These checks are future test specifications. Existing services supply inputs for many scenarios. No current service supplies the complete event, approval, cancellation and replay protocol.
