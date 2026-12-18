# SGA-005E.1 verification and replanning hardening

**Decision — PARTIAL.** Private synthetic SEO workflows only. All paths below are relative to /Users/rouniitkumar/Desktop/SGA. No production routing, acquisition, installation, website changes, automatic approvals or expenditure. Migration 0010_verification remains the head. No schema change.

## Architecture and decision boundaries

```mermaid
flowchart LR
  Q[Objective and context] --> I[Interpretation and registry]
  I -->|empty inventory| A[minimum_plan advisory only]
  I -->|offline dataset| P[Validated revision DAG]
  P --> L[PostgreSQL admission and receipts]
  L --> V[Registered artifacts and source checks]
  V --> R[Native action review]
  R --> S[Scoped assessment]
  S -->|unmet and better capture| P
```

```mermaid
flowchart TD
  B[Locked workflow] --> C{Current plan and intact derivation?}
  C -->|no| X[Reject or reconcile]
  C -->|yes| D{Exact subject, complete and timely?}
  D -->|no| M[Missing evidence or contradiction]
  D -->|yes| E{All predicates and narrow deliverable?}
  E -->|no| F[Partial or insufficient]
  E -->|yes| G[Analytical satisfaction only]
```

The eleven levels in src/sga/orchestration/verification.py stay separate. Execution, schema, identity, derivation, finding, recommendation, eligibility, analysis, implementation, observed outcome and business outcome require distinct evidence. No implementation, uplift or commercial result is verified. Assessment and advice grant no authority. Proposal.authorized and Decision.dispatchable remain false.

## Predicate matrix

verification.py:81 admissible, :244 observations and :426 assess implement evidence checks. verification_ledger.py:79 _decision validates the actual requests and applies the final deliverable grammar. The lower-level assess function is a predicate evaluator for already validated inputs. Never expose it as a trusted result endpoint. Synthetic query interpretation has no market timestamp. It only applies to current fixture inputs. The vault and artifact TTL is one day. Page observations must be at most seven days old, keyword and competitor observations fourteen days, SERP two days, backlink observations thirty days. Explicit historical windows require observations within the requested window and a completed period. Historical coverage is not proof of current conditions.

For every row, require the same objective, property, subject, schema, receipt and source chain. An incomplete applicable predicate with other supported evidence yields partial coverage. Without support abstain and request the missing inputs. Conflicting declarations or mixed subjects prevent satisfaction. Resolve owner restrictions before action. The table names evidence to supply if absent and the strongest supported conclusion. Narrow scope is intentional. Compound requests generally remain partial.

|Objective and deliverable|Mandatory evidence and positive boundary|Missing or unsupported|
|---|---|---|
|Audit, site coverage|All agreed pages and modules, findings and coverage denominator|No exhaustive denominator. Report only observed checks|
|Technical, title absence|Successful page, complete head, no title, matching verified rule and priority|Other diagnoses require separate evidence|
|On-page, title absence|Complete head and matching low-priority page finding|No content quality inference|
|Traffic decline, explanation|Matched dated query and page history, technical, content and speed checks|No causal diagnosis|
|Ranking loss, comparison|Matched periods, cohort and SERPs|No historical rank diagnosis|
|Research, terms|Exact observed copy and keyword provenance|No volume or demand inference|
|Intent, classification|Unambiguous instructional query with supported classification|No market generalization|
|Mapping, task fit|Same query, URL, matching heading and title, complete ordered passage, entities, intent, purpose and strong fit|No implementation readiness from fit|
|Content, baseline|Keyword copy, page checks and topic baseline|Missing independent topic evidence|
|Competitor, comparison|Candidate IDs, evidence and comparable market|Qualification alone is insufficient|
|SERP, observed results|Query, market, device, timestamp, distinct hosts and ordered results|No ranking claim from a listing|
|Internal, link coverage|Nonempty complete graph, fetched targets, matching counts and no unresolved findings|No sitewide orphan conclusion|
|Backlink, inventory|Dated source and destination pairs|No exhaustive link profile or value claim|
|Performance, measures|Complete source, device and comparable metric series|No cause or field improvement|
|Structured, JSON syntax|One scoped block, independent parse failure and linked native syntax finding|No feature eligibility|
|Recommend, title review|Source-confirmed issue and every action eligible|Restrictions, missing corroboration or unknown rule block approval|
|Claims, quotation|Literal supplied excerpt on matching URL, supported non-actionable output|No inference beyond text|
|Report, syntax trace|Scoped structured result, exact parent set and values, no verified outcomes|No certification of arbitrary narrative|
|Verify, intervention|Baseline checks, authorized change and matched later capture|No automatic verification|
|Conversion, analysis|Incomplete capability even with event or session data|Unsupported|
|CTR, comparison|Comparable query-page impressions and clicks, page evidence|No attribution|
|Cannibalization, competition|Overlapping visibility history, keyword and page purpose evidence|No conclusion from similarity alone|

Positive source checks for keywords, SERP, competitors, performance and links vary in strength. The final grammar withholds broad conclusions even if an adapter passes. Full graph, independent market, performance and general reporting accuracy remain unverified. The implementation uses producer schemas, the existing canonical helper and shared recommendation templates. Those dependencies can reproduce correlated errors.

