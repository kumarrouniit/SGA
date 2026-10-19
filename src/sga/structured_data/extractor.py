import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser

from sga.crawler.schemas import CrawlResponse, PageEvidence, StructuredMarkupEvidence

MAX_ENTITY_DEPTH = 12
MAX_ENTITIES_PER_AUDIT = 1000
MAX_PROPERTIES_PER_ENTITY = 100
SCHEMA_ORG_CONTEXTS = {
    "http://schema.org",
    "http://schema.org/",
    "https://schema.org",
    "https://schema.org/",
}
_TOKEN_SPLIT = re.compile(r"\s+")


class _DuplicateJsonKey(ValueError):
    pass


@dataclass(frozen=True)
class ParsedEntity:
    page_url: str
    observed_at: datetime
    syntax_format: Literal["json_ld", "microdata", "rdfa"]
    source_ref: str
    types: tuple[str, ...]
    schema_context_supported: bool
    identifier: str | None
    properties: dict[str, Any]
    path: str


@dataclass(frozen=True)
class ExtractionIssue:
    rule_id: str
    category: Literal["syntax_error", "vocabulary_warning", "unavailable"]
    status: Literal["confirmed", "advisory", "unavailable"]
    page_url: str
    timestamp: datetime
    source_ref: str
    title: str
    observed: str
    recommendation: str


def extract_structured_entities(
    crawl: CrawlResponse,
) -> tuple[list[ParsedEntity], list[ExtractionIssue], list[tuple[str, str]]]:
    entities: list[ParsedEntity] = []
    issues: list[ExtractionIssue] = []
    unavailable: list[tuple[str, str]] = []

    for page in crawl.pages:
        page_url = str(page.final_url)
        if not page.structured_data_extraction_available:
            unavailable.append(
                (
                    page_url,
                    "Saved M2 evidence predates structured-markup extraction or does not contain authenticated markup observations.",
                )
            )
            continue
        if page.structured_data_markup_truncated:
            unavailable.append(
                (
                    page_url,
                    "The crawler's bounded structured-markup capture reached its size or block limit; page-wide completeness cannot be assessed.",
                )
            )
        for block in page.structured_data_markup:
            if len(entities) >= MAX_ENTITIES_PER_AUDIT:
                unavailable.append(
                    (
                        page_url,
                        "The audit entity limit was reached; remaining markup was not normalized.",
                    )
                )
                return entities, issues, unavailable
            if block.format == "json_ld":
                _parse_json_ld(page, block, entities, issues)
            elif block.format == "microdata":
                _parse_microdata(page, block, entities, issues)
            else:
                _parse_rdfa(page, block, entities, issues)
            if len(entities) >= MAX_ENTITIES_PER_AUDIT:
                unavailable.append(
                    (
                        page_url,
                        "The audit entity limit was reached; additional entities were not normalized.",
                    )
                )
                return entities, issues, unavailable
    return entities, issues, unavailable


