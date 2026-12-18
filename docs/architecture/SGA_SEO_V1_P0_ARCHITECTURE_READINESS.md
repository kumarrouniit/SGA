# SGA SEO V1 Phase 0 • Architecture readiness

## Verified engineering boundaries

Paths in this section are relative to src/sga unless indicated. This is a local test baseline. It confers no execution authority.

| Responsibility | Entry and enforcement | Test evidence under tests/ |
|---|---|---|
| Current application | api.py:1101 create_app constructs the existing MainAgent and database wrapper. agents/main_agent.py:104 retains existing routing. No orchestration production registration was added. | test_api.py, test_performance_evidence.py:1155 and :2662, test_structured_data_agent.py:498 |
| Interpretation and planning | orchestration/interpreter.py:90 interpret, planner.py:34 plan and offline.py:122 compile_offline. A proposal cannot dispatch itself. | test_orchestration_interpreter.py, test_orchestration_planner.py and test_orchestration_interface.py:385 |
| Synthetic authority | boundary.py:159 Boundary.authenticate checks exact opaque membership, session, expiration, owner, policy and property. Reviewer checks also revalidate the owner. Actual application account fields appear in auth/service.py:85. | test_boundary_h1.py:342 test_identity and :732 test_custody |
| Provisioning | boundary.py:201 build, :266 provision and :313 request. integration.py:148 initialize compares custody and the API marker under the existing ledger lock. | test_boundary_h1.py:601 test_cut and :627 test_race |
| Evidence | evidence.py:59 Vault and :341 register, boundary.py:94 persist. Digest equality cannot establish the truth of supplied content. | test_boundary_h1.py:732 test_custody and :794 test_history |
| Authorization and accounting | authorization.py:94 _identity, persistence.py:105 Ledger.apply and :171 lock. Approval stays separate from the owner operation. | test_orchestration_interface.py:504 test_review and :484 test_shared, test_orchestration_persistence.py:457 test_audit_finance |
| Execution | offline.py:202 compose, execution.py and verification_ledger.py:431 coordinate_verified retain compact LangGraph execution with bounded local analytical adapters. | test_offline_graph.py:216 test_chains and test_boundary_h1.py:414 test_end_to_end |
| Verification | verification_ledger.py:88 contract, :104 compatibility, :135 _decision and :231 verify. integration.py:194 snapshot and :305 delivery gate the result. | test_verification_ledger.py:291 test_all_chains and test_boundary_h1.py:794 test_history |
| Replanning | verification_ledger.py:258 supersede_pending and :304 revise, integration.py:425 replacement. Successor installation requires current binding and compatible source versions. | test_replacement_closure.py:118 test_chain, test_supersession.py:51 test_replace and test_boundary_h1.py:859 test_grant_revision |
| Cancellation and recovery | integration.py:619 _workflow and the protected ledger retain possible-effect liability. Recovery cannot synthesize a missing payload. | test_offline_graph.py:448 test_windows, test_verification_ledger.py:213 test_windows, test_boundary_h1.py:826 test_cancel_during_ingestion |

The production factory, historical migration files, capability registry, adapters, limits and historical expectations retain their H.1 contents. The accepted H.1 population comprises 27 capabilities, 15 offline adapters and 22 interpretation families. The migration head is 0010_verification. The fixture custody relation exists only on the disposable bootstrap path. No database schema was changed in the original application.

## Interpretation of results

A durable workflow and settled operations prove progress through the execution protocol. Independent checks must still establish which observations support the finding and whether the complete objective has been met. A supported recommendation cannot authorize publishing. Implementation, business outcome and causal improvement remain separately unverified. The test suite uses development fixtures and local analytical engines. It supplies no new professional labels or live SEO accuracy measurement.

## Performance investigation and open issues

Boundary.request performs identity resolution, custody readback and reconstruction on every call, including read-only requests. Boundary.build validates the submitted inventory and recreates each candidate Vault, plan and session. Grants additionally validate owner identity. The request path rechecks the identity before delegating to OfflineService. Several checks also query database identity. Rebuilding future revisions on a status read is an optimization candidate. It also means an expired candidate can block current inspection. Commands take protected pre- and post-operation snapshots. Result delivery recomputes and compares the stored decision. These are identifiable sources of work. The cursor counts alone do not establish how many statements can safely be removed.

Profile each purpose separately before optimizing. Consider request-local sharing of immutable decoded observations keyed by tenant, property, workflow, revision, source and contract digests. Never reuse authorization, membership, time validity, mutable ledger balances or execution approval across requests. Measure cold and warm runs and rerun contamination, stale-authority, crash and replay tests before changing that boundary. No optimization, limit increase or additional dispatch route was implemented here.

## Readiness and outstanding decisions

Local engineering may continue after review. Publication is blocked by the index and confidentiality issues documented in the security review. The production identity bridge, independent held-out evaluation, long-term evidence protection, safe cancellation when evidence has expired, historical verifier dispatch and operational resilience remain open. Keep SEO separate from unrelated applications. No GEO, AEO, live acquisition, authenticated production workflow or site change is included.

## Proposed Phase 1 vertical slice for review only

Start with one property and a supplied offline URL inventory. Trace indexability and canonical evidence through the existing technical engine and orchestrator. Preserve original request URL, final URL, response status, redirect observations, robots decision, fetch completion, canonical declarations and applicable source times. Scope resolution and URL handling must remain subject to the existing crawler safeguards in crawler/service.py:133, :439, :618 and :730.

Include healthy self-canonical, absent canonical, conflicting declarations, redirected target, confirmed 404 and 410, robots denial, connect timeout, incomplete body and stale observation controls. A fetch failure does not establish absence. Robots disallow alone does not establish noindex. A declared canonical does not prove search-engine selection. Withhold corrective action when corroboration is missing. Return evidence-linked findings, review disposition and a concrete follow-up comparison using a second authorized snapshot. Validate findings against frozen positive, negative and contradictory controls, preserve all current identities and ceilings, and report false eligibility and abstentions separately. This is a proposal only.
