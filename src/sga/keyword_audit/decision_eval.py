"""Offline evaluation. Reference labels are read only after prediction."""

import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import httpx

from sga.config import Settings
from sga.crawler.service import FetchedPage, WebsiteCrawler
from sga.keyword_audit.decisions import READY, evaluate
from sga.keyword_audit.onpage import audit_pages


def fixture_page(path, title, copy, action, structure="healthy", *, extra=""):
    url = f"https://guavatrees.com/{path}/"
    element = f"<title>{title}</title>"
    head = element * {"duplicate title": 2, "missing title": 0}.get(structure, 1)
    html = f'<html><head>{head}<link rel="canonical" href="{url}"><meta name="description" content="{copy}"></head><body><nav>Buy now</nav><main><h1>{title}</h1><p>{copy}</p><button>{action}</button>{extra}</main></body></html>'
    return WebsiteCrawler(Settings(_env_file=None))._extract(
        FetchedPage(url, url, 200, httpx.Headers(), html.encode(), [])
    )[0]


def grade(cases):
    labels = sorted(
        {v for expected, actual in cases for v in [expected, actual]} - {"unknown"}
    )

    def rates(label):
        tp = sum(a == b == label for a, b in cases)
        fp = sum(a != label and b == label for a, b in cases)
        fn = sum(a == label and b != label for a, b in cases)
        return {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
        }

    metrics = {k: rates(k) for k in labels}
    sums = Counter()
    for counts in metrics.values():
        sums.update({k: counts[k] for k in ("tp", "fp", "fn")})
    return {
        "n": len(cases),
        "accuracy": sum(x == y for x, y in cases) / len(cases),
        "abstention": sum(y == "unknown" for _, y in cases) / len(cases),
        "labels": metrics,
        "micro": {
            **sums,
            "precision": sums["tp"] / max(1, sums["tp"] + sums["fp"]),
            "recall": sums["tp"] / max(1, sums["tp"] + sums["fn"]),
        },
    }


def benchmark(path: Path):
    rows = []
    for industry, slug, title, body, cta, label, state in json.loads(path.read_text()):
        page = fixture_page(slug, title, body, cta, state)
        crawl = SimpleNamespace(pages=[page])
        plan = {"records": [], "onpage": audit_pages([page], [], {})}
        result = evaluate(crawl, plan, {})
        pred = result["profiles"][str(page.final_url)]["intent"]
        ready = any(x["category"] == READY for x in result["actions"])
        rows.append(
            {
                "industry": industry,
                "title": title,
                "expected": label,
                "predicted": pred,
                "defect": state != "healthy",
                "ready": ready,
            }
        )
    return {
        "origin": "Developer-authored synthetic examples, not independent human labels",
        "intent": grade([(r["expected"], r["predicted"]) for r in rows]),
        "defect": grade([(str(r["defect"]), str(r["ready"])) for r in rows]),
        "cases": rows,
    }
