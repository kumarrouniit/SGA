# SGA-SEO-V1-P4-GATE-001 — Offline Validation Readiness Package

**Draft for review. The operating protocol is not frozen.** The five acceptance thresholds remain predeclared. No real evidence intake, production activity or BRIDGE-001 work is authorized.

The [v0.2 scoring rubric](SGA_P4_Complete_Scoring_Rubric_v0.2_DRAFT.md) and [unsigned approval sheet](SGA_P4_Owner_Approval_v0.2_DRAFT.md) are the current review candidates. See the [change log](SGA_P4_v0.2_Change_Log.md) and [draft manifest](MANIFEST_DRAFT.json). The earlier protocol and checklist below describe the preparation baseline at `1d6751c`. Their status fields are historical. This PR requires independent review and green CQA even where the earlier checklist says otherwise.

Keep item-level inventories, decision registers, internal handoffs and completed approvals in restricted custody. Do not add answers, identities or real captures here.

## Preparation materials

- `01_intake_and_reviewers.md`: authorization, source rights, data handling and reviewer qualification.
- `02_draft_evaluation_protocol.md`: proposed complete protocol; numerical thresholds adopted, operational protocol awaiting owner approval.
- `06_offline_readiness_checklist.csv`: gates, accountable approver, evidence and current disposition.
- `07_p3_compatibility_and_gaps.md`: explicit P3 helper mapping, limits and eight-capability test coverage.
- `08_custody_and_population_plan.md`: data minimization, split isolation and test-inventory plan.

## Synthetic verification

The Python script verifies a constrained sample of P3 intake/freeze/screen guards; it **cannot validate the full human review process**, input authorization, data protection, semantic deduplication or eight-capability accuracy. It creates no files in SGA; runs against existing `tests/p3_evaluation.py` in a supplied local repo directory.

Run only from a trusted, reviewed SGA checkout. The command dynamically imports and executes Python from the supplied checkout. It generates a synthetic `.invalid` case. Phase 3 `intake()` indirectly reads historical fixtures through `history()` for overlap screening. This collects no new real-world evidence.

Use independently controlled, de-identified reviewer packets limited to approved evidence for the assigned cases. Never distribute the checkout, historical fixtures, prediction outputs, answer keys or restricted records in those packets. Manage second-round output review separately under controlled access.

```bash
python -B scripts/verification/offline_p3_preflight.py "$PWD"
```

Do not run against real sites or real captures. Before accepting any real property evidence, obtain owner approval on the final protocol and exact item-level confidentiality decisions, signed authorization/data-handling records, and qualified independent human reviewers. No T3 claims before blinded validation.
