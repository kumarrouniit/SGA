# Phase 1 · Technical investigation architecture

18 December 2026 · Local synthetic analysis only

## Decision

Use one explicit objective, `technical seo indexability and canonical investigation`. The planner already understands the technical family. A successful technical task establishes execution, but the earlier narrow title assertions alone cannot establish this objective. A versioned verification rule now derives a bounded investigation from the registered response and its authorized source. Other objectives retain their previous rules. There is no second planner, crawler, approval service or persistence schema.

## Dependency map

Paths below start at `src/sga/`.

| Boundary | Existing functions and new responsibilities |
|---|---|
| Identity and scope | `orchestration/boundary.py:159,201,266,313` authenticates synthetic accounts, matches the property, workflow and permitted payload checksum, provisions or reopens custody, and dispatches requests. Caller-supplied execution controls are forbidden. |
| Interpretation and planning | `orchestration/interpreter.py::interpret`, `planning_rules.py:34`, `offline.py:30,122,202` construct an inventory and bounded plan. `integration.py:110–145` additionally checks for exactly one technical task and validates the crawl for this objective. |
| Execution | `orchestration/offline.py:299–481` uses the existing graph, reservations, receipts and approved local reads. `adapters.py:107,427,462` validates the dataset and typed native output of `technical_audit/engine.py::TechnicalAuditEngine.analyze`. |
| Custody | `orchestration/evidence.py:123,182,251,341` resolves the vault, validates links, loads dependencies and registers artifacts. `verification_ledger.py:42,135–168` checks actor, lock, scope, deadline, plan, unsettled operations and registered inputs. |
| Analysis | `orchestration/investigation.py:108–458` joins the final response, redirect sources, policy for the same origin and canonical observations. Reuses `crawler/robots.py:60`, `crawler/service.py:1186,1204`, `technical_audit/indexability.py:20,48,103` and the canonical resolver in `technical_audit/engine.py:1240`. No live fetch path is invoked. |
| Qualification | `investigation.py:459,482,688` creates manual reviews, tests response and target assertions against raw records and the native extraction, and checks dependencies and priority. Existing `action_review.py` dispositions for native recommendation actions are unchanged. These investigation reviews confer no implementation permission. |
| Durable decision | `orchestration/verification_ledger.py:88–102,195–248` versions the contract, records coverage and includes the typed report in the existing decision digest. `integration.py::delivery` recomputes the decision before releasing `interface.py:193 Reply.investigation`. The normal result read is the delivery path. |

## Gaps and limits

This is an offline specialist extension within verification. It adds no public route, production identity or general-purpose natural-language guarantee. The interpretation must match the documented phrase after case folding and trimming. Unsupported variants do not earn this specialist result. A trusted synthetic permit remains mandatory. Existing advice about the minimum crawl is generic and may underdescribe the richer evidence required for full coverage.

The native technical artifact supplies a registered, source-bound audit. Detailed joins use the source directly because a summary does not contain every response or policy. Verification uses independent predicates for selected claims and recomputes the delivered decision. Parsing, some policy logic and the process are shared. This cannot detect every systematic parser error. The ledger stores a composite coverage dimension, with individual details inside the report. No additional migration or capability registration was needed.

The report is restricted to the offline custody boundary. URLs and evidence references can be sensitive. Do not distribute raw reports or allow untrusted rendering. The supplied evidence is synthetic. This implementation does not authorize loading customer data.
