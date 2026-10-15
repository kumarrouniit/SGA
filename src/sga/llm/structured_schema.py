from math import isfinite
from typing import Any

import anthropic
from pydantic import BaseModel

from sga.errors import ClaudeConfigurationError

_JSON_SCHEMA_TYPES = {
    "object",
    "array",
    "string",
    "integer",
    "number",
    "boolean",
    "null",
}
_SCHEMA_KEYS = {
    "$defs",
    "$ref",
    "additionalProperties",
    "anyOf",
    "const",
    "default",
    "deprecated",
    "description",
    "enum",
    "examples",
    "exclusiveMaximum",
    "exclusiveMinimum",
    "format",
    "items",
    "maximum",
    "maxItems",
    "maxLength",
    "maxProperties",
    "minimum",
    "minItems",
    "minLength",
    "minProperties",
    "multipleOf",
    "oneOf",
    "pattern",
    "properties",
    "readOnly",
    "required",
    "title",
    "type",
    "uniqueItems",
    "writeOnly",
}
_WIRE_SCHEMA_KEYS = {
    "$defs",
    "$ref",
    "additionalProperties",
    "anyOf",
    "description",
    "enum",
    "format",
    "items",
    "minItems",
    "properties",
    "required",
    "title",
    "type",
}
_SUPPORTED_FORMATS = {
    "date-time",
    "time",
    "date",
    "duration",
    "email",
    "hostname",
    "uri",
    "ipv4",
    "ipv6",
    "uuid",
}
_MAX_SCHEMA_DEPTH = 64


def anthropic_schema_for(model: type[BaseModel]) -> dict[str, object]:
    """Return a checked Anthropic-compatible schema for a Pydantic response."""
    return convert_json_schema(model.model_json_schema())


def convert_json_schema(schema: dict[str, Any]) -> dict[str, object]:
    """Convert a Pydantic JSON schema using Anthropic's SDK schema transformer."""
    try:
        _validate_source_schema(schema, schema)
        normalized = _normalize_const_keywords(schema)
        transformed = anthropic.transform_schema(normalized)
        _validate_wire_schema(transformed, transformed)
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        raise ClaudeConfigurationError(
            "Claude response schema cannot be safely converted for Anthropic structured output"
        ) from exc
    return transformed


def _validate_source_schema(
    schema: object,
    root: dict[str, Any],
    *,
    depth: int = 0,
) -> None:
    if depth > _MAX_SCHEMA_DEPTH or not isinstance(schema, dict):
        raise ValueError("Schema is malformed or exceeds the supported nesting depth")
    if any(not isinstance(key, str) or key not in _SCHEMA_KEYS for key in schema):
        raise ValueError("Schema contains an unsupported keyword")

    if "$defs" in schema:
        definitions = schema["$defs"]
        if not isinstance(definitions, dict):
            raise ValueError("Schema definitions must be an object")
        for definition in definitions.values():
            _validate_source_schema(definition, root, depth=depth + 1)

    if "$ref" in schema:
        allowed_ref_keys = (
            {"$ref", "$defs", "title", "description"}
            if schema is root
            else {"$ref"}
        )
        if not set(schema).issubset(allowed_ref_keys):
            raise ValueError("Reference schemas cannot contain sibling keywords")
        _validate_local_reference(schema["$ref"], root)
        return

    if "type" in schema and schema["type"] not in _JSON_SCHEMA_TYPES:
        raise ValueError("Schema uses an unsupported JSON Schema type")

    for composition in ("anyOf", "oneOf"):
        if composition in schema:
            variants = schema[composition]
            if not isinstance(variants, list) or not variants:
                raise ValueError("Schema composition must contain at least one variant")
            for variant in variants:
                _validate_source_schema(variant, root, depth=depth + 1)

    properties = schema.get("properties")
    if properties is not None:
        if not isinstance(properties, dict) or not all(
            isinstance(name, str) for name in properties
        ):
            raise ValueError("Object properties must be named schemas")
        for property_schema in properties.values():
            _validate_source_schema(property_schema, root, depth=depth + 1)

    items = schema.get("items")
    if items is not None:
        _validate_source_schema(items, root, depth=depth + 1)

    required = schema.get("required")
    if required is not None and (
        not isinstance(required, list)
        or not all(isinstance(name, str) for name in required)
        or len(required) != len(set(required))
        or (properties is not None and not set(required).issubset(properties))
    ):
        raise ValueError("Required fields do not match the declared properties")

    additional_properties = schema.get("additionalProperties")
    if additional_properties is not None and additional_properties is not False:
        raise ValueError("Schemas with open-ended object properties are not supported")

    for key in ("enum",):
        if key in schema:
            _validate_scalar_values(schema[key])
    if "const" in schema:
        _validate_scalar_values([schema["const"]])
        if "enum" in schema and schema["const"] not in schema["enum"]:
            raise ValueError("Schema const is inconsistent with its enum")
    if "format" in schema and not isinstance(schema["format"], str):
        raise ValueError("Schema format must be a string")


