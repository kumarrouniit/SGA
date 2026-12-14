"""Build research input from a property-authorized, server-saved audit."""

from datetime import UTC, datetime
from uuid import UUID

from sga.advanced_content.schemas import AdvancedContentAuditResponse
from sga.keyword_audit.schemas import KeywordAuditResponse
from sga.keyword_research_v2.schemas import (
    MAX_SOURCE_REFERENCES,
    KeywordResearchV2Request,
    RegisteredEvidenceReference,
    canonical_first_party_url,
)
from sga.specialists import KeywordResearchV23RequestEnvelope, SpecialistRunRequest


def research_source_batches(report: dict):
    def indexed(module):
        value = report.get(module) or {}
        if not value:
            return {}
        batches = value.get("batches", [value])
        manifest = report.get("coverage", {}).get("modules", {}).get(module, {})
        indices = manifest.get("successful_batch_indices")
        if indices is None:
            failed = {
                item["batch_index"]
                for item in report.get("failures", [])
                if item.get("module") == module
                and isinstance(item.get("batch_index"), int)
            }
            indices = [
                index
                for index in range(1, len(batches) + len(failed) + 1)
                if index not in failed
            ]
        return dict(zip(indices, batches, strict=True))

    content = indexed("content")
    for index, keyword in indexed("keywords").items():
        item = content.get(index)
        if item and item.get("requested_url") != keyword.get("requested_url"):
            item = None
        yield index, keyword, item


def research_from_report(run_id: UUID, report: dict) -> SpecialistRunRequest:
    if not report.get("keywords"):
        raise ValueError(
            "Run a shared crawl or keyword audit first; this report has no keyword evidence."
        )
    m5 = KeywordAuditResponse.model_validate(report["keywords"])
    m6 = (
        AdvancedContentAuditResponse.model_validate(report["content"])
        if report.get("content")
        else None
    )
    pages = set()
    registered = {}
    property_url = canonical_first_party_url(m5.requested_url)
    # Round-robin pages, stable alphabetical order within each page. This is a
    # transport/output budget, not a search-volume or importance ranking.
    buckets = {}
    for keyword in sorted(
        m5.keywords, key=lambda item: (item.normalized_keyword, item.keyword_id)
    ):
        for page in keyword.page_urls:
            buckets.setdefault(canonical_first_party_url(page), []).append(
                keyword.keyword_id
            )
    selected = set()
    while len(selected) < 100 and any(buckets.values()):
        for page in sorted(buckets):
            if buckets[page] and len(selected) < 100:
                selected.add(buckets[page].pop(0))
    for keyword in m5.keywords:
        known = {canonical_first_party_url(url) for url in keyword.page_urls}
        known.update(
            canonical_first_party_url(part.page_url)
            for part in keyword.provenance
            if part.page_url
        )
        pages.update(known)
        if known and keyword.keyword_id in selected:
            registered[("M5", keyword.keyword_id)] = RegisteredEvidenceReference(
                module="M5",
                evidence_id=keyword.keyword_id,
                parent_audit_id=m5.audit_id,
                ownership="first_party",
                canonical_property_url=property_url,
                canonical_page_url=min(known),
            )
    pages.update(canonical_first_party_url(item.page_url) for item in m5.page_mappings)
    references = [{"module": "M5", "audit_id": m5.audit_id}]
    if m6:
        references.append({"module": "M6", "audit_id": m6.audit_id})
        pages.update(canonical_first_party_url(item.url) for item in m6.profiles)
        pages.update(
            canonical_first_party_url(item.affected_url) for item in m6.findings
        )
        pages.update(
            canonical_first_party_url(item.url) for item in m6.integrated_evidence
        )
        # Only unambiguous source records can be registered. Findings without
        # registered supporting evidence remain explicit adapter abstentions.
        groups = {}
        for item in m6.integrated_evidence:
            groups.setdefault((item.module, item.reference), []).append(item)
        for key, items in sorted(groups.items()):
            if key[0] == "M5" or len({(i.url, i.observed_at) for i in items}) != 1:
                continue
            item = items[0]
            if len(item.reference) > 100 or len(registered) >= MAX_SOURCE_REFERENCES:
                continue
            registered[key] = RegisteredEvidenceReference(
                module=item.module,
                evidence_id=item.reference,
                parent_audit_id=m6.audit_id,
                ownership="first_party",
                canonical_property_url=property_url,
                canonical_page_url=canonical_first_party_url(item.url),
            )
    request = KeywordResearchV2Request(
        audit_id="saved-" + str(run_id),
        audited_at=datetime.now(UTC),
        canonical_property_url=property_url,
        authorized_target_pages=sorted(pages),
        existing_audit_references=references,
        trusted_source_references=list(registered.values()),
    )
    envelope = KeywordResearchV23RequestEnvelope(request=request, m5=m5, m6=m6)
    payload = SpecialistRunRequest(
        module="research",
        requested_url=property_url,
        evidence=envelope.model_dump(mode="json"),
    )
    payload._source_run_id = run_id
    payload._coverage_note = f"Saved-report research registers up to 100 candidates, balanced across pages and alphabetically within each page: {len(selected)} of {len(m5.keywords)} source keyword candidates selected. This selection is not a ranking by search demand. Unselected candidates remain in the source report."
    return payload