def _parse_json_ld(
    page: PageEvidence,
    block: StructuredMarkupEvidence,
    entities: list[ParsedEntity],
    issues: list[ExtractionIssue],
) -> None:
    if not block.markup.strip():
        issues.append(
            _issue(
                page,
                block,
                "JSONLD_EMPTY_BLOCK",
                "syntax_error",
                "confirmed",
                "Empty JSON-LD block",
                "The supplied JSON-LD script contains no JSON value.",
                "Review whether the empty script should be removed or populated.",
            )
        )
        return
    try:
        document = json.loads(
            block.markup,
            object_pairs_hook=_unique_json_object,
            parse_constant=_reject_json_constant,
        )
    except (json.JSONDecodeError, RecursionError, _DuplicateJsonKey, ValueError) as exc:
        issues.append(
            _issue(
                page,
                block,
                "JSONLD_PARSE_ERROR",
                "syntax_error",
                "confirmed",
                "Malformed JSON-LD",
                f"JSON parsing failed: {type(exc).__name__}.",
                "Correct the JSON syntax and validate the markup using a trusted local tool.",
            )
        )
        return
    if not isinstance(document, (dict, list)):
        issues.append(
            _issue(
                page,
                block,
                "JSONLD_TOP_LEVEL_SHAPE",
                "syntax_error",
                "confirmed",
                "Unsupported JSON-LD top-level value",
                "A JSON-LD document must contain an object or an array of objects.",
                "Use a JSON object, array, or @graph of entity objects.",
            )
        )
        return

    emitted = 0

    def visit(value: Any, path: str, depth: int, context: Any = None) -> None:
        nonlocal emitted
        if depth > MAX_ENTITY_DEPTH:
            issues.append(
                _issue(
                    page,
                    block,
                    "STRUCTURED_DATA_DEPTH_LIMIT",
                    "unavailable",
                    "unavailable",
                    "Nested entity depth limit reached",
                    f"Markup below {MAX_ENTITY_DEPTH} nested levels was not inspected.",
                    "Reduce unnecessary nesting or inspect the omitted content separately.",
                )
            )
            return
        if isinstance(value, list):
            for index, item in enumerate(value):
                visit(item, f"{path}/{index}", depth + 1, context)
            return
        if not isinstance(value, dict):
            return

        current_context = value.get("@context", context)
        if "@graph" in value:
            visit(value["@graph"], f"{path}/@graph", depth + 1, current_context)

        raw_type = value.get("@type")
        types: list[str] = []
        if isinstance(raw_type, str):
            types = [raw_type]
        elif (
            isinstance(raw_type, list)
            and raw_type
            and all(isinstance(item, str) for item in raw_type)
        ):
            types = raw_type
            if len(types) > 20:
                issues.append(
                    _issue(
                        page,
                        block,
                        "STRUCTURED_DATA_TYPE_LIMIT",
                        "unavailable",
                        "unavailable",
                        "Entity type limit reached",
                        "More than 20 @type declarations were supplied; only the first 20 were normalized.",
                        "Review the type declarations and keep only the applicable types.",
                    )
                )
                types = types[:20]
        elif raw_type is not None:
            issues.append(
                _issue(
                    page,
                    block,
                    "JSONLD_INVALID_TYPE_SHAPE",
                    "syntax_error",
                    "confirmed",
                    "Malformed JSON-LD entity type",
                    "The @type value must be a string or an array of strings.",
                    "Correct the @type value to a string or list of strings.",
                )
            )
        elif any(not key.startswith("@") for key in value):
            issues.append(
                _issue(
                    page,
                    block,
                    "JSONLD_ENTITY_TYPE_UNAVAILABLE",
                    "unavailable",
                    "unavailable",
                    "JSON-LD entity type is missing",
                    "A property-bearing JSON-LD node has no @type and cannot be validated against the M8.0 type subset.",
                    "Confirm whether the node is an entity or a reference; no type is inferred.",
                )
            )
        if types:
            if not _has_schema_context(current_context, types):
                issues.append(
                    _issue(
                        page,
                        block,
                        "JSONLD_CONTEXT_UNAVAILABLE",
                        "unavailable",
                        "unavailable",
                        "JSON-LD context is missing or unsupported",
                        "The local analyzer does not fetch or expand remote or custom JSON-LD contexts.",
                        "Use an explicitly supported Schema.org context or validate custom terms separately.",
                    )
                )
            elif len(
                [
                    key
                    for key in value
                    if not key.startswith("@")
                ]
            ) > MAX_PROPERTIES_PER_ENTITY:
                issues.append(
                    _issue(
                        page,
                        block,
                        "STRUCTURED_DATA_PROPERTY_LIMIT",
                        "unavailable",
                        "unavailable",
                        "Entity property limit reached",
                        f"More than {MAX_PROPERTIES_PER_ENTITY} properties were supplied.",
                        "Reduce the entity to the properties needed for review.",
                    )
                )
            elif len(entities) + emitted < MAX_ENTITIES_PER_AUDIT:
                properties = {
                    key: item
                    for key, item in value.items()
                    if not key.startswith("@")
                }
                bounded_properties: dict[str, Any] = {}
                depth_exceeded = False
                for key, property_value in properties.items():
                    normalized, exceeded = _bound_json_value(property_value)
                    if not exceeded:
                        bounded_properties[key] = normalized
                    depth_exceeded = depth_exceeded or exceeded
                if depth_exceeded:
                    issues.append(
                        _issue(
                            page,
                            block,
                            "STRUCTURED_DATA_DEPTH_LIMIT",
                            "unavailable",
                            "unavailable",
                            "Nested JSON-LD property depth limit reached",
                            f"Property content beyond {MAX_ENTITY_DEPTH} nested levels was omitted from normalization.",
                            "Reduce unnecessary nesting or inspect the omitted property separately.",
                        )
                    )
                entities.append(
                    ParsedEntity(
                        page_url=str(page.final_url),
                        observed_at=page.fetched_at,
                        syntax_format="json_ld",
                        source_ref=block.source_ref,
                        types=tuple(types),
                        schema_context_supported=_has_schema_context(
                            current_context,
                            types,
                        ),
                        identifier=_optional_string(value.get("@id")),
                        properties=bounded_properties,
                        path=path,
                    )
                )
                emitted += 1
            else:
                return

        for key, item in value.items():
            if key not in {"@context", "@graph"} and isinstance(item, (dict, list)):
                visit(item, f"{path}/{key}", depth + 1, current_context)

    visit(document, "$", 0)


