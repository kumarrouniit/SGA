import base64
import copy
import importlib.util
import json
import zlib
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4


def test_legacy_backfill_groups_compressed_batches_but_keeps_full_retries_at_top(
    monkeypatch,
):
    spec = importlib.util.spec_from_file_location(
        "history_migration", Path("migrations/versions/0005_audit_history_grouping.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    parent, child, retry, foreign = [uuid4() for _ in range(4)]
    property_id = uuid4()
    body = {"research": {"foundation": {}}, "source_run_id": str(parent)}
    reports = {
        parent: {"full_site": True, "keywords": {}},
        child: {
            "sga_storage_encoding": "zlib-base64-v1",
            "data": base64.b64encode(zlib.compress(json.dumps(body).encode())).decode(),
        },
        retry: {
            "full_site": True,
            "keywords": {"batches": []},
            "research": {},
            "source_run_id": str(parent),
        },
        foreign: body,
    }
    original = copy.deepcopy(reports)
    updates = {}

    class Connection:
        def execute(self, statement, params=None):
            sql = str(statement)
            if sql.startswith("SELECT run_id"):
                return SimpleNamespace(
                    all=lambda: [
                        (key, property_id if key != foreign else uuid4())
                        for key in reports
                    ]
                )
            if sql.startswith("SELECT report_json"):
                return SimpleNamespace(scalar=lambda: reports[params["id"]])
            if sql.startswith("UPDATE"):
                updates[params["id"]] = params

    class Operations:
        def get_bind(self):
            return Connection()

        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    monkeypatch.setattr(module, "op", Operations())
    module.upgrade()
    assert updates[parent]["kind"] == "website" and updates[parent]["parent"] is None
    assert (
        updates[child]["kind"] == "research_batch"
        and updates[child]["parent"] == parent
    )
    assert updates[retry]["kind"] == "website" and updates[retry]["parent"] is None
    assert updates[foreign]["kind"] == "audit" and updates[foreign]["parent"] is None
    assert reports == original
