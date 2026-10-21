import csv
import io
import json
import socket
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import AnyHttpUrl, TypeAdapter, ValidationError

from sga.api import create_app
from sga.backlink_audit.engine import BacklinkIntelligenceEngine, _registrable_domain
from sga.backlink_audit.importer import MAX_IMPORT_BYTES, parse_backlink_import
from sga.backlink_audit.reports import (
    generate_reports_from_import,
    render_backlink_csv,
    render_backlink_strategy,
    write_backlink_reports,
)
from sga.backlink_audit.schemas import (
    AcquisitionMethod,
    BacklinkAuditRequest,
    BacklinkEvidence,
    BacklinkSnapshot,
    CompetitorBacklinkEvidence,
    ConfirmedRemovalEvidence,
    IndependentVerificationEvidence,
    VerificationStatus,
)
from sga.config import Settings
from sga.crawler.service import WebsiteCrawler
from sga.link_audit.schemas import PageTopicMapping

AUDITED = datetime(2026, 10, 14, 12, 0, tzinfo=UTC)
OBSERVED = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)
IMPORTED = datetime(2026, 10, 14, 10, 0, tzinfo=UTC)
PREVIOUS = datetime(2026, 10, 13, 15, 0, tzinfo=UTC)
CURRENT = datetime(2026, 10, 14, 11, 0, tzinfo=UTC)
ENGINE = BacklinkIntelligenceEngine()
HTTP_URL_ADAPTER = TypeAdapter(AnyHttpUrl)


def backlink(
    *,
    source: str = "https://news.publisher.com/story/1",
    destination: str = "https://guavatrees.com/tree-care",
    anchor: str | None = "tree care",
    rel: list[str] | None = None,
    observed: datetime = OBSERVED,
    imported: datetime = IMPORTED,
    provider: str = "provider-a",
    verification_status: VerificationStatus = "provider_reported",
    verification_evidence: IndependentVerificationEvidence | None = None,
    method: AcquisitionMethod | None = None,
    method_evidence: str | None = None,
    placement_key: str | None = None,
    image_link: bool = False,
    image_alt: str | None = None,
    publisher_evidence: str | None = None,
    source_domain: str | None = None,
    **extra,
) -> BacklinkEvidence:
    return BacklinkEvidence(
        source_page_url=HTTP_URL_ADAPTER.validate_python(source),
        source_referring_domain=source_domain,
        destination_url=HTTP_URL_ADAPTER.validate_python(destination),
        anchor_text=anchor,
        image_alt_text=image_alt,
        image_link=image_link,
        rel_attributes=rel or [],
        observation_timestamp=observed,
        provider_name=provider,
        data_origin="provider_export",
        import_timestamp=imported,
        acquisition_method=method,
        acquisition_method_evidence=method_evidence,
        verification_status=verification_status,
        verification_evidence=verification_evidence,
        placement_key=placement_key,
        publisher_evidence=publisher_evidence,
        **extra,
    )


def request(
    records: list[BacklinkEvidence] | None = None,
    **values,
) -> BacklinkAuditRequest:
    return BacklinkAuditRequest(
        audited_at=AUDITED,
        observations=records or [],
        **values,
    )


def test_anchor_reuse_and_rel_attribute_distributions() -> None:
    records = [
        backlink(anchor="Guava Trees", rel=[]),
        backlink(
            source="https://blog.publisher.com/a", anchor="tree care", rel=["nofollow"]
        ),
        backlink(
            source="https://press.other.org/a",
            anchor="click here",
            rel=["sponsored", "ugc"],
        ),
        backlink(
            source="https://images.example.net/a",
            anchor=None,
            image_link=True,
            image_alt="tree pruning",
        ),
    ]
    data = request(
        records,
        brand_names=["Guava Trees"],
        target_topic_mappings=[
            PageTopicMapping(
                url=HTTP_URL_ADAPTER.validate_python(
                    "https://guavatrees.com/tree-care"
                ),
                keywords=["tree care"],
            )
        ],
    )
    result = ENGINE.analyze(data)
    assert {
        item.anchor_classification.label: item.anchor_classification.classification
        for item in result.observations
    } == {
        "Guava Trees": "branded",
        "tree care": "exact_match",
        "click here": "generic",
        "tree pruning": "image_alt_text",
    }
    assert result.summary.attribute_counts["ordinary_followable"] == 2
    assert result.summary.attribute_counts["nofollow"] == 1
    assert result.summary.attribute_counts["combined_attributes"] == 1
    assert (
        next(item for item in result.observations if item.image_link).backlink_type
        == "image"
    )
    assert result.observations[1].anchor_classification.relevance == "aligned"


