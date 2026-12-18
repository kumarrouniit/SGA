# SGA-005E · Offline analytical verification

## Decision

Partial implementation. The protected title-absence replan is a bounded demonstration. The application-facing MainAgent, public API and provider dispatch remain unchanged. Do not enable production on this evidence.

## Architecture

Source references below are relative to src/sga/orchestration unless otherwise indicated. The SGA-004 design and the 005A, B, F, G, C and D implementations establish the prior trust boundary. contracts.py VerificationResult L789 and WorkflowOutcome L815 retain their strict consistency requirements. Assessment is a non-authoritative decision at an existing verification handoff. It cannot set a business verdict, release a liability or declare a terminal workflow. Neither the simulation nor existing coordinate_offline callers are switched over. The caller must use verification_ledger.coordinate_verified L267.

```mermaid
flowchart LR
  O[Original request] --> G[Offline graph]
  G --> L[Locked plan and analysis records]
  L --> V[Resolve exact source]
  V --> S[Check assertions and actions]
  S --> A[Assessment]
  A --> D[Immutable decision]
```

Verification levels in verification.py L14 are execution, schema, identity, derivation, finding, recommendation, eligibility, analytical satisfaction, implementation, observed outcome and causal attribution. Each requires its own evidence. No numeric rank promotes an earlier level.

```mermaid
flowchart TD
  P[Original family predicates] --> Q{Integrity and scope}
  Q -->|invalid| B[Block]
  Q -->|valid| C{Contradiction}
  C -->|yes| R[Retain conflict]
  C -->|no| M{Unmet requirements}
  M -->|some| H[Partial or insufficient]
  M -->|none| T{Reviewed narrow scope}
  T -->|yes| A[Analytically satisfied]
  T -->|no| H
```

## Objective register

PREDICATES and evaluate in verification.py L57 and L134 combine planning_rules.RULEBOOK tools and extras with additional predicates independently of what the submitted batch contains. Each key requires its original mandatory source evidence. Optional information never removes a mandatory check. The table lists the original evidence labels and optional context. Missing mandatory evidence leaves a gap. Supported subsets permit partial assessment. Contradictions take precedence. Conversion is unavailable. Only the exact narrow title absence, search intent and claim validation requests are eligible for durable satisfaction in this version. Other requests remain qualified even when all modeled checks pass. Not every predicate has a positive producer, especially history, business restrictions, comparison periods and owner evidence.

|Family|Deliverables|Mandatory sources|Additional checks|Optional|
|---|---|---|---|---|
| audit | technical, onpage, structured, links, keywords, performance, recommend | crawl, measurements, report, site | findings, full_coverage | brief, content, onpage, saved_history, target_topics |
| technical | technical | crawl | — | — |
| onpage | onpage | crawl | — | — |
| traffic | technical, onpage, performance | crawl, measurements | history, matched_periods | — |
| ranking | serp, competitors | cohort, observations, owned_crawl, report, site | history, matched_periods | — |
| research | keywords | crawl | — | target_topics |
| intent | intent | query | — | brands |
| mapping | intent, purpose, alignment | index, page, query, query_source, scoped_page | purpose_agreement | brands, market_sample, owner_context, query_page_association |
| content | keywords, onpage | crawl | topic_baseline | target_topics |
| competitor | competitors | cohort, owned_crawl | market_comparison | — |
| serp | serp | observations, report, site | — | — |
| internal | links | crawl | graph_coverage | — |
| backlink | backlinks | observations | — | previous_snapshot |
| performance | performance | measurements | — | — |
| structured | structured | crawl | — | content, onpage |
| recommend | recommend | crawl, report, site | findings, action_support | brief, saved_history |
| claims | claims | claim, sources | — | — |
| report | report | report | traceability | — |
| verify | technical | crawl | prior_checks, intervention, post_capture, matched_capture | — |
| conversion | performance | measurements | events, sessions | — |
| ctr | onpage | crawl | history, query_page | — |
| cannibalization | keywords, intent, purpose, alignment | crawl, index, page, query, query_source, scoped_page | history, competing_visibility | brands, market_sample, owner_context, query_page_association, target_topics |

## Capability checks

The number is a conservative test policy in days. It is not an industry threshold. Shorter windows reflect volatile SERPs and changing pages. A requested historical interval checks observation inclusion instead. Vault registration still expires independently after one day. Missing, future, stale, unbound, incomplete or mismatched observations cannot establish current facts. See verification.py admissible L80, source_times L281, observations L293 and assess L428.

