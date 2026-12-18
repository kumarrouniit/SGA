"""Synthetic identity adapter and atomic fixture custody. No runtime registration."""

import json
from hashlib import sha256
from typing import Literal
from uuid import uuid5

from pydantic import Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from . import contracts as c
from . import interface as api
from .adapters import digest, encoded
from .control_models import updated
from .decision_context import Context as PriorityContext
from .decision_context import validate_context
from .evidence import Vault
from .integration import (
    INJECTION,
    OfflineService,
    binding,
    failure,
    gate,
    proposal,
    unique_fields,
)
from .offline import compose
from .persistence import Rejected, check
from .registry import CapabilityRegistry
from .verification_ledger import Session


class Account(api.Model):
    account: c.ID
    session_id: c.ID
    roles: tuple[str, ...]
    expires_at: c.Instant
    scope: c.Scope
    owner: c.ID
    policy: c.Hash
    revoked: bool = False


class SourcePermit(api.Model):
    scope: c.Scope
    workflow: c.ID
    provenance: Literal["synthetic_fixture"]
    kind: Literal["dataset"]
    schema_version: Literal["1.0.0"]
    observed: c.Instant
    expires: c.Instant
    retention: Literal["disposable"]
    complete: Literal[True]
    checksum: c.Hash
    priorities: tuple[PriorityContext, ...] = Field(default=(), max_length=10)


class Provision(api.Model):
    version: Literal["1.1"]
    action: Literal["preview", "create"]
    tenant: c.ID
    property: c.ID
    key: c.ID
    objective: str = Field(min_length=1, max_length=4096, pattern=r"\S")
    inventory: tuple[c.Hash, ...] = Field(min_length=1, max_length=3)


def identify(person, key):
    return uuid5(
        person.actor,
        digest([str(person.scope.tenant), str(person.scope.property), str(key)]),
    )


def checked(engine):
    root = gate(engine)
    with engine.connect() as cx:
        check(
            cx.exec_driver_sql(
                "select current_database(),current_setting('data_directory'),inet_server_addr(),current_setting('listen_addresses'),current_user"
            ).one()
            == ("sga_test_g", str(root / "data"), None, "", "synthetic"),
            "unauthorized",
        )


def bootstrap(engine):
    """Disposable auxiliary storage, deliberately outside migration history."""
    checked(engine)
    with engine.begin() as cx:
        cx.exec_driver_sql("""create table if not exists fixture_custody(
        workflow uuid primary key, owner_id uuid not null,
        checksum text not null, payload bytea not null check(octet_length(payload) between 1 and 4194304))""")


def persist(cx, s, replay):
    raw = s.custody
    params = {
        "w": s.ctx.workflow_id,
        "a": s.batch.items[0].actor,
        "h": sha256(raw).hexdigest(),
        "b": raw,
    }
    if replay:
        check(
            cx.scalar(
                text(
                    "select 1 from fixture_custody where workflow=:w and owner_id=:a and checksum=:h and payload=:b"
                ),
                params,
            ),
            "idempotency_conflict",
        )
    else:
        cx.execute(text("insert into fixture_custody values(:w,:a,:h,:b)"), params)


def parse(raw):
    check(type(raw) is bytes and 0 < len(raw) <= 16384, "invalid_request")
    json.loads(raw, object_pairs_hook=unique_fields)
    q = Provision.model_validate_json(raw)
    check(
        not INJECTION.search(q.objective)
        and not any(
            x in q.objective.lower()
            for x in ("://", "../", "/users/", "/private/", "/etc/", "\\", "\x00")
        ),
        "invalid_request",
    )
    check(len(set(q.inventory)) == len(q.inventory), "invalid_evidence")
    return q