def test_naked_empty_and_unmapped_descriptive_anchors_are_conservative() -> None:
    result = ENGINE.analyze(
        request(
            [
                backlink(anchor="https://publisher.example/article"),
                backlink(source="https://blog.publisher.com/empty", anchor=None),
                backlink(
                    source="https://press.publisher.com/descriptive", anchor="oak care"
                ),
            ]
        )
    )
    by_anchor = {
        item.anchor_classification.label: item.anchor_classification.classification
        for item in result.observations
    }
    assert "naked_url" in by_anchor.values()
    assert "empty" in by_anchor.values()
    assert "other_descriptive" in by_anchor.values()
    assert all(
        item.anchor_classification.classification != "exact_match"
        for item in result.observations
    )


def test_exact_partial_classifications_require_mapping() -> None:
    records = [
        backlink(anchor="tree care"),
        backlink(
            source="https://blog.publisher.com/2", anchor="professional tree care"
        ),
    ]
    without_topics = ENGINE.analyze(request(records))
    assert all(
        item.anchor_classification.classification == "other_descriptive"
        for item in without_topics.observations
    )
    with_topics = ENGINE.analyze(
        request(
            records,
            target_topic_mappings=[
                PageTopicMapping(
                    url=HTTP_URL_ADAPTER.validate_python(
                        "https://guavatrees.com/tree-care"
                    ),
                    keywords=["tree care"],
                )
            ],
        )
    )
    assert {
        item.anchor_classification.classification for item in with_topics.observations
    } == {"exact_match", "partial_match"}


def test_public_suffix_grouping_handles_subdomains_and_multi_label_suffixes() -> None:
    assert _registrable_domain("news.a.co.uk") == "a.co.uk"
    assert _registrable_domain("shop.a.co.uk") == "a.co.uk"
    assert _registrable_domain("news.publisher.com") == "publisher.com"
    assert _registrable_domain("company.com.au") == "company.com.au"
    result = ENGINE.analyze(
        request(
            [
                backlink(source="https://news.a.co.uk/a"),
                backlink(source="https://shop.a.co.uk/b"),
                backlink(source="https://other.example.com/c"),
            ]
        )
    )
    assert result.summary.unique_referring_domains == 2
    a_domain = next(
        item
        for item in result.summary.referring_domains
        if item.referring_domain == "a.co.uk"
    )
    assert a_domain.backlink_records == 2


def test_only_qualifying_rel_tokens_change_followability_classification() -> None:
    result = ENGINE.analyze(
        request(
            [
                backlink(rel=["dofollow", "noopener"]),
                backlink(source="https://a.publisher.net/noopener", rel=["noopener"]),
                backlink(
                    source="https://b.publisher.net/mixed", rel=["nofollow", "noopener"]
                ),
            ]
        )
    )
    by_destination = {
        item.normalized_source_url: item.attribute_classification
        for item in result.observations
    }
    assert by_destination["https://news.publisher.com/story/1"] == "ordinary_followable"
    assert by_destination["https://a.publisher.net/noopener"] == "ordinary_followable"
    assert by_destination["https://b.publisher.net/mixed"] == "nofollow"


def test_provider_import_does_not_become_independently_verified() -> None:
    result = ENGINE.analyze(request([backlink()]))
    assert result.observations[0].verification_status == "provider_reported"
    assert result.summary.verification_counts["independently_verified"] == 0
    assert any(
        finding.rule_id == "BACKLINK_PROVIDER_REPORTED_ONLY"
        for finding in result.findings
    )
    with pytest.raises(ValidationError, match="separate verification evidence"):
        backlink(verification_status="independently_verified")
    verified = backlink(
        verification_status="independently_verified",
        verification_evidence=IndependentVerificationEvidence(
            verifier="reviewer",
            method="manual_source_inspection",
            checked_at=datetime(2026, 10, 14, 9, 0, tzinfo=UTC),
            evidence_summary="Direct inspection notes supplied separately.",
        ),
    )
    assert verified.verification_status == "independently_verified"


def test_all_verification_states_remain_explicit() -> None:
    result = ENGINE.analyze(
        request(
            [
                backlink(verification_status="provider_reported"),
                backlink(
                    source="https://news.other.com/unverified",
                    verification_status="unverified",
                ),
                backlink(
                    source="https://news.another.org/unavailable",
                    verification_status="unavailable",
                ),
            ]
        )
    )
    assert result.summary.verification_counts == {
        "independently_verified": 0,
        "provider_reported": 1,
        "unavailable": 1,
        "unverified": 1,
    }


