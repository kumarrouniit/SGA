"""Closed release catalog. Exact lookup only, no implicit version selection."""

from hashlib import sha256

from .contracts import (
    Availability,
    CapabilitySpec,
    Effect,
    ExecutionPlan,
    Key,
    ObjectiveKind,
    require,
)
from .manifests import declarations


class CapabilityRegistry:
    def __init__(self):
        self._catalog = {item.key: item.model_dump_json() for item in declarations()}
        self._entries: dict[Key, str] = {}

    @classmethod
    def standard(cls):
        result = cls()
        for entry in declarations():
            result.register(entry)
        return result

    def register(self, spec: CapabilitySpec) -> None:
        # Revalidate even nested instances. Keep a private canonical snapshot.
        require(type(spec) is CapabilitySpec, "typed declaration required")
        checked = CapabilitySpec.model_validate(spec)
        require(checked.key not in self._entries, "duplicate capability")
        canonical = self._catalog.get(checked.key)
        require(
            canonical is not None and canonical == checked.model_dump_json(),
            "unreviewed manifest or schema binding",
        )
        self._entries[checked.key] = canonical

    def lookup(self, identifier: str, version: str) -> CapabilitySpec:
        key = Key(id=identifier, version=version)
        if key not in self._entries:
            raise KeyError((identifier, version))
        return CapabilitySpec.model_validate_json(self._entries[key])

    def discover(
        self,
        *,
        owner: str | None = None,
        availability: Availability | None = None,
        objective: ObjectiveKind | None = None,
        effect: Effect | None = None,
    ) -> tuple[CapabilitySpec, ...]:
        """Inventory only. An effect filter matches membership, not a safe subset."""
        result = []
        for key in sorted(self._entries, key=lambda k: (k.id, k.version)):
            item = self.lookup(key.id, key.version)
            if (
                (owner is None or owner == item.owner)
                and (availability is None or availability == item.availability)
                and (objective is None or objective in item.objectives)
                and (effect is None or effect in item.effects)
            ):
                result.append(item)
        return tuple(result)

    def candidates(self, objective: ObjectiveKind) -> tuple[CapabilitySpec, ...]:
        """Static available paths only. Conditional dependencies are unresolved."""
        return self.discover(objective=objective, availability="available")

    @property
    def digest(self):
        return sha256(
            "".join(item.digest for item in self.discover()).encode()
        ).hexdigest()

    def validate_plan(self, plan: ExecutionPlan) -> None:
        """Check a supplied plan against this snapshot, without resolving prerequisites."""
        plan = ExecutionPlan.model_validate(plan)
        require(plan.registry_digest == self.digest, "registry snapshot mismatch")
        for task in plan.tasks:
            item = self.lookup(task.capability.id, task.capability.version)
            require(
                item.availability == "available" and task.goal in item.objectives,
                "not a static candidate",
            )
            require(task.input.binding == item.input_schema, "input binding")
            require(
                len(task.requirements) >= len(item.evidence),
                "missing evidence prerequisites",
            )
            require(set(item.completion) <= set(task.completion), "completion mismatch")