class Boundary:
    """Construct from a trusted synthetic account directory, policy and budget template."""

    def __init__(
        self,
        engine,
        *,
        accounts,
        people,
        owner,
        accountant,
        context,
        shared,
        clock,
        permits,
    ):
        checked(engine)
        self.engine = engine
        self.accounts = accounts
        self.people = people
        self.owner = owner
        self.accountant = accountant
        self.context = context
        self.shared = shared
        self.clock = clock
        self.permits = permits

    def authenticate(self, handle, review=False):
        checked(self.engine)
        check(
            type(handle) is object
            and handle in self.accounts
            and handle in self.people,
            "unauthorized",
        )
        now = self.clock()
        person = self.people[handle]
        account = self.accounts[handle]
        owner = self.people[self.owner]
        check(
            type(account) is Account
            and not account.revoked
            and person.authenticated
            and person.issued <= now < min(person.expires, account.expires_at)
            and account.session_id == person.session
            and account.account == person.actor
            and account.policy == person.policy == owner.policy
            and account.owner == owner.actor
            and account.scope == person.scope == owner.scope == self.context.scope,
            "unauthorized",
        )
        if review:
            # A reviewer cannot act on a suspended owner's behalf.
            self.authenticate(self.owner)
            check(
                person.role == "reviewer"
                and "reviewer" in account.roles
                and person.actor != owner.actor,
                "unauthorized",
            )
        else:
            check(
                handle is self.owner
                and "owner" in account.roles
                and person.role in ("analyst", "admin"),
                "unauthorized",
            )
        return owner

    def build(self, q, payloads, owner):
        scope = owner.scope
        check(
            (q.tenant, q.property) == (scope.tenant, scope.property), "forbidden_scope"
        )
        w = identify(owner, q.key)
        check(
            type(payloads) is tuple and len(payloads) == len(q.inventory),
            "invalid_evidence",
        )
        check(
            all(type(p) is bytes and 0 < len(p) <= 1048576 for p in payloads),
            "invalid_evidence",
        )
        ctx = updated(self.context, workflow_id=w, budget=None, inventory=())
        ctx = updated(ctx, budget=updated(self.context.budget, **ctx.base("budget")))
        sessions = []
        permits = []
        for v, (key, raw) in enumerate(zip(q.inventory, payloads), 1):
            permit = self.permits.get(key)
            check(
                type(permit) is SourcePermit
                and permit.scope == scope
                and permit.workflow == w
                and permit.observed == ctx.clock <= self.clock() < permit.expires
                and key == permit.checksum == sha256(raw).hexdigest(),
                "invalid_evidence",
            )
            SourcePermit.model_validate_json(permit.model_dump_json())
            permits.append(
                permit.model_dump(
                    mode="json", exclude=set() if permit.priorities else {"priorities"}
                )
            )
            json.loads(raw, object_pairs_hook=unique_fields)
            vault = Vault(ctx, raw)
            if permit.priorities:
                from .investigation import OBJECTIVE

                check(q.objective.strip().casefold() == OBJECTIVE, "invalid_evidence")
                dataset = vault.resolve(vault.source, ctx, self.clock())
                check(dataset.crawl is not None, "invalid_evidence")
                validate_context(permit.priorities, dataset.crawl, permit.observed)
            ledger, batch, context = compose(
                self.engine,
                text=q.objective,
                context=ctx,
                vault=vault,
                principals=self.people,
                actor=self.owner,
                clock=self.clock,
                policy=owner.policy,
                shared=self.shared,
                revision=v,
            )
            session = Session(
                q.objective,
                context,
                ledger,
                batch,
                vault,
                self.owner,
                self.accountant,
                priorities=permit.priorities,
            )
            proposal(session, self.clock())
            sessions.append(session)
        body = encoded(
            {
                "request": q.model_dump(mode="json"),
                "policy": owner.policy,
                "registry": CapabilityRegistry.standard().digest,
                "session": str(owner.session),
                "permits": permits,
                "payloads": [p.decode("utf8") for p in payloads],
            }
        ).encode()
        check(len(body) <= 4194304, "invalid_evidence")
        from dataclasses import replace

        sessions[0] = replace(sessions[0], custody=body)
        return sessions

    def provision(self, handle, raw, payloads):
        try:
            owner = self.authenticate(handle)
            q = parse(raw)
            check(
                (q.tenant, q.property) == (owner.scope.tenant, owner.scope.property),
                "forbidden_scope",
            )
            if "conversion" in q.objective.lower():
                return failure("unsupported_objective")
            sessions = self.build(q, payloads, owner)
            first = sessions[0]
            if q.action == "preview":
                return api.Reply(
                    disposition="preview",
                    next_action="create",
                    proposal=proposal(first, self.clock()),
                )
            msg = api.Initialize(
                **binding(first).model_dump(),
                action="initialize",
                objective=q.objective,
                idempotency_key=q.key,
            )
            self.authenticate(handle)
            return OfflineService(*sessions).request(
                handle, msg.model_dump_json().encode()
            )
        except Rejected as e:
            return failure(
                str(e)
                if str(e)
                in (
                    "unauthorized",
                    "forbidden_scope",
                    "invalid_request",
                    "unsupported_objective",
                )
                else "invalid_evidence"
            )
        except (ValueError, TypeError, RecursionError, KeyError):
            return failure("invalid_request")
        except SQLAlchemyError:
            return failure("recovery_blocked")
        except Exception:  # noqa: BLE001 - redact transport errors
            return failure("internal_fault")

    def request(self, handle, raw):
        try:
            from .integration import REQUEST

            check(type(raw) is bytes and 0 < len(raw) <= 16384, "invalid_request")
            json.loads(raw, object_pairs_hook=unique_fields)
            msg = REQUEST.validate_json(raw)
            check(not isinstance(msg, (api.Initialize, api.Preview)), "invalid_request")
            reviewer = isinstance(msg, api.Review)
            owner = self.authenticate(handle, reviewer)
            check(
                (msg.tenant, msg.property)
                == (owner.scope.tenant, owner.scope.property),
                "forbidden_scope",
            )
            with self.engine.connect() as cx:
                row = cx.execute(
                    text(
                        "select payload,checksum from fixture_custody where workflow=:w and owner_id=:a"
                    ),
                    {"w": msg.workflow, "a": owner.actor},
                ).first()
            check(
                row and sha256(row.payload).hexdigest() == row.checksum,
                "recovery_blocked",
            )
            pack = json.loads(row.payload)
            q = Provision.model_validate_json(encoded(pack["request"]))
            check(
                identify(owner, q.key) == msg.workflow and q.action == "create",
                "recovery_blocked",
            )
            sessions = self.build(q, tuple(x.encode() for x in pack["payloads"]), owner)
            check(sessions[0].custody == row.payload, "recovery_blocked")
            self.authenticate(handle, reviewer)
            return OfflineService(*sessions).request(handle, raw)
        except Rejected as e:
            return failure(
                str(e)
                if str(e)
                in (
                    "unauthorized",
                    "forbidden_scope",
                    "invalid_request",
                    "invalid_evidence",
                )
                else "recovery_blocked"
            )
        except (ValueError, TypeError, RecursionError):
            return failure("invalid_request")
        except Exception:  # noqa: BLE001 - redact transport errors
            return failure("recovery_blocked")
