import copy
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from sga.automatic_audit import research_with_recovery
from sga.automatic_sources import SourceUnavailable
from sga.check_retries import SavedChecksRetry, retry_saved_checks
from sga.keyword_research_v2.saved_report import research_source_batches
from sga.local_performance import LighthouseTransientError, lighthouse_input


@pytest.mark.asyncio
async def test_automatic_performance_retains_failed_attempts_without_a_score(
    monkeypatch, tmp_path
):
    import sga.local_performance as local
    from sga import automatic_audit

    raw_error = '{"runtimeError":{"code":"NO_FCP","message":"No first paint"}}'
    cli = tmp_path / "lighthouse.py"
    cli.write_text(
        f"""import os, sys
from pathlib import Path
output = next(x.split("=", 1)[1] for x in sys.argv if x.startswith("--output-path="))
Path(output).write_text({raw_error!r})
Path(os.environ["CHROME_LOG_FILE"]).write_text("Chrome diagnostic\\n")
print("Lighthouse stdout")
print("Lighthouse stderr", file=sys.stderr)
sys.exit(1)
"""
    )
    settings = SimpleNamespace(
        lighthouse_node=Path(sys.executable),
        lighthouse_cli=cli,
        lighthouse_chrome=Path(sys.executable),
        lighthouse_diagnostics_root=tmp_path / "retained",
    )
    run_id = uuid4()
    request = SimpleNamespace(
        state=SimpleNamespace(audit_run_id=run_id),
        app=SimpleNamespace(state=SimpleNamespace(settings=settings)),
    )
    base = SimpleNamespace(model_dump=lambda **_: {"status": "completed"})
    payload = SimpleNamespace(
        crawl_request=SimpleNamespace(url="https://playtambola.live/", full_site=False)
    )

    async def resolve(host):
        return ["8.8.8.8"]

    @asynccontextmanager
    async def proxy():
        yield SimpleNamespace(port=12345)

    async def no_providers(*args):
        pass

    async def unexpected(*args):
        pytest.fail("Failed Lighthouse evidence must not reach a specialist.")

    monkeypatch.setattr(local, "resolve_public_addresses", resolve)
    monkeypatch.setattr(local, "MeasurementProxy", proxy)
    monkeypatch.setattr(automatic_audit, "enrich_providers", no_providers)
    saved = (
        await automatic_audit.enrich_automatic(
            base, payload, request, unexpected, unexpected, unexpected, unexpected
        )
    ).model_dump(mode="json")
    state = saved["source_status"]["performance"]
    assert state["status"] == "unavailable"
    assert "NO_FCP" in state["reason"]
    assert "performance" not in saved
    assert len(state["diagnostics"]) == 2
    for attempt in state["diagnostics"]:
        directory = Path(attempt["directory"])
        assert directory.parent.name == str(run_id)
        assert (directory / "report.json").read_text() == raw_error
        assert (directory / "chrome.log").read_text() == "Chrome diagnostic\n"
        assert (directory / "lighthouse.stdout.log").read_text() == "Lighthouse stdout\n"
        assert (directory / "lighthouse.stderr.log").read_text() == "Lighthouse stderr\n"


@pytest.mark.parametrize("manifest_is_present", [False, True])
def test_missing_specialist_batch_does_not_shift_research_evidence(manifest_is_present):
    first = {"requested_url": "https://example.com/first"}
    second = {"requested_url": "https://example.com/second"}
    third = {"requested_url": "https://example.com/third"}
    report = {
        "keywords": {"batches": [second, third]},
        "content": {"batches": [first, third]},
        "failures": [
            {"module": "keywords", "batch_index": 1},
            {"module": "content", "batch_index": 2},
        ],
    }
    if manifest_is_present:
        report["coverage"] = {
            "modules": {
                "keywords": {"successful_batch_indices": [2, 3]},
                "content": {"successful_batch_indices": [1, 3]},
            }
        }
    assert list(research_source_batches(report)) == [
        (2, second, None),
        (3, third, third),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,attempts",
    [(503, 2), (504, 2), (500, 2), (409, 2), (413, 1), (422, 1), (403, 1), (401, 1)],
)
async def test_research_recovery_is_bounded_and_never_retries_denial_or_bad_input(
    status, attempts
):
    calls = []

    async def failing(payload, request):
        calls.append(payload)
        raise HTTPException(status, "unavailable")

    source = SimpleNamespace(contract=lambda: "validated")
    with pytest.raises(HTTPException):
        await research_with_recovery(source, None, failing)
    assert len(calls) == attempts


