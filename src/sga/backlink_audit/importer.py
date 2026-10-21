import csv
import io
import json
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from sga.backlink_audit.schemas import MAX_RECORDS, BacklinkEvidence
from sga.crawler.urls import ALLOWED_HOSTS
from sga.link_audit.engine import _normalize_url

MAX_IMPORT_BYTES = 10_000_000
MAX_FIELD_BYTES = 8_000
CSV_FIELDS = {
    "source_page_url",
    "source_referring_domain",
    "destination_url",
    "anchor_text",
    "image_alt_text",
    "rel_attributes",
    "observation_timestamp",
    "provider_name",
    "data_origin",
    "import_timestamp",
    "first_seen",
    "last_seen",
    "placement_context",
    "publisher_evidence",
    "acquisition_method",
    "acquisition_method_evidence",
    "verification_status",
    "verification_verifier",
    "verification_method",
    "verification_checked_at",
    "verification_evidence_summary",
    "verification_evidence_reference",
    "placement_key",
    "topical_relevance_evidence",
    "image_link",
}


def parse_backlink_import(
    data: bytes,
    file_format: str,
    *,
    import_timestamp: datetime | None = None,
    approved_destination_hosts: frozenset[str] = ALLOWED_HOSTS,
) -> list[BacklinkEvidence]:
    """Parse bounded JSON or CSV bytes into validated records without file or network I/O."""
    if not data or len(data) > MAX_IMPORT_BYTES:
        raise ValueError("backlink import must be between 1 byte and 10 MB")
    normalized_format = file_format.casefold()
    if normalized_format not in {"json", "csv"}:
        raise ValueError("backlink import format must be json or csv")
    try:
        text = data.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as exc:
        raise ValueError("backlink import must use UTF-8 encoding") from exc
    if "\x00" in text:
        raise ValueError("backlink import must not contain NUL characters")
    try:
        records = (
            _parse_json(text)
            if normalized_format == "json"
            else _parse_csv(text, import_timestamp)
        )
    except csv.Error as exc:
        raise ValueError(f"invalid backlink CSV: {exc}") from exc
    if len(records) > MAX_RECORDS:
        raise ValueError(f"backlink import exceeds {MAX_RECORDS} records")
    parsed: list[BacklinkEvidence] = []
    for row_number, value in enumerate(records, start=1):
        try:
            record = BacklinkEvidence.model_validate(value)
        except (ValidationError, TypeError, ValueError) as exc:
            raise ValueError(f"invalid backlink record {row_number}: {exc}") from exc
        normalized_destination = _normalize_url(str(record.destination_url))
        parsed_destination = urlsplit(normalized_destination or "")
        if (
            parsed_destination.scheme != "https"
            or parsed_destination.hostname not in approved_destination_hosts
            or parsed_destination.port not in (None, 443)
        ):
            raise ValueError(
                f"backlink record {row_number} destination is not an approved host"
            )
        _validate_reported_domain(record)
        parsed.append(record)
    return parsed


def _parse_json(text: str) -> list[dict[str, Any]]:
    try:
        decoded = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_nonfinite,
        )
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise ValueError(f"invalid backlink JSON: {exc}") from exc
    if isinstance(decoded, dict):
        if set(decoded) != {"observations"}:
            raise ValueError("JSON import must be an array or an observations object")
        decoded = decoded["observations"]
    if not isinstance(decoded, list) or any(
        not isinstance(row, dict) for row in decoded
    ):
        raise ValueError("JSON import observations must be an array of objects")
    if len(decoded) > MAX_RECORDS:
        raise ValueError(f"backlink import exceeds {MAX_RECORDS} records")
    return decoded


def _parse_csv(text: str, import_timestamp: datetime | None) -> list[dict[str, Any]]:
    if not text:
        raise ValueError("CSV import is empty")
    stream = io.StringIO(text, newline="")
    reader = csv.DictReader(stream, strict=True)
    headers = reader.fieldnames
    required = {
        "source_page_url",
        "destination_url",
        "observation_timestamp",
        "provider_name",
        "data_origin",
    }
    if not headers or len(headers) != len(set(headers)):
        raise ValueError("CSV must have a unique header row")
    if not required.issubset(headers) or not set(headers).issubset(CSV_FIELDS):
        raise ValueError("CSV header contains missing or unsupported columns")

    rows: list[dict[str, Any]] = []
    for row_number, row in enumerate(reader, start=2):
        if row_number > MAX_RECORDS + 1:
            raise ValueError(f"backlink import exceeds {MAX_RECORDS} records")
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"CSV row {row_number} has an inconsistent field count")
        if any(len(value.encode("utf-8")) > MAX_FIELD_BYTES for value in row.values()):
            raise ValueError(f"CSV row {row_number} contains an oversized field")
        converted: dict[str, Any] = {
            key: value
            for key, value in row.items()
            if key in CSV_FIELDS and value != ""
        }
        if "rel_attributes" in converted:
            converted["rel_attributes"] = converted["rel_attributes"].split()
        if "image_link" in converted:
            converted["image_link"] = _parse_bool(converted["image_link"], row_number)
        verification_fields = {
            "verification_verifier": "verifier",
            "verification_method": "method",
            "verification_checked_at": "checked_at",
            "verification_evidence_summary": "evidence_summary",
            "verification_evidence_reference": "evidence_reference",
        }
        verification = {
            target: converted.pop(source)
            for source, target in verification_fields.items()
            if source in converted
        }
        if verification:
            converted["verification_evidence"] = verification
        if "import_timestamp" not in converted and import_timestamp is not None:
            converted["import_timestamp"] = import_timestamp.isoformat()
        if "import_timestamp" not in converted:
            raise ValueError(
                "CSV rows require import_timestamp or an explicit importer timestamp"
            )
        rows.append(converted)
    if not rows:
        raise ValueError("CSV import contains no backlink records")
    return rows


def _parse_bool(value: str, row_number: int) -> bool:
    normalized = value.casefold()
    if normalized in {"true", "1", "yes"}:
        return True
    if normalized in {"false", "0", "no"}:
        return False
    raise ValueError(f"CSV row {row_number} has an invalid image_link value")


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _reject_nonfinite(value: str) -> None:
    raise ValueError(f"invalid JSON numeric constant: {value}")


def _validate_reported_domain(record: BacklinkEvidence) -> None:
    if record.source_referring_domain is None:
        return
    supplied = record.source_referring_domain.casefold().rstrip(".")
    host = (record.source_page_url.host or "").casefold().rstrip(".")
    if supplied != host and not host.endswith(f".{supplied}"):
        raise ValueError(
            "source_referring_domain must match the source URL host or its parent domain"
        )
