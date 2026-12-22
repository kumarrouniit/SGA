# CAL-001 | Synthetic calibration and sample design

Draft engineering evidence only. No protocol freeze, independent validation, real property evidence or permission for production. Base revision `5eab046fbab29837a5c81e502bb5d2822e98c30b`. The two original runs matched byte for byte. Reproduce from the repository root in the locked Python 3.12 environment.

```sh
PYTHONPATH=src python -B tests/p4_calibration.py | shasum -a 256
PYTHONPATH=src python -B -m pytest -q --tb=short --noconftest -p no:cacheprovider tests/test_p4_calibration.py
```

CAL-002 JSON SHA-256 is `d7f3bc5d560b60d176b881fd49db1dd0e912865253bfe73038193d503f91cb16`. The earlier CAL-001 output at dd802d2 had SHA-256 `8367a289128b95dfb8a1d4e0a74f6455a0766933b57c5ee5506ac3e892b93481`. The generator emits the full input register, synthetic reference comparisons, judgments, reliability counts, priority examples and 12 design scenarios. Hash stdout without editing line endings. Keep regression and study outputs separate.

## Population and contamination register

| Synthetic split | Site families | Evidence digest (P3 canonical JSON) |
|---|---|---|
| Development | mill, kiln, forge, reed, loom, moss | 4f4d70046df2a7b8cd7359ae300cd5e758c0f6fccdd86fb53fcab01ecb99bf6a |
| Calibration | sail, glaze, rivet, flute, orchard, quartz | ac27b559c258eaa457908544bc621c97da7066c97b8497baaf9e43790cdf6f21 |

Each family has one .invalid origin, a page and two queries. Three judgments share that page. Keep all five units together. Before loading the hand-written reference function or predicting, reject repeated families, normalized queries and technical scenarios (status, policy with family path substituted, sorted directives). P3 screen additionally checks IDs, hosts, normalized subjects, page and scenario signatures. Calibration history digest must equal the development evidence digest. No collisions in these inputs. This does not establish semantic independence or separation from earlier studies. Intent categories and page templates recur.

**Custody incident.** An exploratory synthetic smoke run imported the P3 runner. Its test dependency loaded and parsed a historical investigation holdout fixture at module import. No answers were manually examined or used to construct labels, fit the proxy or score this study. Retrospective isolation cannot be proved. Both populations are permanently ineligible for independent holdout use. Require a new independently controlled population and separate authorized screening before any future evaluation.

The study imports only P3 digest and screen helpers, avoids history, intake and the P3 runner, and invokes observations and interpret directly. The CLI audit hook blocks Python socket events, subprocess launches and known holdout, blind evidence, reference and prediction filename patterns during study execution. This is a guard, not a sandbox. Use a trusted checkout. Full CQA runs historical tests separately. Their fixtures and results are never calibration inputs.

## Synthetic component measurements

A decisive judgment is a substantive response, independent of correctness. Unknown access or intent and insufficient indexability are abstentions. Count an abstention as justified only where the synthetic reference withholds judgment. A conflicting declaration is a substantive classification. An absent finding is missing. Effective coverage is (decisive + justified) / eligible. Decisive coverage is decisive / eligible. Counts below are eligible, decisive, justified, incorrect abstention and missing, respectively.

| Capability and exact scope | Development | Calibration |
|---|---|---|
| Technical investigation, HTTP response transcription only | 6,6,0,0,0 | 6,6,0,0,0 |
| Robots/redirects/HTTP, policy access only | 6,5,1,0,0 | 6,6,0,0,0 |
| Indexability/canonicals, indexability state only | 6,4,2,0,0 | 6,5,1,0,0 |
| Keyword intelligence, primary intent only | 12,9,3,0,0 | 12,8,2,2,0 |
| Evidence-backed recommendations | Unmeasured | Unmeasured |
| Business priorities | Arithmetic illustration only | Unmeasured |
| Professional reporting | Unmeasured | Unmeasured |
| Main Orchestrator integration | Unmeasured | Unmeasured |
| Total units | 30,24,6,0,0 | 30,25,3,2,0 |

Development effective and decisive coverage were 30/30 and 24/30. Calibration reached 28/30 and 25/30. The two incorrect abstentions were a local query in glaze and an informational query in rivet. Keyword effective coverage fell to 10/12. All decisive answers matched the authored references (24/24 and 25/25). Simple status copying and correlated judgments make these poor estimates of professional accuracy. No T3 evidence.

## Confidence limitations

No native probabilities were available for any of the 30 units in either split. Native ECE and Brier are undefined. No numerical probabilities are assigned to ordinal labels. The separate keyword diagnostic fits empirical correctness frequencies on decisive development labels only and applies that fixed lookup to calibration.

