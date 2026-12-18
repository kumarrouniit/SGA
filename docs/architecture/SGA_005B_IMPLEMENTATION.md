# SGA-005B • Objective interpretation and bounded planning

Planning only, 15 December 2026. ADR-01 through ADR-04 retained. No startup import, adapters, provider calls, grants, persistence or LangGraph execution. Existing contracts and registry are unchanged. Paths below are relative to src/sga/orchestration.

## Public boundary

```python
from datetime import UTC, datetime
from uuid import UUID
from sga.orchestration.contracts import Scope
from sga.orchestration.planning_models import Context
from sga.orchestration.interpreter import interpret
from sga.orchestration.planner import plan

scope = Scope(tenant=UUID(int=1), property=UUID(int=2), subject=UUID(int=3),
              hosts=("fixture.example",), market="in", language="en")
ctx = Context(workflow_id=UUID(int=4), clock=datetime(2026, 6, 1, tzinfo=UTC), scope=scope)
question = interpret("Why did traffic decline?", ctx)
proposal = plan('Map keyword "boots" to /boots', ctx)
```

The first example asks for an observation interval and baseline. The second proposes supplied query interpretation and page purpose before alignment, with missing inputs explicit. No destination is certified. Callers must supply independently trusted context, never populate it from the objective or a model. Text and evidence are untrusted and may contain sensitive material. Do not log raw requests.

## Interpretation

interpreter.py:34,77,96 resolves dates using the supplied aware clock, validates bounded plain text, normalizes Unicode and whitespace, then records facts with source, field, value and excerpt. Handles quoted keywords, pages, domains, metrics, some named markets and labelled context such as product, service, business model, industry, audience, competitor, goal and report scope. Use semicolon-separated labels. Last N days ends at local midnight excluding today. ISO date ranges include the end date. Ambiguous slash dates prompt clarification. Unsupported time idioms need explicit dates. Trusted tenant and property remain authoritative.

planning_rules.py maps 22 English and limited Hinglish families to existing ObjectiveKind values. These are request categories, independent of searcher intent. Audit, technical, onpage, research, content, structured, internal, backlink, performance, claims, report, recommendation, mapping, intent, competitor, SERP, ranking, traffic, CTR, cannibalization, verification and conversion have explicit recipes. The first family supplies the primary Objective.kind. Interpretation retains all matches and the ordered union of success criteria. Family-specific prerequisite gaps and unsupported components survive. Missing business facts remain unknown. An optional report question need not block planning.

planning_models.py defines Context, InventoryItem, Fact, Question, Interpretation, Need, Conditional, Selection and Proposal. Outcomes separate invalid, unsupported, conflicting, clarification, partial and specified interpretations. A proposal may be valid, partial, blocked by clarification, evidence or resources, or unsupported. authorized is always false. A successful structural check never releases a task.

## Compilation

planner.py:34 resolves reviewed 1.0.0 keys and permits only available local-read specs. Acquisition and database prerequisites remain metadata. Discovery cannot authorize Claude, browsing or paid searches. The incomplete conversion engine is omitted. Only a limited performance assessment is proposed alongside missing funnel data. Rechecks require baseline, intervention and post-change evidence, with technical assessment only. Topic evidence cannot establish intent. Preserve existing nine recommendation outcomes and eight public labels, without generating recommendations here.

One scope and subject set per request. Multiple distinct pages or keywords and incompatible backlink/SERP observation collections require separation. Shared analytical tasks merge requirements within that scope. Audit branches feed recommendation review. Mapping and cannibalization depend on intent and purpose, with keyword analysis also preceding cannibalization assessment. Success edges require verified upstream work. A report input is never assumed to exist because a producer is planned. Inputs are prospective schema-bound handles, not materialized adapter payloads. Missing inputs leave tasks awaiting evidence. Other tasks remain created. No ready dispatch queue exists.

planning_validation.py:7 uses exact scope, subject digest, explicit attested payload digest, complete high/direct quality observations, verification, expiry and a conservative 24-hour age bound. Use the interpretation subject_key when labelling input batches. Historical comparisons need freshly captured period-specific summaries. Match statuses include supplied, missing, incompatible, stale, contradictory and unverified. Explicit contradictions block reuse. No content inspection, truth verification or automatic semantic conflict detection. All cross-workflow evidence reuse requires independent access review later.

planning_validation.py:66,102 checks serial structural cost, task count, depth, revision and transition bounds, deadlines and supplied budget including unresolved usage. Explicit constraints only narrow limits. Local proposals call no providers or models and use no acquisition tokens or spend. External limits stay restrictions, never allocations. A blocked budget can retain candidate metadata without a plan. SGA-005F must validate real identity, permissions, effective constraints, actual provider quotes, capacity and reservations independently. The paid marker is never a quote.

Stable UUID5 IDs bind the workflow namespace and scoped serialized inputs. Plan signature includes objective, registry digest, rules version and sorted needs. Identical context, normalized text, reference time and evidence produce repeatable records. No random IDs or system-clock reads. No tool resolution from text. Future LLM suggestions must re-enter the same untrusted boundary.

## Synthetic evaluation

tests/fixtures/objectives_v1.json contains 140 distinct text/context pairs (139 distinct texts, one market-scope contrast), 81 development and 59 held. tests/fixtures/planning_v1.json covers all 26 SGA-004 scenarios as planning examples only. Labels frozen before implementation. Developer-authored, overlapping templates, no independent professional evaluation. tests/test_orchestration_planner.py:119 compares emitted task IDs, required evidence gaps, dependencies, blocking questions and dispositions. Field matches evaluate the labelled subset only. Negative cases assert no prohibited tasks. Security tests separately exercise scope changes, hostile requests and cold-process import and planning guards.

First scored held results had 58/59 exact family sets. Ambiguous lowercase US pronoun and inflected landing-page matching produced two disposition errors. Corrected rerun is regression evidence. Final family sets 140/140 and 26/26, required task recall 200/201 and 35/36. Zero-task budgets withhold tasks in objective 126 and scenario 19. The scorer counts those as misses even though candidate metadata survives. No extra tasks. Exact required dependencies 55/55 and 13/13. No runtime tests of workflow execution.

Limits include grammar coverage, negation, unlabeled business context, multiple subjects, ambiguous timezone references and unsupported paraphrases. Pattern matching cannot guarantee rejection of every hostile phrase. Only the closed, inert analytical surface is exposed. No natural-language authorization, commercial accuracy claim or autonomous operation.
