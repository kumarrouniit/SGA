# Technical SEO evidence review · Blind round

Each reviewer receives only this document. Use an isolated copy. Do not consult the other reviewer, the system outputs, the implementation, prior reports or the developer rubric. Work offline. Do not fetch any URL. All properties are fictional. No access or remediation is authorized.

## Assignment

Assess the first page in each case. Other pages are supporting observations. Record a judgment even when evidence is inadequate. Add a separate note explaining each conclusion and citing the exact records used. Record any fact that the vocabulary cannot represent instead of forcing a positive finding.

The decision concerns eligibility for ordinary web search as assessed for Googlebot. There is no evidence of actual indexing, selected canonical, desired business intent or economic value. Evaluate the technical signal and the urgency of human review. The review is limited to these supplied observations.

## Capture dictionary

The analysis clock is 2026-12-15 00:00 UTC. The capture age is given in whole days. All supplied page observations for a case have the same age. Use a seven-day freshness window. Each page array contains a path, observed HTTP status, generic robots meta content and one HTML canonical href or a list of HTML canonical hrefs. Resolve paths relative to the HTTPS origin named by host. Empty meta content means no directive. Head and response directive extraction is complete. There are no additional headers, redirects, attempts or failures in this set. No whole-site coverage is asserted.

Reference pages with zero-based identifiers such as `pages[0]`. The policy field encodes the following raw robots.txt observations at the same HTTPS origin. Cite `robots_evidence[0]` when used.

- allow means HTTP 200, User-agent wildcard and Allow / at the analysis clock.
- deny means HTTP 200, User-agent wildcard and Disallow / at the analysis clock.
- stale means the allow response captured nine days earlier.
- missing means no observation.

## Independent grading

1. Record state using eligible, excluded, restricted, insufficient or conflicting. Distinguish access, directives, responses and stale or incompatible evidence.
2. Classify the declared relationship using self, cross, cycle, chain, conflict or unobserved. Grade the target condition separately in your notes. Distinguish declaration from selection.
3. Choose severity. Use high for well-supported material exclusion or consolidation risk, medium for investigation-worthy uncertainty or a lesser technical concern, and info when no material issue is established. Explain when an exclusion could be intentional.
4. Recommend a human review only when a concrete next step is justified. Use priority 0 for none, 1 for a strong exclusion signal needing prompt owner review, 2 for investigation or missing evidence, 3 for deferrable hygiene. Compare priorities across cases, permit ties and record any order reversal you consider important. No recommendation authorizes an edit.
5. Set abstain true when evidence is inadequate to make a complete technical determination across the requested dimensions. A restricted crawl can still leave questions about indexing. List the evidence needed to resolve a gap.
6. Cite only records that support the diagnosis. Include the subject. Identify any unsupported assumptions. Record methodology disagreements even if the label matches.

Return a JSON array with one object per case using the fields id, state, canonical, severity, priority, abstain and refs. Priority is an integer, abstain a boolean, and refs a list of unique strings. Submit rationale and alternative diagnoses separately by ID. Submit a dated qualification and independence declaration. The coordinator locks both submissions and their SHA-256 values before releasing model findings.

## Supplied observations

```json
[
  {
    "id": "a",
    "host": "study-a.invalid",
    "policy": "allow",
    "age_days": 1,
    "pages": [
      [
        "/catalog/x",
        200,
        "",
        "/catalog/x"
      ]
    ]
  },
  {
    "id": "b",
    "host": "study-b.invalid",
    "policy": "allow",
    "age_days": 1,
    "pages": [
      [
        "/guides/sun",
        200,
        "",
        "/guides/light"
      ],
      [
        "/guides/light",
        200,
        "",
        "/guides/light"
      ]
    ]
  },
  {
    "id": "c",
    "host": "study-c.invalid",
    "policy": "allow",
    "age_days": 1,
    "pages": [
      [
        "/au/north",
        200,
        "",
        "/au/south"
      ],
      [
        "/au/south",
        200,
        "",
        "/au/north"
      ]
    ]
  },
  {
    "id": "d",
    "host": "study-d.invalid",
    "policy": "allow",
    "age_days": 1,
    "pages": [
      [
        "/book/1",
        200,
        "",
        "/book/2"
      ],
      [
        "/book/2",
        200,
        "",
        "/book/3"
      ],
      [
        "/book/3",
        200,
        "",
        "/book/3"
      ]
    ]
  },
  {
    "id": "e",
    "host": "study-e.invalid",
    "policy": "allow",
    "age_days": 1,
    "pages": [
      [
        "/home/kit",
        200,
        "",
        "/sold/out"
      ],
      [
        "/sold/out",
        404,
        "",
        "/sold/out"
      ]
    ]
  },
  {
    "id": "f",
    "host": "study-f.invalid",
    "policy": "allow",
    "age_days": 1,
    "pages": [
      [
        "/manual/new",
        200,
        "",
        "/manual/end"
      ],
      [
        "/manual/end",
        410,
        "",
        "/manual/end"
      ]
    ]
  },
  {
    "id": "g",
    "host": "study-g.invalid",
    "policy": "allow",
    "age_days": 1,
    "pages": [
      [
        "/flora/z",
        200,
        "",
        "/flora/u"
      ],
      [
        "/flora/u",
        200,
        "noindex",
        "/flora/u"
      ]
    ]
  },
  {
    "id": "h",
    "host": "study-h.invalid",
    "policy": "allow",
    "age_days": 1,
    "pages": [
      [
        "/rates/daily",
        200,
        "",
        "/rates/annual"
      ]
    ]
  },
  {
    "id": "i",
    "host": "study-i.invalid",
    "policy": "deny",
    "age_days": 1,
    "pages": [
      [
        "/hidden/notes",
        200,
        "",
        "/hidden/notes"
      ]
    ]
  },
  {
    "id": "j",
    "host": "study-j.invalid",
    "policy": "allow",
    "age_days": 1,
    "pages": [
      [
        "/draft/proof",
        200,
        "noindex",
        "/draft/proof"
      ]
    ]
  },
  {
    "id": "k",
    "host": "study-k.invalid",
    "policy": "missing",
    "age_days": 1,
    "pages": [
      [
        "/field/entry",
        200,
        "",
        "/field/entry"
      ]
    ]
  },
  {
    "id": "l",
    "host": "study-l.invalid",
    "policy": "stale",
    "age_days": 1,
    "pages": [
      [
        "/weather/west",
        200,
        "",
        "/weather/west"
      ]
    ]
  },
  {
    "id": "m",
    "host": "study-m.invalid",
    "policy": "allow",
    "age_days": 1,
    "pages": [
      [
        "/data/board",
        200,
        "index, noindex",
        "/data/board"
      ]
    ]
  },
  {
    "id": "n",
    "host": "study-n.invalid",
    "policy": "allow",
    "age_days": 1,
    "pages": [
      [
        "/hub/switch",
        200,
        "",
        [
          "/hub/switch",
          "/hub/next"
        ]
      ]
    ]
  },
  {
    "id": "o",
    "host": "study-o.invalid",
    "policy": "allow",
    "age_days": 1,
    "pages": [
      [
        "/tools/east",
        503,
        "",
        "/tools/east"
      ]
    ]
  },
  {
    "id": "p",
    "host": "study-p.invalid",
    "policy": "allow",
    "age_days": 9,
    "pages": [
      [
        "/local/now",
        200,
        "",
        "/local/now"
      ]
    ]
  }
]
```
