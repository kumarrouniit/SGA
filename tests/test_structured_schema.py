from typing import Literal

import anthropic
import pytest
from pydantic import BaseModel, Field, RootModel

from sga.competitor_intelligence.schemas import CompetitorSemanticOutput
from sga.errors import ClaudeConfigurationError
from sga.llm.structured_schema import anthropic_schema_for, convert_json_schema
from sga.schemas import SeoAnalysis


class NestedItem(BaseModel):
    kind: Literal["observed", "recommended"]
    tags: list[Literal["primary", "secondary"]] = Field(
        default_factory=list, max_length=2
    )
    optional_note: str | None = None


class NestedResponse(BaseModel):
    items: list[NestedItem] = Field(min_length=1, max_length=3)


def _schemas(schema: dict[str, object]):
    yield schema
    definitions = schema.get("$defs", {})
    if isinstance(definitions, dict):
        for definition in definitions.values():
            if isinstance(definition, dict):
                yield from _schemas(definition)
    properties = schema.get("properties", {})
    if isinstance(properties, dict):
        for property_schema in properties.values():
            if isinstance(property_schema, dict):
                yield from _schemas(property_schema)
    items = schema.get("items")
    if isinstance(items, dict):
        yield from _schemas(items)
    variants = schema.get("anyOf", [])
    if isinstance(variants, list):
        for variant in variants:
            if isinstance(variant, dict):
                yield from _schemas(variant)


def _schema_object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError("expected a JSON schema object")
    result: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise TypeError("JSON schema keys must be strings")
        result[key] = item
    return result


def test_conversion_preserves_structure_required_enums_and_nullable_fields() -> None:
    original = NestedResponse.model_json_schema()
    converted = anthropic_schema_for(NestedResponse)

    assert converted["required"] == original["required"] == ["items"]
    assert "$defs" in converted
    properties = _schema_object(converted["properties"])
    item_schema = _schema_object(properties["items"])
    assert item_schema["type"] == "array"
    assert item_schema["minItems"] == 1
    description = item_schema["description"]
    assert isinstance(description, str)
    assert "maxItems: 3" in description
    assert item_schema["items"] == {"$ref": "#/$defs/NestedItem"}
    definitions = _schema_object(converted["$defs"])
    nested = _schema_object(definitions["NestedItem"])
    assert nested["required"] == ["kind"]
    nested_properties = _schema_object(nested["properties"])
    kind = _schema_object(nested_properties["kind"])
    assert kind["enum"] == ["observed", "recommended"]
    optional_note = _schema_object(nested_properties["optional_note"])
    assert optional_note["anyOf"] == [
        {"type": "string"},
        {"type": "null"},
    ]
    tags = _schema_object(nested_properties["tags"])
    tag_items = _schema_object(tags["items"])
    assert tag_items["enum"] == ["primary", "secondary"]
    assert all("maxItems" not in node for node in _schemas(converted))


def test_conversion_rejects_unreviewed_validation_keywords() -> None:
    with pytest.raises(ClaudeConfigurationError, match="cannot be safely converted"):
        convert_json_schema(
            {"type": "array", "items": {"type": "string"}, "contains": {"const": "x"}}
        )


def test_conversion_rejects_unresolved_or_external_references() -> None:
    for reference in ("#/definitions/Item", "https://example.invalid/schema"):
        with pytest.raises(ClaudeConfigurationError):
            convert_json_schema({"$ref": reference})


def test_sdk_transform_failure_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_transform(_: dict[str, object]) -> dict[str, object]:
        raise ValueError("transform failure")

    monkeypatch.setattr(anthropic, "transform_schema", fail_transform)
    with pytest.raises(ClaudeConfigurationError):
        convert_json_schema({"type": "string"})


def test_const_is_normalized_to_provider_enum() -> None:
    converted = convert_json_schema({"const": "http_status", "type": "string"})

    assert converted["enum"] == ["http_status"]
    assert converted["type"] == "string"


def test_root_reference_and_definitions_are_preserved() -> None:
    class RootItem(RootModel[NestedItem]):
        pass

    converted = anthropic_schema_for(RootItem)

    assert converted["$ref"] == "#/$defs/NestedItem"
    assert "NestedItem" in _schema_object(converted["$defs"])


def test_seo_schema_keeps_evidence_provenance_and_required_fields() -> None:
    converted = anthropic_schema_for(SeoAnalysis)
    definitions = _schema_object(converted["$defs"])
    finding = _schema_object(definitions["Finding"])

    assert finding["required"] == [
        "code",
        "title",
        "description",
        "severity",
        "evidence_refs",
        "confidence",
    ]
    finding_properties = _schema_object(finding["properties"])
    evidence_refs = _schema_object(finding_properties["evidence_refs"])
    evidence_items = _schema_object(evidence_refs["items"])
    assert evidence_items["enum"] == [
        "url",
        "http_status",
        "page_title",
        "meta_description",
        "headings",
        "body_text",
    ]


def test_competitor_semantic_schema_limits_recommendations_to_review_actions() -> None:
    converted = anthropic_schema_for(CompetitorSemanticOutput)
    definitions = _schema_object(converted["$defs"])
    advisory = _schema_object(definitions["CompetitorSemanticAdvisory"])
    properties = _schema_object(advisory["properties"])
    recommendation = _schema_object(properties["recommendation"])

    assert recommendation["enum"] == [
        "Have an editor compare the cited evidence.",
        "Have an editor verify the cited evidence.",
        "Ask a subject-matter expert to review the cited evidence.",
        "Research this question before taking action.",
    ]