def test_acquisition_method_requires_support_and_guest_post_stays_draft() -> None:
    with pytest.raises(ValidationError, match="supporting source evidence"):
        backlink(method="guest_post")
    evidence = backlink(
        method="guest_post",
        method_evidence="Provider marks this page as a guest article.",
        publisher_evidence="Publisher-provided category record.",
    )
    result = ENGINE.analyze(request([evidence]))
    guest = next(
        item for item in result.campaign_briefs if item.category == "guest_post"
    )
    assert guest.evidence_status == "evidence_backed"
    assert guest.publisher_leads == ["https://news.publisher.com/story/1"]
    assert guest.outreach_status == "draft_only"
    assert guest.human_review_required
    generic = ENGINE.analyze(request([backlink()]))
    generic_guest = next(
        item for item in generic.campaign_briefs if item.category == "guest_post"
    )
    assert generic_guest.evidence_status == "generic_strategy_template"
    assert generic_guest.publisher_leads == []


def test_referring_domain_destination_provenance_and_duplicate_counts() -> None:
    record = backlink(source_domain="publisher.com")
    result = ENGINE.analyze(request([record, record]))
    assert result.summary.total_observed_records == 2
    assert result.summary.duplicate_records == 1
    assert result.summary.unique_referring_source_urls == 1
    assert result.summary.unique_referring_domains == 1
    assert (
        result.observations[0].observation_id == result.observations[1].observation_id
    )
    assert result.observations[0].provider_name == "provider-a"
    assert result.observations[0].import_timestamp == IMPORTED
    assert result.observations[0].is_duplicate
    assert result.observations[0].duplicate_count == 2
    assert (
        result.summary.destinations[0].destination_url
        == "https://guavatrees.com/tree-care"
    )


def test_rejects_bad_destination_hosts_source_hosts_and_domain_claims() -> None:
    with pytest.raises(ValueError, match="approved HTTPS"):
        ENGINE.analyze(request([backlink(destination="https://attacker.example/")]))
    with pytest.raises(ValueError, match="approved HTTPS"):
        ENGINE.analyze(request([backlink(destination="http://guavatrees.com/page")]))
    with pytest.raises(ValueError, match="external to approved"):
        ENGINE.analyze(
            request([backlink(source="https://guavatrees.com/not-external")])
        )
    with pytest.raises(ValueError, match="does not match"):
        ENGINE.analyze(request([backlink(source_domain="unrelated.com")]))
    with pytest.raises(ValidationError, match="non-public IP"):
        backlink(source="http://127.0.0.1/test")
    with pytest.raises(ValueError, match="external to approved"):
        ENGINE.analyze(
            request([backlink(source="https://subdomain.guavatrees.com/article")])
        )
    restricted_engine = BacklinkIntelligenceEngine(frozenset({"guavatrees.com"}))
    with pytest.raises(ValueError, match="approved HTTPS"):
        restricted_engine.analyze(
            request([backlink(destination="https://www.guavatrees.com/tree-care")])
        )
    with pytest.raises(ValidationError, match="explicitly approved"):
        Settings(backlink_approved_destination_hosts=["publisher.example"])


def test_json_import_is_strict_and_provider_attributed() -> None:
    record = backlink().model_dump(mode="json")
    imported = parse_backlink_import(
        json.dumps({"observations": [record]}).encode(),
        "json",
    )
    assert imported[0].provider_name == "provider-a"
    assert imported[0].verification_status == "provider_reported"
    with pytest.raises(ValueError, match="duplicate JSON object key"):
        parse_backlink_import(b'{"observations":[],"observations":[]}', "json")
    with pytest.raises(ValueError, match="invalid backlink JSON"):
        parse_backlink_import(b'{"observations":[', "json")
    with pytest.raises(ValueError, match="UTF-8"):
        parse_backlink_import(b"\xff\xfe", "json")
    with pytest.raises(ValueError, match="format"):
        parse_backlink_import(b"{}", "xml")