def _validate_scalar_values(values: object) -> None:
    if not isinstance(values, list) or not values:
        raise ValueError("Schema enums must contain at least one scalar value")
    for value in values:
        if value is None or isinstance(value, (str, bool, int)):
            continue
        if isinstance(value, float) and isfinite(value):
            continue
        raise ValueError("Schema enums must contain only finite scalar values")


def _validate_local_reference(reference: object, root: dict[str, Any]) -> None:
    if not isinstance(reference, str) or not reference.startswith("#/$defs/"):
        raise ValueError("Only local JSON Schema definitions are supported")
    segments = [
        segment.replace("~1", "/").replace("~0", "~")
        for segment in reference[2:].split("/")
    ]
    target: object = root
    for segment in segments:
        if not isinstance(target, dict) or segment not in target:
            raise ValueError("Schema reference does not resolve")
        target = target[segment]
    if not isinstance(target, dict):
        raise TypeError("Schema reference target must be an object")


def _normalize_const_keywords(schema: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "$defs":
            normalized[key] = {
                name: _normalize_const_keywords(definition)
                for name, definition in value.items()
            }
        elif key == "properties":
            normalized[key] = {
                name: _normalize_const_keywords(property_schema)
                for name, property_schema in value.items()
            }
        elif key == "items":
            normalized[key] = _normalize_const_keywords(value)
        elif key in {"anyOf", "oneOf"}:
            normalized[key] = [
                _normalize_const_keywords(variant) for variant in value
            ]
        else:
            normalized[key] = value

    if "const" in normalized:
        const_value = normalized.pop("const")
        normalized["enum"] = (
            [const_value]
            if "enum" not in normalized
            else [value for value in normalized["enum"] if value == const_value]
        )
    return normalized


def _validate_wire_schema(schema: object, root: dict[str, Any]) -> None:
    if not isinstance(schema, dict) or any(
        not isinstance(key, str) or key not in _WIRE_SCHEMA_KEYS for key in schema
    ):
        raise ValueError("Anthropic transformer produced an unsupported schema")

    if "$defs" in schema:
        definitions = schema["$defs"]
        if not isinstance(definitions, dict):
            raise ValueError("Anthropic schema definitions must be an object")
        for definition in definitions.values():
            _validate_wire_schema(definition, root)

    if "$ref" in schema:
        _validate_local_reference(schema["$ref"], root)
        return

    if "type" in schema and schema["type"] not in _JSON_SCHEMA_TYPES:
        raise ValueError("Anthropic schema uses an unsupported type")
    if "additionalProperties" in schema and schema["additionalProperties"] is not False:
        raise ValueError("Anthropic object schema must forbid additional properties")
    if "minItems" in schema and schema["minItems"] not in {0, 1}:
        raise ValueError("Anthropic supports only minItems values 0 and 1")
    if "format" in schema and schema["format"] not in _SUPPORTED_FORMATS:
        raise ValueError("Anthropic schema contains an unsupported string format")

    properties = schema.get("properties")
    if properties is not None:
        if not isinstance(properties, dict):
            raise ValueError("Anthropic schema properties must be an object")
        for property_schema in properties.values():
            _validate_wire_schema(property_schema, root)

    items = schema.get("items")
    if items is not None:
        _validate_wire_schema(items, root)

    variants = schema.get("anyOf")
    if variants is not None:
        if not isinstance(variants, list) or not variants:
            raise ValueError("Anthropic schema union must contain variants")
        for variant in variants:
            _validate_wire_schema(variant, root)

    if "enum" in schema:
        _validate_scalar_values(schema["enum"])