## Native actions and planning

action_review.py:58 review checks the URL, declaration reference, source time, defect, conflicting canonicals, remedy, owner dependencies, verification text and promises. :251 inspect emits indexed dispositions. The native engine is unchanged. Eligible means a supported analytical proposal subject to editorial authorization. Review means a supported group or unresolved owner prerequisites. Defect preserves a confirmed missing title without verified wording. Unsupported rejects mismatches. Insufficient withholds unreviewed rules or missing observations. Conflicting requires resolution, prohibited respects owner restrictions, none means no defect to remedy. Only an all-eligible register can establish action support. Empty registers do not pass. The detector is conservative and lexical. It cannot prove arbitrary language safe.

evidence_plan.py:67 minimum_plan combines existing interpreter, RULEBOOK, planner and registry. Each missing requirement names a minimal sample, potential producer or owner input, schema, permissions, approval, effect, quote and dependencies. This is a separate offline advice entry point. It never dispatches. The previous empty status helper stays compatible. No quotation is an authorization.

## Durable revision protocol

```mermaid
stateDiagram-v2
  verifying --> blocked: stale, no progress, liability or limit
  verifying --> installing: locked prior proof and new evidence
  installing --> verifying: transaction rollback
  installing --> awaiting_approval: commit plan, tasks, edges, audit and checkpoint
  awaiting_approval --> analyzing: independently approved replacements
  analyzing --> verifying: receipts and registered outputs
  analyzing --> blocked: execution limit
  verifying --> cancelled: cancellation wins lock
```

verification_ledger.py:200 revise preserves the prior single-task path and calls retention.py:120 install for multi-task transitions. planner.py:34 plan permits bounded technical supplementation for mapping with recommendations. offline.py:109 compile_offline recreates dependencies and validates the batch. A later same-URL capture must improve head, link or primary-content coverage relevant to an unmet predicate. Reject repeated sources, changed context, conflicts and stale decisions. The multi-task path caps the revision number at three. This is a single-page subset of possible DAG mutations. It does not optimize task selection or demonstrate every shape.

retention.py:15 retained revalidates the previous intent request, closed attempt, receipt, artifact, version, TTL, source, proof and current task metadata against the workflow event. The source projection is the unchanged query because the intent adapter reads only that input. The whole new dataset and current request have separate digests. Only the direct transition from revision one reuses intent. Page-dependent results are superseded and marked invalidated on their replacements. A later revision requires fresh execution. sg_task.evidence and sg_event retain the distinction without rewriting history. Missing or altered proof blocks reuse. PostgreSQL and trusted vault provisioning remain part of the trust boundary.

evidence.py:200 registered_parents resolves a validated carried parent. offline.py:298 check_plan rechecks it against the new payload. execution.py:463 projects completion without a replacement operation. New operations still require separate approvals, capacity and receipts. No reset of tenant consumption or liabilities. The install uses _Transaction._install_plan and the existing tenant and flow locks. A plan preview is neither a reservation nor a guarantee that the whole graph will fit. Exhaustion can occur mid-graph. Recovery requires the original trusted session inputs. No power-loss or distributed recovery claim.

## Evaluation and limitations

tests/fixtures/hardening_v1.json, tests/test_hardening.py and tests/test_hardening_dag.py are developer-authored. Fixtures overlap development data. No independent or held-out labels. The original 283/286 objective, 200/200 control, 105/105 normalized and 210/210 quality results remain frozen. Conversion empty, partial and stale originally expected acquisition, partial and insufficient. Reviewed interpretation gives capability availability precedence, so all three remain unsupported. This interpretation does not replace the original labels.

First native pass matched five of eleven dispositions. The title-duplicate solution and several grouped remedies and evidence fields were misread. The objective run stopped on a structured finding using evidence_refs. The initial two DAG runs exposed a workflow audit event incorrectly tied to a nonexistent reused operation and the larger graph hitting its existing transition ceiling. The revised test requires a safe resource stop for that graph. It is still incomplete. No previous test or fixture was changed.

Final developer checks cover three eligible actions, two missing-title defects (original cases 4 and 13), six manual reviews, ten insufficient and one conflict. Three true positives, zero false positives and zero misses on these labels. Eleven traceable supported actions, zero explicit unsupported classifications and zero wrong targets detected in the native sample. The ten unreviewed cases cannot be counted as safe. The two title cases lack wording support. Separate corruption controls include wrong targets, promises, dates and forged authority. Independent unsupported rate and general precision remain unknown.

The archive indexes existing domain assertions by test, line and hash. A test function is not an independent analytical case. Reporting has only seven indexed summary tests. Twenty materially distinct new observations per domain have not been demonstrated. A professional benchmark still needs independent outcome labels, healthy controls, unusual site structures, multilingual ambiguity and measurement history.

The PostgreSQL harness tests five genuine process exits, competing revisions, verification, cancellation, exhausted shared budgets, rejected stale sessions, expired reuse and missing vault recovery. It does not establish a race with partially remaining shared capacity or actual external settlement. Uncertain-effect handling continues to rely on existing synthetic reconciliation tests. No external effect is attempted. SGA-005H is deferred.