@pytest.mark.asyncio
async def test_lighthouse_recovery_uses_fresh_proxy_and_keeps_common_deadline(
    monkeypatch, tmp_path
):
    import sga.local_performance as module

    calls = []

    class Proxy:
        async def __aenter__(self):
            calls.append(self)
            return self

        async def __aexit__(self, *args):
            pass

    async def resolve(host):
        return ["8.8.8.8"]

    async def measure(*args):
        if len(calls) == 1:
            raise LighthouseTransientError("NO_FCP")
        return "real-measurement"

    monkeypatch.setattr(module, "MeasurementProxy", Proxy)
    monkeypatch.setattr(module, "resolve_public_addresses", resolve)
    monkeypatch.setattr(module, "_measure", measure)
    executable = tmp_path / "executable"
    executable.touch()
    settings = SimpleNamespace(
        lighthouse_node=executable,
        lighthouse_cli=executable,
        lighthouse_chrome=executable,
    )
    assert (
        await lighthouse_input("https://guavatrees.com/", settings)
        == "real-measurement"
    )
    assert len(calls) == 2 and calls[0] is not calls[1]

    async def permanent(*args):
        raise SourceUnavailable("Final URL rejected")

    monkeypatch.setattr(module, "_measure", permanent)
    calls.clear()
    with pytest.raises(SourceUnavailable):
        await lighthouse_input("https://guavatrees.com/", settings)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_saved_retry_reuses_successes_updates_failed_checks_and_preserves_original(
    monkeypatch,
):
    import sga.check_retries as module
    from sga import api, history

    source_id = str(uuid4())
    child_id = str(uuid4())
    new_id = uuid4()
    property_id = str(uuid4())
    original = {
        "run_id": source_id,
        "property_id": property_id,
        "requested_url": "https://guavatrees.com/",
        "created_at": "2026-11-03T12:00:00+00:00",
        "report": {
            "status": "partial",
            "full_site": True,
            "pages_collected": 20,
            "crawl_failures": 0,
            "coverage": {"stop_reason": "discovery_exhausted"},
            "keywords": {"batches": [{"audit_id": "one"}, {"audit_id": "two"}]},
            "content": {"batches": [{}, {}]},
            "research": {
                "batches": [{"run_id": child_id, "pages_analyzed": 10}],
                "findings": [],
            },
            "source_status": {
                "research": {"status": "partial"},
                "performance": {"status": "unavailable"},
                "backlinks": {"status": "unavailable"},
            },
            "failures": [
                {"module": "research"},
                {"module": "performance"},
                {"module": "backlinks"},
            ],
        },
    }
    before = copy.deepcopy(original)

    async def child(*args):
        return {
            "property_id": property_id,
            "status": "completed",
            "report": {
                "source_run_id": source_id,
                "research": {
                    "foundation": {
                        "source_response": {
                            "existing_audit_summaries": [
                                {"module": "M5", "audit_id": "one"}
                            ]
                        }
                    }
                },
            },
        }

    monkeypatch.setattr(history, "get_run", child)
    seen = []

    def build(run_id, report):
        seen.append(report["keywords"]["audit_id"])
        return SimpleNamespace(
            contract=lambda: SimpleNamespace(
                request=SimpleNamespace(authorized_target_pages=list(range(10)))
            ),
            requested_url="https://guavatrees.com/",
        )

    monkeypatch.setattr(module, "research_from_report", build)

    async def research(*args):
        return SimpleNamespace(
            model_dump=lambda **kw: {"recommendations": []},
            foundation=SimpleNamespace(
                source_response=SimpleNamespace(keyword_topic_candidates=[]),
                page_mappings=[],
            ),
        )

    async def save(*args):
        return str(uuid4())

    async def lighthouse(*args):
        return "measured-evidence"

    async def performance(evidence, request):
        assert evidence == "measured-evidence"
        return SimpleNamespace(
            model_dump=lambda **kw: {"audited_urls": ["https://guavatrees.com/"]}
        )

    monkeypatch.setattr(api, "keyword_research_v23", research)
    monkeypatch.setattr(api, "performance_evidence_audit", performance)
    monkeypatch.setattr(module, "save_research_batch", save)
    monkeypatch.setattr(module, "lighthouse_input", lighthouse)
    request = SimpleNamespace(
        state=SimpleNamespace(audit_run_id=new_id),
        app=SimpleNamespace(
            state=SimpleNamespace(settings=SimpleNamespace(lighthouse_node=True))
        ),
    )
    result = (
        await retry_saved_checks(SavedChecksRetry(original), request)
    ).model_dump()
    assert seen == ["two"]
    assert original == before
    assert result["source_status"]["research"]["completed_batches"] == 2
    assert result["source_status"]["research"]["failed_batches"] == 0
    assert result["retry_context"]["research_reused_batches"] == 1
    assert result["retry_context"]["research_rerun_batches"] == [2]
    assert result["retry_context"]["performance_refreshed"] is True
    assert result["status"] == "partial" and result["failures"] == [
        {"module": "backlinks"}
    ]
    assert result["source_run_id"] == source_id

    async def denied(*args):
        raise HTTPException(404, "not accessible")

    monkeypatch.setattr(history, "get_run", denied)
    with pytest.raises(HTTPException) as error:
        await retry_saved_checks(SavedChecksRetry(original), request)
    assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_provider_retry_preserves_all_other_evidence(monkeypatch):
    import sga.automatic_audit as automatic
    from sga import api

    calls = []
    evidence = object()

    async def crawl(payload, request):
        assert payload.max_pages == 1 and payload.max_depth == 0
        calls.append("homepage")
        return evidence

    async def providers(
        report, states, failures, url, payload, request, *handlers, modules=None
    ):
        assert payload.crawl_evidence is evidence
        assert "competitors" not in report and "backlinks" not in report
        calls.append("providers")
        for module in ("competitors", "backlinks"):
            report[module] = {"fresh": True}
            states[module] = {"status": "completed"}

    monkeypatch.setattr(api, "crawl_website", crawl)
    monkeypatch.setattr(automatic, "enrich_providers", providers)
    original = {
        "status": "partial",
        "full_site": True,
        "coverage": {"stop_reason": "discovery_exhausted"},
        "keywords": {"retained": True},
        "research": {"batches": [{"run_id": "retained"}]},
        "performance": {"retained": True},
        "competitors": {"stale": True},
        "source_status": {"research": {"status": "completed"}},
        "failures": [{"module": "competitors"}],
    }
    snapshot = copy.deepcopy(original)
    saved = {
        "run_id": str(uuid4()),
        "created_at": "2026-11-04T08:00:00Z",
        "requested_url": "https://guavatrees.com/",
        "report": original,
    }
    result = (
        await retry_saved_checks(SavedChecksRetry(saved, providers=True), None)
    ).model_dump()
    assert calls == ["homepage", "providers"]
    assert original == snapshot
    assert result["status"] == "completed"
    for key in ("keywords", "research", "performance", "coverage"):
        assert result[key] == original[key]
    assert result["retry_context"]["providers_refreshed"]
    assert result["source_status"]["research"] == original["source_status"]["research"]