def _has_schema_context(context: Any, types: list[str]) -> bool:
    context_values = context if isinstance(context, list) else [context]
    if any(
        isinstance(value, str) and value in SCHEMA_ORG_CONTEXTS
        for value in context_values
    ):
        return True
    if any(value.startswith(("http://schema.org/", "https://schema.org/")) for value in types):
        return True
    if isinstance(context, list) and any(
        isinstance(value, dict) and _context_mapping_has_schema(value)
        for value in context
    ):
        return True
    if isinstance(context, dict):
        return _context_mapping_has_schema(context)
    return False


def _context_mapping_has_schema(context: dict[str, Any]) -> bool:
    if context.get("@vocab") in SCHEMA_ORG_CONTEXTS:
        return True
    context_map = context.get("@context", context)
    if isinstance(context_map, dict):
        for value in context_map.values():
            if isinstance(value, str) and value in SCHEMA_ORG_CONTEXTS:
                return True
            if isinstance(value, dict) and value.get("@id") in SCHEMA_ORG_CONTEXTS:
                return True
    return False


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateJsonKey("duplicate JSON object key")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")


def _bound_json_value(value: Any, depth: int = 0) -> tuple[Any, bool]:
    if depth > MAX_ENTITY_DEPTH:
        return None, True
    exceeded = False
    if isinstance(value, list):
        bounded: list[Any] = []
        for item in value:
            normalized, item_exceeded = _bound_json_value(item, depth + 1)
            if not item_exceeded:
                bounded.append(normalized)
            exceeded = exceeded or item_exceeded
        return bounded, exceeded
    if isinstance(value, dict):
        bounded_mapping: dict[str, Any] = {}
        for key, item in value.items():
            normalized, item_exceeded = _bound_json_value(item, depth + 1)
            if not item_exceeded:
                bounded_mapping[key] = normalized
            exceeded = exceeded or item_exceeded
        return bounded_mapping, exceeded
    return value, False