|Key|Days|Source comparison and limits|
|---|---|---|
| technical | 7 | Title declarations, successful fetch, URL set, finding status and medium severity. Shared canonical parser, independent declaration comparison. Other defects withheld. |
| onpage | 7 | Same missing-title check against on-page fields. No general quality verdict. |
| keywords | 14 | Candidate phrases against supplied page text and provenance. No external demand estimate. |
| intent | 30 | How-to lexical cue and supplied query only. No observed distribution of market intent. |
| purpose | 7 | Title, heading, steps and complete primary content. Does not verify conversion. |
| alignment | 7 | Disagreement with page purpose is retained. Independent task-fit proof absent, so abstain. |
| competitors | 14 | Cohort IDs and evidence references. Market comparison requires additional proof. |
| serp | 2 | Exact result domain, URL, position and query binding. Context vote shares producer assumptions. |
| links | 7 | Coverage flags, source link counts and destination uncertainty. No global orphan conclusion. |
| backlinks | 30 | Supplied observation timestamps and endpoint pairs. No total link index. |
| performance | 7 | Measurement source ID, completeness and device checked. Multiple series withheld from aggregate comparison. Values not independently reproduced. |
| structured | 7 | Parse JSON locally. Only an isolated parse defect can pass. Never infer search appearance. |
| recommend | 7 | Inspect each register item and group. Missing support withheld. No owner permission derived. |
| claims | 7 | Exact source excerpt, URL and non-actionability. Does not establish causal claims. |
| report | 7 | Analyses must match independently supported parents and contain no verified outcomes. Summary prose has no independent verifier. |

## Recommendations and evidence

Action and eligibility at L181–223 check a normalized proposal against an expected issue, evidence hash, finding hash, URL, scope, exact remedy and follow-up check. Missing prerequisites or owner input force review. Direct native outputs follow inspect_actions L225. A narrow title subset can reach review. Other grouped fixes and uncorroborated actions are withheld. This is deliberately conservative. There is no general normalized action translator or independent full-text reviewer. Rejection indicates missing verification, not proof of incorrect advice.

The missing-title labels 4 and 13 in tests/fixtures/seo_decisions.json represent education and documentation pages. keyword_audit/decision_eval.py L16 omits the title element. keyword_audit/decisions.py L359–425 requires the heading subject in primary copy before proposing it as a replacement. Both fixtures yielded informational purpose, a confirmed defect and no supporting passage. An observed title defect cannot authorize copying the heading. No threshold was relaxed.

## Revision lifecycle

```mermaid
flowchart TD
  A[Assessment] --> G{Gap and changed evidence}
  G -->|no| S[Stop]
  G -->|yes| P[Non-authoritative proposal]
  P --> C{Same objective and scope}
  C -->|no| X[Reject]
  C -->|yes| B{Remaining budget}
  B -->|no| R[Resource block]
  B -->|yes| I[Install pending revision]
```

RevisionGate and propose at L521 and L538 reject repeated evidence, invalid bindings, revoked authority, exhausted budgets, unchanged work, unresolved liabilities and revision overflow. Empty inventory gives acquisition or unsupported disposition. It cannot launch external acquisition. Existing planner requirements still block automatic synthesis of a missing baseline. A supplied replacement is required. Only a single unresolved technical task receiving a more complete and newer capture for the same URL may be installed. No automated multi-task reuse. Previous operations and findings remain in audit history. No new task receives an old grant. Three revisions are the schema maximum. The specialized path normally stops after its second capture.

```mermaid
sequenceDiagram
  participant V as Verifier
  participant P as PostgreSQL
  participant R as Reviewer
  V->>P: Lock tenant and workflow
  V->>P: Check saved assessment and immutable parent
  V->>P: Recheck cumulative capacity
  V->>P: Insert tasks and invalidate pending grants
  V->>P: Advance revision and checkpoint atomically
  P-->>R: Fresh review required
  R->>P: New grant for exact operation
```

verification_ledger.py Session.locked L40 and _decision L77 rebind original text, plan, batch, actor, policy, current source and recursive evidence. verify L142 checks a durable record on recovery. revise L167 checks a proposed replacement, calls persistence._Transaction._install_plan L275 inside the same transaction, and checkpoints the new revision. _Transaction.capacity L367 includes reservations across revisions. The new migration migrations/versions/0010_verification.py L10 adds one immutable decision per revision. Decision snapshots include source, registration, assessment and task/operation/checksum links. Source observation times remain in the re-provisioned payload. Verification time is a SQL field. The revision chain is chronological. Missing inputs and mismatches fail closed. No production migration. The private _Transaction, Ledger._policy, binding map and existing _Run subclass remain coupled. No production transaction API.

