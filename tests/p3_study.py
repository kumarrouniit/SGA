"""Evidence-only evaluation runner. No score or reference arguments."""

import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

from test_investigation import NOW, ROOT, SCOPE, a, capture, hop, page

from sga.crawler.schemas import CrawlFailure, CrawlResponse, PageFetchAttempt
from sga.orchestration import investigation as inv


def run_case(case):
    host = case["host"]
    if not host.endswith(".invalid"):
        raise ValueError("synthetic lane only")
    base = "https://" + host
    pages = []
    for record in case["pages"]:
        redirects = record.get("redirects", [])
        p = page(
            record["url"],
            canonicals=record["canonical"],
            status=record.get("status", 200),
            robots=record.get("meta", []),
            requested_url=base + redirects[0][0] if redirects else None,
            redirects=[hop(base + s, base + d, code) for s, code, d in redirects],
        )
        p.fetched_at = NOW - timedelta(days=record.get("age", 1))
        p.indexability_declarations_complete = record.get("complete", True)
        p.x_robots_tags = record.get("headers", [])
        p.canonical_link_headers = record.get("link", [])
        pages.append(p)
    crawl = capture(*pages, policy=None)
    for record in case["policies"]:
        r = capture(policy=record["text"]).robots_evidence[0]
        r.captured_at = NOW - timedelta(days=record.get("age", 0))
        crawl.robots_evidence.append(r)
    if case.get("incomplete"):
        crawl.site_discovery_complete = True
        crawl.site_discovery_urls = [p.final_url for p in pages]
    if f := case.get("failure"):
        crawl.failures = [
            CrawlFailure(url=base + f["url"], code=f["code"], message="fixture")
        ]
        crawl.page_attempts = [
            PageFetchAttempt(
                url=base + f["url"],
                retry_count=0,
                exception_type="ReadTimeout",
                last_completed_stage=f["stage"],
            )
        ]
    crawl = CrawlResponse.model_validate_json(
        crawl.model_dump_json().replace(ROOT, base + "/")
    )
    scope = SCOPE.model_copy(
        update={"hosts": (host,), "property": uuid5(NAMESPACE_URL, base)}
    )
    ctx = SimpleNamespace(
        scope=scope, workflow_id=uuid5(NAMESPACE_URL, base + "/study/v1")
    )
    native = a.analyze("technical", a.Dataset(crawl=crawl), {})
    # Component study digests are content hashes, never workflow receipts.
    src = SimpleNamespace(
        observed=NOW, digest=sha256(crawl.model_dump_json().encode()).hexdigest()
    )
    obj = SimpleNamespace(
        checksum=sha256(json.dumps(native, sort_keys=True).encode()).hexdigest()
    )
    doc = inv.investigate(SimpleNamespace(ctx=ctx), src, crawl, (obj, native), NOW)
    return {
        "id": case["id"],
        "component_only": True,
        "source_sha256": src.digest,
        "scope": host,
        **doc.model_dump(mode="json", exclude={"markdown", "investigation"}),
    }


def predict(raw):
    return [run_case(case) for case in json.loads(raw)]


if __name__ == "__main__":
    raw = Path("blind-evidence.json").read_bytes()
    if (
        sha256(raw).hexdigest()
        != "d6bb1d7839418ad8f9f9af108655287b65a8a0374566c05effafeeb0fa2ad562"
    ):
        raise ValueError("evidence freeze mismatch")
    with Path("../results/predictions.json").open("x") as out:
        json.dump(predict(raw), out, sort_keys=True, indent=2)