def _parse_microdata(
    page: PageEvidence,
    block: StructuredMarkupEvidence,
    entities: list[ParsedEntity],
    issues: list[ExtractionIssue],
) -> None:
    parser = LexborHTMLParser(block.markup)
    roots = parser.css("[itemscope]")
    if not roots:
        issues.append(
            _issue(
                page,
                block,
                "MICRODATA_ROOT_MISSING",
                "syntax_error",
                "confirmed",
                "Microdata scope is missing",
                "The captured Microdata fragment contains no itemscope element.",
                "Add a valid itemscope to the entity root or correct the source annotation.",
            )
        )
        return
    root = roots[0]
    item = _microdata_item(root)
    if _contains_depth_limit(item):
        issues.append(
            _issue(
                page,
                block,
                "STRUCTURED_DATA_DEPTH_LIMIT",
                "unavailable",
                "unavailable",
                "Microdata nesting limit reached",
                f"Nested Microdata beyond {MAX_ENTITY_DEPTH} levels was not inspected.",
                "Reduce unnecessary nesting or inspect the omitted content separately.",
            )
        )
    if _contains_property_limit(item):
        issues.append(
            _issue(
                page,
                block,
                "STRUCTURED_DATA_PROPERTY_LIMIT",
                "unavailable",
                "unavailable",
                "Microdata property limit reached",
                f"More than {MAX_PROPERTIES_PER_ENTITY} property values were supplied.",
                "Reduce the entity to the properties needed for review.",
            )
        )
    if any(
        node.attributes.get("itemref") is not None
        for node in [root, *root.css("*")]
    ):
        issues.append(
            _issue(
                page,
                block,
                "MICRODATA_ITEMREF_UNAVAILABLE",
                "unavailable",
                "unavailable",
                "Microdata itemref is not supported",
                "The Microdata subset does not resolve itemref targets outside the captured fragment.",
                "Use a bounded source fragment containing the referenced properties or review itemref separately.",
            )
        )
    types = item.get("@type")
    if not isinstance(types, list) or not types:
        issues.append(
            _issue(
                page,
                block,
                "MICRODATA_TYPE_MISSING",
                "syntax_error",
                "confirmed",
                "Microdata itemtype is missing",
                "An itemscope has no usable itemtype declaration.",
                "Add an itemtype URL if the entity is intended to use Schema.org vocabulary.",
            )
        )
        return
    _append_item_tree(item, page, block, "microdata", "$", entities)


def _microdata_item(node: Any, depth: int = 0) -> dict[str, Any]:
    if depth > MAX_ENTITY_DEPTH:
        return {"@depth_limit": True}
    itemtype = _tokens(node.attributes.get("itemtype") or "")
    item: dict[str, Any] = {"@type": itemtype}
    itemid = node.attributes.get("itemid")
    if itemid:
        item["@id"] = itemid[:2048]
    for property_node in node.css("[itemprop]"):
        if _nearest_scope(property_node) != node:
            continue
        names = _tokens(property_node.attributes.get("itemprop") or "")
        if not names:
            continue
        if "itemscope" in property_node.attributes:
            value: Any = _microdata_item(property_node, depth + 1)
        else:
            value = _microdata_value(property_node)
        for name in names:
            _append_property(item, name, value)
    return item


def _microdata_value(node: Any) -> str:
    tag = node.tag or ""
    attribute = {
        "meta": "content",
        "audio": "src",
        "embed": "src",
        "iframe": "src",
        "img": "src",
        "source": "src",
        "track": "src",
        "video": "src",
        "a": "href",
        "area": "href",
        "link": "href",
        "object": "data",
        "data": "value",
        "meter": "value",
        "time": "datetime",
    }.get(tag)
    if attribute and node.attributes.get(attribute) is not None:
        return str(node.attributes[attribute])[:2000]
    return node.text(separator=" ", strip=True)[:2000]