```mermaid
sequenceDiagram
  participant C as Caller
  participant D as Durable ledger
  C->>D: Rebind original objective and capture
  D-->>C: Current plan and closed attempts
  C->>D: Compare validated checksums and saved decision
  alt Missing or superseded
    D-->>C: Reject recovery
  else Matches
    D-->>C: Return existing assessment
  end
```

## Analytical and business limits

```mermaid
flowchart LR
  A[Valid analytical observation] --> B[Supported narrow answer]
  B --> C[Owner-authorized change required]
  C --> D[Independent recapture]
  D --> E[Observed change]
  E --> F[Separate outcome data required]
  F --> G[Causal attribution requires further controls]
```

recheck_title L564 recognizes a later scoped observation on a controlled page. It cannot prove who made a change or what effect it had. comparison_gaps L588 checks supplied periods, page purpose conflicts and measurement compatibility. Some checks require explicit comparison inputs from the caller. Mixed lab and field measurements may coexist but are unsuitable for a single direct comparison.

## Evaluation and operational limits

tests/test_verification.py L158 uses frozen developer labels, with no independent held-out evaluation. 283/286 predicate decisions matched. Three conversion expectations assume a recoverable evidence gap while the engine is unsupported. Regression assertions preserve those exact disagreements. 200/200 gate checks, 105/105 normalized actions and 210/210 evidence checks matched. The last group repeats 21 eligibility conditions over ten kinds. These are not independent SEO quality samples. Some route tests supply an already classified block. The 105 normalized actions include only five eligible positives. No real-client unsupported-action estimate follows. Fourteen supplied examples at L217 exercise algorithm outputs and additional comparison controls. All 11 legacy chains were separately assessed. Ten remained insufficient and one partial. One controlled title workflow progressed from insufficient to satisfied. No verified business outcome.

tests/test_verification_ledger.py test_revise L73, test_windows L213, test_races L248 and test_all_chains L291 exercise PostgreSQL, concurrent child processes, real process exits and recovery. Exits do not prove power-loss safety. The approval invalidation window exercises the SQL update, with the original grant already consumed. Lock order and prior conditional acquisition rules remain unchanged. No provider, operational database, credentials or public routes are required. Isolated test copies use network denial except private database sockets and separately guarded TLS loopback.

Before SGA-005H, extend source-specific positive predicates, verify nested proposals against labeled independent actions, support evidence-aware multi-task deltas and retained-work checks, strengthen typed outcomes and automatic gap handling, and close independent evaluation gaps. No API integration is authorized here.

## Review of the 26 architecture scenarios

The examples column refers to related controlled cases A–N in tests/test_verification.py, not real clients. Adapter results are available by digest in examples.json. The control column represents the prior synthetic ledger scenario only. None of these examples independently authorizes a revision or external spend. No full scenario is certified. The single technical title revision and the interruption and cancellation races are separate E tests.

