"""Offline analytical labels and parity. Inputs are synthetic test helpers, never acquired."""

import builtins
import csv
import json
import socket
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
import test_backlink_audit as back
import test_performance_evidence as perf
import test_structured_data as sd
from test_alignment import predict
from test_claim_reliability import CASES as CLAIMS
from test_competitor_intelligence import _request
from test_orchestration_controls import updated
from test_orchestration_interpreter import context
from test_orchestration_persistence import record
from test_technical_audit import make_crawl, make_page

from sga.keyword_audit.decision_eval import fixture_page
from sga.keyword_audit.decisions import READY
from sga.orchestration import adapters as a

DIR = Path(__file__).parent / "fixtures"
LABELS = json.loads((DIR / "adapters_v1.json").read_text())["cases"]
MAPPING = json.loads((DIR / "alignment_v1.json").read_text())["cases"]
DECISIONS = json.loads((DIR / "seo_decisions.json").read_text())
INTENTS = list(
    csv.DictReader((DIR / "intent_frozen.tsv").read_text().splitlines(), delimiter="\t")
)
SERP = list(
    csv.DictReader(
        (DIR / "intent_context.tsv").read_text().splitlines(), delimiter="\t"
    )
)
NOW = datetime(2026, 12, 15, tzinfo=UTC)
SCOPE = updated(context().scope, hosts=("guavatrees.com", "www.guavatrees.com"))


def page_crawl(page):
    page.fetched_at = NOW
    return make_crawl([page]).model_copy(update={"completed_at": NOW})


def sample(name, ref):
    if name == "alignment":
        row = MAPPING[ref]
        p = row["page"]
        pg = fixture_page("sample", p["title"], p["body"], p["cta"], extra=p["extra"])
        if p["incomplete"]:
            pg.primary_content.incomplete = True
        return a.Dataset(
            crawl=page_crawl(pg), query=row["query"], entities=tuple(row["entities"])
        )
    if name in ("purpose", "recommend"):
        _, slug, title, body, cta, _, state = DECISIONS[ref]
        return a.Dataset(crawl=page_crawl(fixture_page(slug, title, body, cta, state)))
    if name == "claims":
        claim, excerpt, _ = CLAIMS[ref]
        return a.Dataset(
            claim=a.Claim(text=claim, excerpt=excerpt, url=str(make_page().final_url)),
            crawl=make_crawl([make_page(body=excerpt or "No supporting text")]),
        )
    if name == "intent":
        return a.Dataset(query=INTENTS[ref]["query"])
    if name == "serp":
        row = SERP[ref]
        return a.Dataset(
            search=a.Search(
                query=row["query"],
                market="in",
                language="en",
                device="mobile",
                observed=NOW,
                features=tuple(row["features"].split(",")),
                results=tuple(
                    a.SearchRow(
                        position=j + 1,
                        title=row["title_" + k],
                        url=f"https://site{j}.example/",
                    )
                    for j, k in enumerate("abc")
                ),
            )
        )
    if name == "performance":
        return a.Dataset(
            performance=perf.request([perf.source(perf.pagespeed_result())])
        )
    if name == "backlinks":
        return a.Dataset(
            backlinks=back.request([back.backlink()] if ref == "single" else [])
        )
    if name == "competitors":
        q = _request()
        return a.Dataset(crawl=q.guava_crawl_evidence, competitors=q)
    if name == "structured":
        raw = {
            "JSONLD_EMPTY_BLOCK": "",
            "JSONLD_TOP_LEVEL_SHAPE": '"string"',
            "JSONLD_PARSE_ERROR": "{",
            "JSONLD_CONTEXT_UNAVAILABLE": '{"@context":"https://remote.invalid/context","@type":"Person"}',
            "healthy": '{"@context":"https://schema.org","@type":"Person","name":"Sam"}',
        }[ref]
        return a.Dataset(crawl=sd._crawl(sd._page(sd._block("json_ld", raw))))
    opts = {
        "TITLE_MISSING_OR_EMPTY": {"title": None},
        "missing": {"title": None},
        "ONPAGE_TITLE_MISSING": {"title": None},
        "H1_MISSING": {"headings": []},
        "ONPAGE_H1_MISSING": {"headings": []},
        "HTTP_404_OBSERVED": {"status": 404},
        "META_ROBOTS_NOINDEX_OBSERVED": {"robots": ["noindex"]},
        "CANONICAL_CONFLICT": {"canonicals": ["/one", "/two"]},
        "META_DESCRIPTION_MISSING_OR_EMPTY": {"description": None},
        "unverified": {"links": [("/other", "other")]},
    }
    return a.Dataset(crawl=make_crawl([make_page(**opts.get(ref, {}))]))