def _parse_rdfa(
    page: PageEvidence,
    block: StructuredMarkupEvidence,
    entities: list[ParsedEntity],
    issues: list[ExtractionIssue],
) -> None:
    parser = LexborHTMLParser(block.markup)
    roots = parser.css("[typeof]")
    if not roots:
        issues.append(
            _issue(
                page,
                block,
                "RDFA_TYPE_MISSING",
                "syntax_error",
                "confirmed",
                "RDFa type is missing",
                "The captured RDFa fragment contains no typeof declaration.",
                "Add a supported typeof value or use a supported markup format.",
            )
        )
        return
    root = roots[0]
    item = _rdfa_item(root, str(page.final_url))
    types = item.get("@type")
    if not types:
        issues.append(
            _issue(
                page,
                block,
                "RDFA_TYPE_UNAVAILABLE",
                "unavailable",
                "unavailable",
                "RDFa type could not be expanded locally",
                "The type uses an undeclared prefix or has no supported vocabulary.",
                "Supply an explicit supported Schema.org vocab or prefix declaration.",
            )
        )
        return

    unsupported = False
    if any(node.attributes.get(name) is not None for node in [root, *root.css("*")] for name in ("rel", "rev", "inlist", "datatype")):
        unsupported = True
    if _contains_depth_limit(item):
        issues.append(
            _issue(
                page,
                block,
                "STRUCTURED_DATA_DEPTH_LIMIT",
                "unavailable",
                "unavailable",
                "RDFa nesting limit reached",
                f"Nested RDFa beyond {MAX_ENTITY_DEPTH} levels was not inspected.",
                "Reduce unnecessary nesting or inspect the omitted content separately.",
            )
        )
    if _contains_property_limit(item):
        issues.append(
            _issue(
                page,
                block,
                "STRUCTURED_DATA_PROPERTY_LIMIT",
                "unavailable",
                "unavailable",
                "RDFa property limit reached",
                f"More than {MAX_PROPERTIES_PER_ENTITY} property values were supplied.",
                "Reduce the entity to the properties needed for review.",
            )
        )
    _append_item_tree(item, page, block, "rdfa", "$", entities)
    if unsupported:
        issues.append(
            _issue(
                page,
                block,
                "RDFA_UNSUPPORTED_CONSTRUCT",
                "unavailable",
                "unavailable",
                "RDFa includes unsupported constructs",
                "Only typeof, property, vocab, prefix, resource, and about are interpreted by this local RDFa subset.",
                "Validate relational, list, datatype, or other RDFa constructs with a full offline RDFa processor.",
            )
        )


def _rdfa_context(node: Any, page_url: str) -> tuple[str, dict[str, str]]:
    chain: list[Any] = []
    parent = node
    while parent is not None:
        chain.append(parent)
        parent = parent.parent
    vocab = ""
    prefixes: dict[str, str] = {}
    for element in reversed(chain):
        raw_vocab = element.attributes.get("vocab")
        if raw_vocab:
            vocab = _safe_join(page_url, raw_vocab)
        prefix = element.attributes.get("prefix") or ""
        tokens = _tokens(prefix)
        for index in range(0, len(tokens) - 1, 2):
            prefixes[tokens[index].rstrip(":")] = _safe_join(
                page_url,
                tokens[index + 1],
            )
    return vocab, prefixes


def _rdfa_item(node: Any, page_url: str, depth: int = 0) -> dict[str, Any]:
    if depth > MAX_ENTITY_DEPTH:
        return {"@depth_limit": True}
    context = _rdfa_context(node, page_url)
    item: dict[str, Any] = {
        "@type": _expand_rdfa_tokens(
            node.attributes.get("typeof") or "",
            context,
        )
    }
    identifier = node.attributes.get("about") or node.attributes.get("resource")
    if identifier:
        item["@id"] = _safe_join(page_url, identifier)[:2048]
    for property_node in node.css("[property]"):
        if _nearest_typeof(property_node) != node:
            continue
        node_context = _rdfa_context(property_node, page_url)
        names = _expand_rdfa_tokens(
            property_node.attributes.get("property") or "",
            node_context,
        )
        if not names:
            continue
        if property_node.attributes.get("typeof") is not None:
            value: Any = _rdfa_item(property_node, page_url, depth + 1)
        else:
            value = _rdfa_value(property_node, page_url)
        for name in names:
            _append_property(item, name, value)
    return item


def _expand_rdfa_tokens(value: str, context: tuple[str, dict[str, str]]) -> list[str]:
    vocab, prefixes = context
    expanded: list[str] = []
    for token in _tokens(value):
        if ":" in token:
            prefix, suffix = token.split(":", 1)
            base = prefixes.get(prefix)
            if base:
                expanded.append(_safe_join(base, suffix))
            elif token.startswith(("http://", "https://")):
                expanded.append(token)
        elif vocab:
            expanded.append(_safe_join(vocab.rstrip("/") + "/", token))
    return expanded