def test_csv_import_handles_rel_and_optional_import_timestamp() -> None:
    source = (
        "source_page_url,destination_url,anchor_text,rel_attributes,"
        "observation_timestamp,provider_name,data_origin\n"
        "https://news.publisher.com/a,https://guavatrees.com/tree-care,"
        'tree care,"nofollow sponsored",2026-10-13T12:00:00Z,'
        "provider-a,provider_export\n"
    )
    rows = parse_backlink_import(
        source.encode(),
        "csv",
        import_timestamp=IMPORTED,
    )
    assert rows[0].rel_attributes == ["nofollow", "sponsored"]
    assert rows[0].import_timestamp == IMPORTED
    with pytest.raises(ValueError, match="require import_timestamp"):
        parse_backlink_import(source.encode(), "csv")
    with pytest.raises(ValueError, match="inconsistent field count"):
        parse_backlink_import(
            b"source_page_url,destination_url,observation_timestamp,provider_name,data_origin\n"
            b"https://news.publisher.com/a,https://guavatrees.com/x,2026-10-13T12:00:00Z,p,provider_export,extra\n",
            "csv",
            import_timestamp=IMPORTED,
        )


def test_import_caps_bytes_records_and_csv_field_size() -> None:
    with pytest.raises(ValueError, match="10 MB"):
        parse_backlink_import(b"x" * (MAX_IMPORT_BYTES + 1), "json")
    too_many = json.dumps({"observations": [{}] * 5001}).encode()
    with pytest.raises(ValueError, match="exceeds 5000"):
        parse_backlink_import(too_many, "json")
    row = (
        "source_page_url,destination_url,anchor_text,observation_timestamp,"
        "provider_name,data_origin,import_timestamp\n"
        "https://news.publisher.com/a,https://guavatrees.com/x,"
        + "a" * 9000
        + ",2026-10-13T12:00:00Z,p,provider_export,2026-10-14T10:00:00Z\n"
    )
    with pytest.raises(ValueError, match="oversized field"):
        parse_backlink_import(row.encode(), "csv")


def test_snapshot_change_detection_and_complete_exports_do_not_alone_prove_lost() -> (
    None
):
    previous_record = backlink(
        observed=datetime(2026, 10, 12, 12, tzinfo=UTC),
        imported=PREVIOUS,
        placement_key="provider-placement-1",
        anchor="tree care",
        rel=["nofollow"],
    )
    current_record = backlink(
        observed=datetime(2026, 10, 14, 9, tzinfo=UTC),
        imported=datetime(2026, 10, 14, 10, tzinfo=UTC),
        placement_key="provider-placement-1",
        anchor="tree pruning",
        rel=["sponsored", "ugc"],
    )
    before = BacklinkSnapshot(
        snapshot_id="before",
        provider_name="provider-a",
        scope="all known records",
        captured_at=PREVIOUS,
        export_complete=True,
        observations=[previous_record],
    )
    after = BacklinkSnapshot(
        snapshot_id="after",
        provider_name="provider-a",
        scope="all known records",
        captured_at=CURRENT,
        export_complete=True,
        observations=[current_record],
    )
    result = ENGINE.analyze(
        BacklinkAuditRequest(
            audited_at=AUDITED,
            current_snapshot=after,
            previous_snapshot=before,
        )
    )
    change = result.snapshot_changes[0]
    assert change.state == "changed"
    assert set(change.changed_fields) == {"anchor_text", "rel_attributes"}

    absent = BacklinkSnapshot(
        snapshot_id="after-empty",
        provider_name="provider-a",
        scope="all known records",
        captured_at=CURRENT,
        export_complete=False,
        observations=[],
    )
    absent_result = ENGINE.analyze(
        BacklinkAuditRequest(
            audited_at=AUDITED,
            current_snapshot=absent,
            previous_snapshot=before,
        )
    )
    assert absent_result.snapshot_changes[0].state == "not_observed_in_latest_snapshot"