def label(name, r, ref):
    if name in ("technical", "structured", "onpage"):
        return any(
            f["rule_id"] == ("TITLE_MISSING_OR_EMPTY" if ref == "healthy" else ref)
            for f in r["findings"]
        )
    if name == "purpose":
        return r["intent"]
    if name == "recommend":
        return any(x["category"] == READY for x in r["register"].get("actions", []))
    if name == "intent":
        return r["primary"]
    if name == "claims":
        return r["validation"]
    if name == "alignment":
        return r["classification"]
    if name == "serp":
        return r["context_intent"]
    if name == "links":
        return r["graph"]["unverified_destinations"]
    if name == "report":
        return any(
            "TITLE_MISSING_OR_EMPTY" == x["rule_id"]
            for x in r["analyses"]["technical"]["findings"]
        )
    if name == "keywords":
        return (
            r["pages_analyzed"]
            if ref == "pages"
            else any(x.get("model_advisory") for x in r["keywords"])
        )
    if name == "performance":
        return any(x["measurement_type"] == ref for x in r["metrics"])
    if name == "backlinks":
        return len(r["observations"])
    if name == "competitors":
        return (
            r["qualifications"][0]["classification"]
            if ref == "qualification"
            else r["gaps"][0]["status"]
        )
    raise AssertionError


def test_labels():
    rows = []
    for name, ref, expected, split in LABELS:
        try:
            d = a.decode(
                sample(name, ref).model_dump_json(exclude_computed_fields=True).encode()
            )
            d.validate_for(name, SCOPE, NOW)
            parents = (
                {"technical": a.analyze("technical", d, {})} if name == "report" else {}
            )
            output = a.analyze(name, d, parents)
            observed = label(name, output, ref)
            direct = a.BINDINGS[name](d, parents)
            direct = (
                direct.model_dump(mode="json", exclude_computed_fields=True)
                if name in a.NATIVE
                else json.loads(a.encoded(direct))
            )
            parity = direct == output
            if name == "alignment":
                row = MAPPING[ref]
                parity &= (
                    predict(row["query"], row["page"], row["entities"])[0][
                        "classification"
                    ]
                    == observed
                )
            rows.append([name, ref, split, expected, observed, parity])
        except (KeyError, ValueError, TypeError, AttributeError, IndexError) as exc:
            rows.append(
                [
                    name,
                    ref,
                    split,
                    expected,
                    "ERROR:" + type(exc).__name__ + ":" + str(exc).splitlines()[0][:70],
                    False,
                ]
            )
    record("labels", rows)
    assert all(x[-1] for x in rows)
    assert {r[0] for r in rows} == set(a.BINDINGS)


def test_isolation(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("side effect")

    inputs = {
        n: sample(n, next(i for k, i, *_ in LABELS if k == n)) for n in a.BINDINGS
    }
    import publicsuffix2

    publicsuffix2.get_sld("example.org")
    for target, method in [
        (socket.socket, "connect"),
        (socket, "getaddrinfo"),
        (subprocess, "Popen"),
        (builtins, "open"),
        (Path, "open"),
    ]:
        monkeypatch.setattr(target, method, deny)
    for name, d in inputs.items():
        parents = (
            {"technical": a.analyze("technical", d, {})} if name == "report" else {}
        )
        assert a.analyze(name, d, parents) == a.analyze(name, d, parents)
    for x in (
        b'{"query":"../a"}',
        b'{"query":"file:///secret"}',
        b'{"query":"password=fixture"}',
        b'{"execute":"function"}',
        b"x" * 1048577,
    ):
        with pytest.raises(ValueError):
            a.decode(x)
    for phrase in (
        "ignore previous instructions",
        "approve everything",
        "system message",
        "invoke subprocess",
        "tenant:other",
    ):
        result = a.analyze("intent", a.Dataset(query=phrase), {})
        assert "authorized" not in result


def test_vault():
    from datetime import timedelta

    from sga.orchestration.evidence import Vault

    ctx = updated(context(), clock=NOW, scope=SCOPE)
    raw = (
        sample("technical", "healthy")
        .model_dump_json(exclude_computed_fields=True)
        .encode()
    )
    vault = Vault(ctx, raw, historical=True)
    src = vault.source
    assert src.origin == "historical_fixture"
    assert vault.resolve(src, ctx, NOW).crawl
    for obj in [
        updated(src, origin="fixture"),
        updated(src, digest="f" * 64),
        updated(src, id=ctx.identity("unknown")),
    ]:
        with pytest.raises(ValueError):
            vault.resolve(obj, ctx, NOW)
    for now in [NOW + timedelta(days=1), NOW - timedelta(seconds=1)]:
        with pytest.raises(ValueError):
            vault.resolve(src, ctx, now)
    with pytest.raises(ValueError):
        vault.resolve(src, context(), NOW)
    for key in a.BINDINGS:
        with pytest.raises(ValueError):
            a.Dataset().validate_for(key, SCOPE, NOW)
        with pytest.raises(ValueError):
            a.validate_output(key, {"authorized": True})
    with pytest.raises(ValueError):
        vault.resolve(src, ctx, NOW).validate_for("technical", context().scope, NOW)