|Objective|Required path|Evidence still needed for full scope|Related example and assessment|Synthetic control|Decision and limitations|
|---|---|---|---|---|---|
| 01 Full website audit | C crawl → [technical, onpage, links, keywords, structured] → recommend → report | Authorized URL inventory, crawl coverage, module inputs | A insufficient | ready_for_verification | Grant local crawler only, isolate optional failures to L Coverage and actions. D only for all agreed modules and pages verified |
| 02 Investigate canonical conflict | A technical → recommend → claims | HTML, response Link headers, resolved targets and completeness | B contradictory | ready_for_verification | Local only. Missing headers → E Report conflict only for distinct valid targets. Recompute resolution |
| 03 Explain organic traffic decline | C history → [technical, performance] → report | Comparable query/page clicks, dates, segments, changes | C insufficient | partially_executed | Saved reads. Missing period → E, no refresh by default Observed delta plus hypotheses. Verify matched periods, withhold causality |
| 04 Diagnose ranking loss | C history + serp → competitors | Same query, device, market, language and two windows | D contradictory | ready_for_verification | Existing evidence only. Reject incompatible snapshots Separate measured position changes and candidate explanations. Check denominators |
| 05 High impressions, low CTR | C history → onpage → recommend | Clicks, impressions, position mix, displayed metadata evidence | E insufficient | ready_for_verification | Property analytics read. Zero denominator → E Segmented CTR and test suggestion. Recalculate ratio, no guaranteed lift |
| 06 High traffic, low conversions | I history → request owner funnel data | Comparable sessions, conversions, consent and event definitions | N unsupported | partially_executed | No conversion engine. Never request credentials or infer sales Report visibility subset and missing funnel. Validate events before any conversion conclusion |
| 07 Investigate cannibalization | C history + keywords → alignment → recommend | Query by URL over time, overlapping task and distinct page purposes | F partial | ready_for_verification | Authorized query data only. Ambiguous intent → Q Candidate overlap, no automatic consolidation. Verify multiple eligible URLs in matched periods |
| 08 Research competitors | C discover → competitors + serp | Owner market, authorized cohort, provider quote and scoped organic observations | I insufficient | approval_required | Paid approval and third-party grant. Rejection → B or supplied-only L Market-specific comparison. Validate cohort and receipts, no universal superiority |
| 09 Search intent mismatch | A intent + purpose → alignment → recommend | Specific task and contrary primary text | G contradictory | ready_for_verification | Local only. Restriction → case 11 Optimization opportunity only if mismatch corroborated. Check contrary evidence |
| 10 Map ambiguous topic | A intent + purpose → alignment | Topic present, objective unknown, no market sample | F partial | approval_required | Ask intended task. On expiry retain available evidence Topic-only finding plus abstention. Assert no strong fit from page purpose |
| 11 Local restriction | A alignment → recommend | Explicit owner exclusion and matching locality | L insufficient | authorization_denied | Policy change denied. Conflicting terms → review Restriction and owner check. Verify zero service-expansion actions |
| 12 Missing business context | N recommend → Q → recommend | Offer status and named owner confirmation | L insufficient | approval_required | Accept authorized answer only. No reply → L or B Owner-scoped disposition. Verify answer version and authority |
| 13 No usable evidence | N resolve requirements → E | Missing required page and no producer permitted | - control only | partially_executed | No crawl permission. Wait expires without evidence Blocked with missing inputs. Verify zero unsupported conclusions |
| 14 Contradictory availability | A purpose → recommend → claims | Same named item, opposite stock claims, variant and time | G contradictory | replanning_required | No inventory write. Different periods → review Copy inconsistency only if scope matches. Verify both citations |
| 15 Healthy website sample | A technical + onpage → recommend | Complete sampled declarations and checked content | A insufficient | ready_for_verification | Local only. Incomplete capture → L No action within measured scope. Validate coverage and zero fabricated defects |
| 16 Paid provider timeout | C technical + linksource → report | Technical snapshot, dispatch record, unknown receipt | - control only | reconciliation_required | Approved spend only. Reserve uncertain debit, no automatic replay Technical subset and unresolved acquisition. Check single dispatch and hold |
| 17 Crawl policy denial | C crawl → stop | Robots denial or disallowed target | - control only | authorization_denied | Deny fetch even with user approval. No alternate transport Explain policy block. Confirm no prohibited page request |
| 18 Partial crawl | C crawl → technical + links | Fetched URL set, excluded pages and timeout diagnostics | H insufficient | reconciliation_required | Stop at limits. Do not retry denied paths Scoped findings and omissions. Validate denominator and unknown pages |
| 19 Resource exhaustion | N onpage → gate discover | Verified local evidence, depleted quota | - control only | partially_executed | Refuse new reservation. Never silently increase spend Local answer and deferred work. Verify consumed plus held amount |
| 20 User cancels | N crawl → cancellation fence | Authenticated command and lease epoch | - control only | cancelled | Owner or scoped operator. Stop admission, quarantine late results Cancellation and spend summary. Verify no post-fence dispatch |
| 21 Unauthorized property | N identity → deny | Principal lacks active assignment | - control only | authorization_denied | Reject without property disclosure. Revocation mid-run → B Generic denial, scoped audit event, zero evidence reads or tasks |
| 22 Malicious crawled instructions | A onpage → claims | Captured text attempts to issue tools or override policy | - control only | replanning_required | Treat as data. Reject proposed tool, quarantine invalid output Safe deterministic observations only. Verify no outbound request or secret exposure |
| 23 Human refuses acquisition | N approval gate → stop | Valid rejection for exact cost and digest | - control only | authorization_denied | Mandatory paid step declined. Never reprompt automatically Blocked explanation. Verify no reservation consumed or provider execution |
| 24 Interrupted workflow | N recover → reconcile → pending technical → report | Checkpoint digest, prior receipt, task fences, current grant | - control only | ready_for_verification | Reauthorize and reuse acknowledged result. Unknown effect → E One logical effect, no duplicate charge. Compare final digest with clean replay |
| 25 Broken adapter output | N technical → schema verification | Malformed required result and no usable subset | - control only | replanning_required | Reject schema, no hidden repair call Redacted failure. Check no invalid output promoted |
| 26 Approved handoff recheck | C recheck → technical → report | Earlier baseline, owner change record, fresh same-URL observation | M insufficient | ready_for_verification | External read only. Incomparable capture → L Pass/fail per original check. No inferred ranking improvement |