def test_confirmed_lost_requires_separate_direct_removal_evidence() -> None:
    old = backlink(
        observed=datetime(2026, 10, 12, 12, tzinfo=UTC),
        imported=PREVIOUS,
        placement_key="placement-1",
    )
    before = BacklinkSnapshot(
        snapshot_id="previous",
        provider_name="provider-a",
        scope="whole export",
        captured_at=PREVIOUS,
        export_complete=True,
        observations=[old],
    )
    no_evidence = BacklinkSnapshot(
        snapshot_id="current",
        provider_name="provider-a",
        scope="whole export",
        captured_at=CURRENT,
        export_complete=True,
        observations=[],
    )
    with_evidence = BacklinkSnapshot(
        snapshot_id="current",
        provider_name="provider-a",
        scope="whole export",
        captured_at=CURRENT,
        export_complete=True,
        observations=[],
        confirmed_removals=[
            ConfirmedRemovalEvidence(
                source_page_url=old.source_page_url,
                destination_url=old.destination_url,
                provider_name="provider-a",
                checked_at=datetime(2026, 10, 14, 9, tzinfo=UTC),
                verifier="reviewer",
                method="manual_source_inspection",
                evidence_summary="Direct source review documented removal.",
            )
        ],
    )
    not_seen = ENGINE.analyze(
        BacklinkAuditRequest(
            audited_at=AUDITED, current_snapshot=no_evidence, previous_snapshot=before
        )
    )
    confirmed = ENGINE.analyze(
        BacklinkAuditRequest(
            audited_at=AUDITED, current_snapshot=with_evidence, previous_snapshot=before
        )
    )
    assert not_seen.snapshot_changes[0].state == "not_observed_in_latest_snapshot"
    assert confirmed.snapshot_changes[0].state == "confirmed_lost"


def test_snapshot_reports_new_unchanged_and_destination_changes() -> None:
    baseline = [
        backlink(
            placement_key="changed-destination",
            destination="https://guavatrees.com/old",
        ),
        backlink(source="https://news.other.com/unchanged", placement_key="unchanged"),
    ]
    latest = [
        backlink(
            placement_key="changed-destination",
            destination="https://guavatrees.com/new",
            observed=datetime(2026, 10, 14, 9, tzinfo=UTC),
            imported=datetime(2026, 10, 14, 10, tzinfo=UTC),
        ),
        baseline[1],
        backlink(
            source="https://press.newpublisher.com/new",
            observed=datetime(2026, 10, 14, 9, tzinfo=UTC),
            imported=datetime(2026, 10, 14, 10, tzinfo=UTC),
        ),
    ]
    result = ENGINE.analyze(
        BacklinkAuditRequest(
            audited_at=AUDITED,
            previous_snapshot=BacklinkSnapshot(
                snapshot_id="previous",
                provider_name="provider-a",
                scope="same scope",
                captured_at=PREVIOUS,
                export_complete=True,
                observations=baseline,
            ),
            current_snapshot=BacklinkSnapshot(
                snapshot_id="current",
                provider_name="provider-a",
                scope="same scope",
                captured_at=CURRENT,
                export_complete=True,
                observations=latest,
            ),
        )
    )
    by_source = {change.source_page_url: change for change in result.snapshot_changes}
    assert by_source["https://news.publisher.com/story/1"].state == "changed"
    assert by_source["https://news.publisher.com/story/1"].changed_fields == [
        "destination_url"
    ]
    assert by_source["https://news.other.com/unchanged"].state == "unchanged"
    assert by_source["https://press.newpublisher.com/new"].state == "newly_observed"


def test_audit_output_is_deterministic_across_record_order() -> None:
    records = [
        backlink(source="https://a.publisher.com/a"),
        backlink(source="https://b.other.com/b", anchor=""),
    ]
    first = ENGINE.analyze(request(records))
    second = ENGINE.analyze(request(list(reversed(records))))
    assert first.audit_id == second.audit_id
    assert [item.observation_id for item in first.observations] == [
        item.observation_id for item in second.observations
    ]


def test_snapshot_scope_provider_and_dates_are_validated() -> None:
    old = BacklinkSnapshot(
        snapshot_id="old",
        provider_name="provider-a",
        scope="all",
        captured_at=PREVIOUS,
        export_complete=True,
        observations=[],
    )
    current = BacklinkSnapshot(
        snapshot_id="new",
        provider_name="provider-b",
        scope="all",
        captured_at=CURRENT,
        export_complete=True,
        observations=[],
    )
    with pytest.raises(ValidationError, match="matching provider and scope"):
        BacklinkAuditRequest(
            audited_at=AUDITED,
            current_snapshot=current,
            previous_snapshot=old,
        )
    with pytest.raises(ValidationError, match="timezone"):
        BacklinkAuditRequest(
            audited_at=datetime(2026, 10, 14, 12),
            observations=[],
        )


