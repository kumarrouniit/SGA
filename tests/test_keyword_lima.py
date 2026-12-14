import subprocess
from uuid import uuid4

import pytest
from test_keyword_research_v2 import _m5

from sga.keyword_research_v2.adapter import adapt_keyword_research_v2
from sga.keyword_research_v2.lima_worker import LimaSystemdManager
from sga.keyword_research_v2.saved_report import research_from_report
from sga.keyword_research_v2.topic_intelligence_worker import (
    IsolatedKeywordResearchSupervisor,
    KeywordResearchWorkerError,
)


def manager():
    return LimaSystemdManager(
        "sga-test", "/usr/local/bin/limactl", "/guest/worker/bin/python"
    )


def test_vm_unavailable_fails_closed(monkeypatch):
    def unavailable(*args, **kwargs):
        raise FileNotFoundError()

    monkeypatch.setattr(
        "sga.keyword_research_v2.lima_worker.subprocess.run", unavailable
    )
    with pytest.raises(KeywordResearchWorkerError) as error:
        manager().probe()
    assert error.value.details.code == "resource_enforcement_unavailable"


def test_transport_has_no_host_secrets_or_shell(monkeypatch):
    calls = []
    monkeypatch.setenv("SGA_DATABASE_URL", "test-secret-not-forwarded")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-secret-not-forwarded")

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, b"sga-linux-worker-v1\n", b"")

    monkeypatch.setattr("sga.keyword_research_v2.lima_worker.subprocess.run", run)
    manager().probe()
    command, options = calls[0]
    assert "--preserve-env" not in command
    assert not options.get("shell")
    assert "SGA_DATABASE_URL" not in options["env"]
    assert "ANTHROPIC_API_KEY" not in options["env"]


def test_vm_start_has_oneshot_deadline_and_memory_controls(monkeypatch):
    instance = manager()
    calls = []
    monkeypatch.setattr(instance, "_run", lambda cmd, **kwargs: calls.append(cmd))
    instance.start("sga-test.service", ["/guest/python", "-c", "pass"])
    command = calls[0]
    for setting in (
        "MemoryMax=1G",
        "MemorySwapMax=0",
        "RuntimeMaxSec=30s",
        "TimeoutStartSec=30s",
        "KillMode=control-group",
        "SendSIGKILL=yes",
    ):
        assert "--property=" + setting in command


def test_vm_rejects_missing_oneshot_control(monkeypatch):
    instance = manager()
    monkeypatch.setattr(
        instance,
        "_run",
        lambda *a, **k: b"LoadState=loaded\nTimeoutStartUSec=infinity\n",
    )
    with pytest.raises(KeywordResearchWorkerError) as error:
        instance.show("sga-test.service")
    assert error.value.details.code == "resource_enforcement_unavailable"


def test_backend_explicit_and_instance_validated():
    configured = IsolatedKeywordResearchSupervisor(
        lima_instance="sga-test", lima_python="/guest/python"
    )
    assert isinstance(configured._manager, LimaSystemdManager)
    with pytest.raises(ValueError):
        LimaSystemdManager("bad;name", "/usr/local/bin/limactl", "/guest/python")
    with pytest.raises(ValueError):
        LimaSystemdManager("valid", "relative", "/guest/python")


def test_saved_report_uses_real_registered_sources_and_tracks_lineage():
    source = _m5()
    run_id = uuid4()
    submission = research_from_report(
        run_id, {"keywords": source.model_dump(mode="json")}
    )
    assert submission._source_run_id == run_id
    payload = submission.contract()
    response = adapt_keyword_research_v2(payload.request, m5=payload.m5)
    assert response.keyword_topic_candidates
    assert all(
        item.parent_audit_id == source.audit_id
        for item in payload.request.trusted_source_references
    )
    assert "_source_run_id" not in submission.model_dump()


def test_missing_keyword_report_rejected():
    with pytest.raises(ValueError, match="no keyword evidence"):
        research_from_report(uuid4(), {})


def test_large_abstention_list_is_explicitly_bounded():
    from sga.keyword_research_v2.adapter import _bounded_messages

    messages = [f"message-{index:04d}" for index in range(404)]
    result = _bounded_messages(messages, "abstentions")
    assert len(result) == 100
    assert "305 additional abstentions omitted" in result[-1]
    assert _bounded_messages(messages[:5], "abstentions") == messages[:5]


def test_multi_page_keyword_keeps_only_proven_source_pages():
    from test_keyword_research_v2 import _crawl, _page

    from sga.keyword_research_v2.adapter import _validate_field_provenance_registry

    audit = _m5(_crawl(_page(), _page("https://guavatrees.com/guides/tree-care")))
    submission = research_from_report(
        uuid4(), {"keywords": audit.model_dump(mode="json")}
    )
    envelope = submission.contract()
    result = adapt_keyword_research_v2(envelope.request, m5=envelope.m5)
    multi = next(
        record
        for record in result.evidence_records
        if len(
            {
                part.canonical_page_url
                for part in record.field_provenance
                if part.canonical_page_url
            }
        )
        > 1
    )
    assert multi.canonical_property_url == "https://guavatrees.com/"
    multi.field_provenance[
        0
    ].canonical_page_url = "https://guavatrees.com/unproven-page"
    with pytest.raises(ValueError, match="page conflicts"):
        _validate_field_provenance_registry(result, envelope.request, m5=envelope.m5)