| Intent band | Development correct / decisive | Calibration correct / decisive | Development frequency used |
|---|---|---|---|
| Low | 2/2 | 1/1 | 1 |
| Medium | 7/7 | 7/7 | 1 |
| Insufficient | 3 abstentions | 4 abstentions | N/A |
| Unbanded | 0 | 0 | N/A |

Empty or unseen bands receive no estimate. Abstentions have no forecast of appropriate withholding. For scored rows only, ECE sums band absolute gaps weighted by scored count. Brier averages squared forecast errors per scored row. Both proxy scores were zero on 8/12 calibration queries. Both incorrect abstentions were omitted. The proxy collapses two bands to one value, provides no discrimination and cannot justify reliability or a release threshold. Never deploy it as a confidence map.

## Illustrative business priorities

Six separate arithmetic fixtures, no SGA rankings or professional judgments. Lock context sufficiency before viewing rankings. Score each distinct action once at an acceptable rank among the first min(5, eligible actions). Complete 5/5, duplicate 4/5, missing 3/5, preregistered tie 3/3. Incomplete context excludes one property and two potential slots. The zero-action property contributes no slots and correctly receives no action. CAL-002 corrects CAL-R02 by tracking unknown eligibility separately.

- A null reference (`groups=None`) explicitly means unknown eligibility. An empty reference without affirmative context also produces `priority_unscorable_eligibility`. These properties remain in the coverage denominator, with null k and credit, no assumed slot count and no false-positive penalty.
- An empty reference with confirmed context means `no_action`, with k zero. Only this state permits no-action false positives. Empty tie groups are invalid.
- Known actions without ranking context produce `priority_unscorable_context`. Report those excluded properties and known potential slots separately from unknown eligibility. Neither unscorable state contributes primary slots or credit.

The six original examples remain unchanged. The sole JSON addition is `unknown_eligibility` equal to zero in the illustrative priority summary. Regression cases exercise unknown eligibility separately. In a four-property test, one ranked case contributes 1/2 slots and coverage is 1/4. The confirmed zero case alone incurs one false positive. The known unrankable case excludes two slots. The unknown case has no determinable slot count.

This helper trusts supplied reference and context flags. It cannot establish reference validity, reviewer independence or safety. Require independent pre-ranking adjudication before operational use.

Total 15/18 slots and 4/6 rankable properties. Both excluded and zero-action properties remain in coverage. Score unsupported recommendations, factual assertions, false positives and harm independently, even outside the rank denominator. No coverage minimum follows from this example.

## Illustrative holdout designs

Assume independent site families, one property per family and five equal-weight units per property for each gate separately. Within-property intraclass correlation rho gives design effect 1 + 4 rho and effective count 5 times families divided by that effect. Assumptions are hypothetical. Percent ranges are two-sided 95% Wilson planning intervals at the specified gate rates. Endpoint columns give one-sided 95% lower provenance and upper harm limits under perfect observed provenance and zero observed harm, using 0.05 raised to 1/effective count and its complement.

| Families | rho | Effective | Provenance 100% lower | Accuracy 95% | Recommendations 90% | Priority 85% | Harm 0 upper |
|---:|---:|---:|---:|---|---|---|---:|
|20|0|100|97.049|88.82–97.85|82.56–94.48|76.72–90.69|2.951|
|20|0.25|50|94.184|85.14–98.44|78.64–95.65|72.64–92.36|5.816|
|60|0.25|150|98.023|90.25–97.50|84.16–93.85|78.42–89.84|1.977|
|60|0.50|100|97.049|88.82–97.85|82.56–94.48|76.72–90.69|2.951|
|200|0.25|500|99.403|92.72–96.59|87.06–92.33|81.60–87.86|0.597|

Effective-count substitution is approximate for correlated observations. Zero families with any harm among 60 independent families gives a separate exact binomial upper bound of 4.87% for affected families. No finite sample proves zero future risk. Any observed harmful recommendation still fails. Use actual eligible counts per gate, account for unequal clusters and missing context, and resample whole independent families for operational intervals. No power guarantee or validated sample size follows from these scenarios.

## Owner decision register | All pending

| Decision | Required evidence before approval |
|---|---|
| B01–02 effective and decisive floors, incorrect abstention tolerance | Broader development families and capability-specific uncertainty. Six per split cannot support thresholds |
| B03–05 independent family count, strata, rankable count and proportion, interval rule | Pilot cluster sizes, correlations, target precision and eligible yield. Both rankable minima required before acceptance |
| B06 confidence gates | Defined forecast event, independent calibration evidence and missingness limits |
| B07 unresolved ratings | Independent adjudication policy and coverage accounting |
| B08 companion scoring | Reviewed scorer revision and complete eight-capability references |
| Custody and authorization | New segregated holdout, independent reviewers, confidentiality decisions, property rights and handling approval |

No numerical defaults proposed. Preserve all five governing gates. Independent review of this study does not authorize a freeze, collection, deployment or BRIDGE-001.