@pytest.mark.asyncio
async def test_failed_provider_retry_never_repeats_completed_backlinks(monkeypatch):
    import sga.automatic_audit as automatic
    from sga import api

    async def crawl(*args):
        return object()

    async def providers(report, states, failures, *args, modules=None):
        assert modules == {"competitors"}
        assert report["backlinks"] == {"observations": ["retained"]}
        states["competitors"] = {"status": "completed"}
        report["competitors"] = {"fresh": True}

    monkeypatch.setattr(api, "crawl_website", crawl)
    monkeypatch.setattr(automatic, "enrich_providers", providers)
    saved = {
        "run_id": str(uuid4()),
        "created_at": "2026-11-04T08:00:00Z",
        "requested_url": "https://guavatrees.com/",
        "report": {
            "status": "partial",
            "source_status": {
                "competitors": {"status": "unavailable"},
                "backlinks": {"status": "completed"},
            },
            "backlinks": {"observations": ["retained"]},
            "failures": [{"module": "competitors"}],
            "retry_context": {"source_audit_created_at": "original-crawl-date"},
        },
    }
    result = (
        await retry_saved_checks(
            SavedChecksRetry(saved, providers=True, failed_only=True), None
        )
    ).model_dump()
    assert result["status"] == "completed"
    assert result["backlinks"] == saved["report"]["backlinks"]
    assert result["retry_context"]["provider_modules_refreshed"] == ["competitors"]
    assert not result["retry_context"]["backlinks_refreshed"]
    assert result["retry_context"]["source_audit_created_at"] == "original-crawl-date"
