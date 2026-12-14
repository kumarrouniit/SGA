# SEO landing evidence

The public crawler writes optional primary content on each page. Legacy records without this field retain their former fields. The strategy joins evidence by exact URL. Neither a protocol variant nor a different host supplies another page's facts.

A section includes a tag and a whitespace-normalized excerpt. Its matching context entry carries the heading path and role. Crawl page indices and section indices are zero-based. The response fingerprint covers the original bytes. A supplemental DOM hash, when present, covers the extracted DOM. The original response body is not archived. Treat captured prices as published wording only. An amount in a heading, link or structured data cannot validate a purchase.

Primary content stores whole logical blocks. The chunk index identifies the source section or action label, heading path and half-open character offsets. Slice the stored string using those offsets. Reassemble all spans before interpreting a claim so a condition at the end cannot be lost. The default target is 2,000 characters per slice. Prefer sentence or word boundaries. One page can use up to 160,000 content characters and 1,200 combined blocks. Configure these with the Settings fields `seo_content_chunk_chars`, `seo_content_max_chars` and `seo_content_max_blocks`. A hard ceiling of 8,192 slices also applies. If an entire block does not fit, the page is marked incomplete. The legacy 20,000-character main text field remains a preview. A missing marker cannot establish perfect rendering. Repeated blocks are candidates when present on at least three pages and 60% of the sample. A five-token shingle Jaccard of 0.8 or higher raises a similarity candidate. Check purpose, language and legal notices before drawing conclusions. Never use this score to redirect a page automatically.

## Optional offline browser

Install the optional renderer in the service environment with the following commands when inline script support is needed.

```sh
uv pip install --python .venv/bin/python playwright==1.66.0
.venv/bin/python -m playwright install chromium --only-shell
```

The fallback runs only after SGA's normal authorized fetch, for HTTP 200 pages identified as possible shells without a detected password form. It uses an isolated sandboxed frame, an offline context and blocked requests. No remote bundle is fetched. It never follows rendered links. It marks the result incomplete even when inline scripts render successfully. Without the optional package or executable, the static capture remains available with a limitation.

## Local checks

```sh
.venv/bin/python -m pytest -q tests/test_landing_evidence.py tests/test_claim_reliability.py
```

The page statement checker compares explicit text on a single public URL. It abstains on incomplete sources and does not generalize from a result description to functionality. Currency changes, conditional terms, conflicting observations and ambiguous subjects need review. The vocabulary is intentionally limited. It is not a multilingual entailment model.
