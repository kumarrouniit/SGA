"""Advisory acquisition requirements. No execution authority."""

from typing import Literal

from . import contracts as c
from .interpreter import interpret
from .planner import plan, sources
from .planning_rules import RULEBOOK
from .registry import CapabilityRegistry


class Requirement(c.Value):
    label: c.Code
    minimum: c.Text
    producer: c.Key | None
    schema_name: c.Text
    permissions: tuple[c.Code, ...]
    effects: tuple[c.Code, ...]
    independent_approval: bool
    availability: c.Code
    quote: bool
    dependencies: tuple[c.Code, ...]


class Advice(c.Value):
    families: tuple[c.Code, ...]
    state: c.Code
    questions: tuple[c.Text, ...]
    requirements: tuple[Requirement, ...]
    next_action: c.Text
    authorized: Literal[False] = False
    cost_micros: Literal[0] = 0


NEEDS = {
    "crawl": "Supply one in-scope page with status, head, headings and timestamps",
    "owned_crawl": "Supply one owned service page with content and timestamp",
    "query": "Supply the exact search query",
    "query_source": "Supply a query and its origin",
    "scoped_page": "Supply one target URL and page observations",
    "page": "Identify one approved landing page",
    "index": "Supply the page index and aliases",
    "market": "Name a market, language and device",
    "cohort": "Supply one approved comparable competitor and supporting observations",
    "history": "Supply two comparable dated query-page windows for one property",
    "measurements": "Supply a dated device-specific lab or field capture",
    "observations": "Supply a dated, scoped export for the requested source",
    "graph": "Supply source URL, internal destinations and discovery coverage",
    "coverage": "Supply site inventory, exclusions and crawl failures",
    "site": "Confirm property and allowed hosts",
    "findings": "Derive findings from supplied pages",
    "report": "Build a scoped baseline from source observations",
    "prior_checks": "Supply baseline checks and capture identifiers",
    "intervention": "Supply an owner-confirmed change record",
    "post_capture": "Supply a matching post-change capture",
}
EXTRA = {
    "audit": ("coverage",),
    "internal": ("graph",),
    "competitor": ("market",),
    "ranking": ("market",),
    "serp": ("market",),
    "mapping": ("query", "page"),
}


def minimum_plan(text, ctx):
    c.require(not ctx.inventory, "empty inventory required")
    registry = CapabilityRegistry.standard()
    request = interpret(text, ctx)
    proposal = plan(text, ctx, registry)
    families = request.families
    labels = set()
    for f in families:
        recipe = RULEBOOK[f]
        labels.update(recipe.extra)
        labels.update(EXTRA.get(f, ()))
        for name in recipe.tools:
            labels.update(registry.lookup("seo." + name, "1.0.0").evidence)
    if labels.intersection(("report", "findings")):
        labels.add("crawl")
    rows = []
    for label in sorted(labels):
        candidates = sources(label, families)
        if label == "history":
            candidates = ("search",)
        key = next(iter(candidates), None)
        spec = registry.lookup("seo." + key, "1.0.0") if key else None
        deps = {
            "report": ("crawl",),
            "findings": ("crawl",),
            "graph": ("crawl",),
            "cohort": ("market", "owned_crawl"),
            "coverage": ("crawl",),
            "scoped_page": ("page",),
            "index": ("page",),
        }.get(label, ())
        rows.append(
            Requirement(
                label=label,
                minimum=NEEDS.get(label, "Supply owner-validated " + label),
                producer=spec.key if spec else None,
                schema_name=spec.output_schema.name if spec else label,
                permissions=spec.permissions if spec else (),
                effects=spec.effects if spec else (),
                independent_approval=bool(spec),
                availability=spec.availability if spec else "owner_supply",
                quote=bool(spec and "paid_acquisition" in spec.effects),
                dependencies=tuple(k for k in deps if k in labels),
            )
        )
    unsupported = "conversion" in families or not families
    return Advice(
        families=families,
        state="unsupported" if unsupported else proposal.status,
        questions=tuple(dict.fromkeys(x.prompt for x in request.questions)),
        requirements=tuple(rows),
        next_action="Stop. No eligible analysis."
        if unsupported
        else "Resolve scope questions and supply the minimum observations. Separate authorization and any necessary quotation precede acquisition.",
    )
