# Phase 3 · Decision architecture

## Execution boundary

The same bounded technical objective enters Boundary.build. An optional tuple of owner priorities now lives on SourcePermit. Each permit was already tied to an owner scope, workflow, observation time and dataset digest. The request schema has no priority inputs. Only a trusted provisioner can supply these fields. The synthetic permit remains the only supported provenance. There is no change to production authentication, capability permissions, financial controls, approval gates, live acquisition or public routing.

1. Boundary.build resolves the authorized crawl, verifies that every supplied URL is an exact observed final subject, checks uniqueness and rejects future context. The ordinary scope check on the dataset remains mandatory.
2. The permit including the priority tuple is retained in the existing custody envelope. Rebuilding the same request with changed context fails its stored-envelope comparison. Empty priority data is omitted to avoid changing older empty envelopes.
3. The immutable Session carries context. The technical decision contract advances from 2.0.0 to 3.0.0 and includes a context digest. Previously verified technical investigations must not be silently reinterpreted under new rules. No compatibility with old stored Phase 2 decisions is claimed.
4. The existing technical specialist, registration, source verification, claim checks and manual review rules run first. investigation.investigate adds decision records. decision_context.check_decisions checks source identity, timestamps, support, withholding and explicit prohibitions. The existing decision ledger and delivery digest cover both structured decisions and report text.
5. The owner queue is separate from technical urgency. It can defer low-importance or retired content without changing a diagnostic label. Unknown, expired or contradictory input cannot establish a business outcome. Human approval remains mandatory.

## Study boundary

The local evaluation has two lanes. The product path uses the controlled PostgreSQL workflow. The larger synthetic study is a component experiment invoking the technical engine and investigation directly. Its context IDs and content digests are deterministic test identifiers. They are not authorization records, registered artifacts or evidence of 50 completed orchestrations.

tests/p3_study.py takes only evidence. The initial prediction process ran in a private test copy that did not contain Phase 3 checks or scores. Its command accepted no answers. tests/p3_evaluation.py has no dependency on SGA analytical modules. It validates frozen inputs and scores predictions separately. The regression replay can access the locked expected artifacts for equality assertions. This is functional separation, not an adversarial OS isolation guarantee.

The coordinator accepts a separately identified, authorized and previously redacted population. Such material needs externally verified authorization, provenance, rights and reviewer custody. There is no live acquisition path. No professional reference population was received.