def _rdfa_value(node: Any, page_url: str) -> Any:
    resource = node.attributes.get("resource")
    if resource is not None:
        return {"@id": _safe_join(page_url, str(resource))[:2048]}
    for attribute in ("content", "href", "src", "datetime"):
        value = node.attributes.get(attribute)
        if value is not None:
            return _safe_join(page_url, str(value))[:2000]
    return node.text(separator=" ", strip=True)[:2000]


def _nearest_scope(node: Any) -> Any:
    parent = node.parent
    while parent is not None:
        if "itemscope" in parent.attributes:
            return parent
        parent = parent.parent
    return None


def _nearest_typeof(node: Any) -> Any:
    parent = node.parent
    while parent is not None:
        if parent.attributes.get("typeof") is not None:
            return parent
        parent = parent.parent
    return None


def _append_property(item: dict[str, Any], name: str, value: Any) -> None:
    if name not in item:
        if len([key for key in item if not key.startswith("@")]) >= MAX_PROPERTIES_PER_ENTITY:
            item["@property_limit"] = True
            return
        item[name] = value
    elif isinstance(item[name], list):
        if len(item[name]) < MAX_PROPERTIES_PER_ENTITY:
            item[name].append(value)
        else:
            item["@property_limit"] = True
    else:
        item[name] = [item[name], value]


def _append_item_tree(
    item: dict[str, Any],
    page: PageEvidence,
    block: StructuredMarkupEvidence,
    syntax_format: Literal["microdata", "rdfa"],
    path: str,
    entities: list[ParsedEntity],
) -> None:
    if len(entities) >= MAX_ENTITIES_PER_AUDIT:
        return
    raw_types = item.get("@type")
    if isinstance(raw_types, list) and raw_types:
        entities.append(
            ParsedEntity(
                page_url=str(page.final_url),
                observed_at=page.fetched_at,
                syntax_format=syntax_format,
                source_ref=block.source_ref,
                types=tuple(str(value) for value in raw_types[:20]),
                schema_context_supported=True,
                identifier=_optional_string(item.get("@id")),
                properties={
                    key: value for key, value in item.items() if not key.startswith("@")
                },
                path=path,
            )
        )
    for key, value in item.items():
        if key.startswith("@"):
            continue
        nested_values = (
            enumerate(value)
            if isinstance(value, list)
            else [(0, value)]
        )
        for index, nested in nested_values:
            if isinstance(nested, dict) and "@type" in nested:
                _append_item_tree(
                    nested,
                    page,
                    block,
                    syntax_format,
                    f"{path}/{key}/{index}",
                    entities,
                )


def _tokens(value: str) -> list[str]:
    return [token for token in _TOKEN_SPLIT.split(value.strip()) if token]


def _contains_depth_limit(value: Any) -> bool:
    if isinstance(value, dict):
        return "@depth_limit" in value or any(
            _contains_depth_limit(item) for item in value.values()
        )
    if isinstance(value, list):
        return any(_contains_depth_limit(item) for item in value)
    return False


def _contains_property_limit(value: Any) -> bool:
    if isinstance(value, dict):
        return "@property_limit" in value or any(
            _contains_property_limit(item) for item in value.values()
        )
    if isinstance(value, list):
        return any(_contains_property_limit(item) for item in value)
    return False


def _optional_string(value: Any) -> str | None:
    if isinstance(value, str):
        return value[:2048]
    return None


def _safe_join(base: str, value: str) -> str:
    try:
        return urljoin(base, value)
    except ValueError:
        return value


def _issue(
    page: PageEvidence,
    block: StructuredMarkupEvidence,
    rule_id: str,
    category: Literal["syntax_error", "vocabulary_warning", "unavailable"],
    status: Literal["confirmed", "advisory", "unavailable"],
    title: str,
    observed: str,
    recommendation: str,
) -> ExtractionIssue:
    return ExtractionIssue(
        rule_id=rule_id,
        category=category,
        status=status,
        page_url=str(page.final_url),
        timestamp=page.fetched_at,
        source_ref=block.source_ref,
        title=title,
        observed=observed,
        recommendation=recommendation,
    )