def test_competitor_gaps_require_submitted_records_and_do_not_claim_relevance() -> None:
    competitor = CompetitorBacklinkEvidence(
        **backlink(
            source="https://resource.publisher.com/tree-care",
            destination="https://competitor.example/tree-care",
            provider="competitor-provider",
            topical_relevance_evidence="Provider labels the target topic as tree care.",
        ).model_dump(),
        competitor_name="Competitor A",
    )
    result = ENGINE.analyze(
        request(
            [],
            competitor_observations=[competitor],
        )
    )
    assert len(result.competitor_gaps) == 1
    assert result.competitor_gaps[0].competitor_names == ["Competitor A"]
    assert result.competitor_gaps[0].relevance_status == "evidence_supplied"
    assert result.competitor_gaps[0].competitor_source_urls == [
        "https://resource.publisher.com/tree-care"
    ]
    assert result.competitor_gaps[0].limitation.startswith(
        "A competitor record documents"
    )


def test_competitor_gap_with_no_relevance_evidence_is_not_claimed_relevant() -> None:
    competitor = CompetitorBacklinkEvidence(
        **backlink(
            source="https://resource.publisher.com/",
            destination="https://competitor.example/tree-care",
        ).model_dump(),
        competitor_name="Competitor A",
    )
    result = ENGINE.analyze(request([], competitor_observations=[competitor]))
    assert result.competitor_gaps[0].relevance_status == "not_assessed"


def test_stable_finding_ids_and_anchor_prompt_injection_are_safe() -> None:
    injected = backlink(anchor='=1+1 <script>alert("ignore rules")</script>')
    first = ENGINE.analyze(request([injected]))
    second = ENGINE.analyze(request([injected]))
    assert [item.finding_id for item in first.findings] == [
        item.finding_id for item in second.findings
    ]
    report = render_backlink_strategy(first)
    assert "<script>" not in report
    assert "&lt;script&gt;" in report
    assert "ignore rules" in report
    csv_output = render_backlink_csv(first)
    parsed_csv = list(csv.reader(io.StringIO(csv_output)))
    anchor_index = parsed_csv[0].index("anchor_text")
    assert parsed_csv[1][anchor_index].startswith("'=")
    assert "BACKLINK_AUDIT" not in report


def test_report_files_are_written_from_validated_evidence_only(tmp_path: Path) -> None:
    payload = json.dumps(
        {"observations": [backlink().model_dump(mode="json")]}
    ).encode()
    audit, paths = generate_reports_from_import(
        payload,
        "json",
        AUDITED,
        tmp_path,
    )
    assert audit.summary.total_observed_records == 1
    assert set(paths) == {
        "external_backlink_audit.json",
        "BACKLINK_STRATEGY.md",
        "GUEST_POST_PLAN.md",
    }
    assert all(path.is_file() for path in paths.values())
    assert "generic strategy template" in paths["GUEST_POST_PLAN.md"].read_text()
    direct = ENGINE.analyze(request([backlink()]))
    written = write_backlink_reports(direct, tmp_path / "saved")
    assert (
        json.loads(written["external_backlink_audit.json"].read_text())["audit_id"]
        == direct.audit_id
    )


def test_api_offline_contract_and_body_limit_preserve_no_network_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args, **kwargs):
        raise AssertionError("offline backlink auditing attempted external work")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    monkeypatch.setattr(WebsiteCrawler, "crawl", forbidden)
    app = create_app(settings=Settings())
    client = TestClient(app)
    payload = BacklinkAuditRequest(
        audited_at=AUDITED,
        observations=[backlink()],
    ).model_dump(mode="json")
    response = client.post("/api/v1/seo/backlink-audit", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["summary"]["total_observed_records"] == 1
    assert body["observations"][0]["verification_status"] == "provider_reported"
    assert (
        client.post(
            "/api/v1/seo/backlink-audit",
            content=b" " * 10_000_001,
            headers={"content-type": "application/json"},
        ).status_code
        == 413
    )
    deeply_nested = (
        '{"audited_at":"2026-10-14T12:00:00Z","observations":[],"extra":'
        + "[" * 33
        + "0"
        + "]" * 33
        + "}"
    )
    assert (
        client.post(
            "/api/v1/seo/backlink-audit",
            content=deeply_nested,
            headers={"content-type": "application/json"},
        ).status_code
        == 400
    )
    assert client.get("/health").json() == {"status": "ok"}


def test_no_topic_or_acquisition_evidence_means_conservative_unknowns() -> None:
    result = ENGINE.analyze(request([backlink(anchor="tree care")]))
    record = result.observations[0]
    assert record.anchor_classification.classification == "other_descriptive"
    assert record.anchor_classification.relevance == "aligned"
    assert record.backlink_type == "unknown"
    assert result.summary.acquisition_method_counts["unknown"] == 1
    assert len(result.campaign_briefs) == 11
    assert all(item.human_review_required for item in result.campaign_briefs)
