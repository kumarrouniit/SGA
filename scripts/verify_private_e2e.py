"""Verify real HTTPS/auth/database/audit integration using a disposable cluster.

Requires local PostgreSQL tools. --live-crawl additionally contacts Guava Trees
through the production crawler (one page, depth zero). No operator data is used.
"""

import argparse
import asyncio
import json
import os
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from threading import BoundedSemaphore
from uuid import UUID, uuid4

import httpx
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from sga.auth.service import AuthService
from sga.config import Settings
from sga.database import Database
from sga.database.models import PropertyHost

ROOT = Path(__file__).resolve().parents[1]


def verify(
    output: Path,
    live_crawl: bool,
    browser_qa: bool = False,
    keyword_research: bool = False,
    full_site: bool = False,
    automatic: bool = False,
    website_url: str | None = None,
) -> None:
    for tool in ("initdb", "pg_ctl"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"Required local PostgreSQL tool unavailable: {tool}")
    cert = Path.home() / ".config/sga/local-tls/localhost-cert.pem"
    context = ssl.create_default_context(cafile=str(cert))
    password = (
        "Disposable-browser-test-pass-2026" if browser_qa else secrets.token_urlsafe(32)
    )
    origin = ("http" if browser_qa else "https") + "://127.0.0.1:8443"
    result = {"checks": {}, "synthetic_audit": None, "live_audit": None}
    checks = result["checks"]
    with tempfile.TemporaryDirectory(
        prefix="sga-e2e-", dir="/private/tmp"
    ) as directory:
        work = Path(directory)
        data = work / "data"
        log = (work / "verification.log").open("w")
        server = None
        cluster_started = False

        def run(*args):
            subprocess.run(args, check=True, stdout=log, stderr=log, cwd=ROOT)

        database_url = (
            "postgresql+psycopg://sga_e2e_owner@/sga_test_private_e2e"
            f"?host={directory}&port=55441"
        )
        settings = Settings(
            _env_file=None,
            database_url=database_url,
            auth_allowed_hosts=["127.0.0.1:8443"],
            auth_allowed_origins=[origin],
            auth_cookie_secure=not browser_qa,
            auth_allow_insecure_dev=browser_qa,
        )

        async def prepare():
            database = Database(settings)
            service = AuthService(database, settings, BoundedSemaphore(2))
            try:
                await service.bootstrap_admin("e2e-admin", "Disposable E2E", password)
                login = await service.login("e2e-admin", password)
                property_id = await service.provision_property(
                    login.principal, "Disposable Guava Trees audit", "guavatrees.com"
                )
                await service.create_account(
                    login.principal,
                    "e2e-unassigned",
                    "Unassigned test operator",
                    "operator",
                    password,
                )
                # Test fixture: both production-approved aliases belong to the
                # same disposable property. No live operator records are edited.
                async with database.transaction() as session:
                    session.add(
                        PropertyHost(
                            property_id=property_id, hostname="www.guavatrees.com"
                        )
                    )
                await service.logout(login.principal)
            finally:
                await database.dispose()

        async def revoke():
            database = Database(settings)
            service = AuthService(database, settings, BoundedSemaphore(2))
            try:
                login = await service.login("e2e-admin", password)
                await service.revoke_property(login.principal, "guavatrees.com")
                if website_url:
                    from urllib.parse import urlsplit

                    await service.revoke_property(
                        login.principal, urlsplit(website_url).hostname
                    )
                await service.logout(login.principal)
            finally:
                await database.dispose()

        try:
            run(
                "initdb",
                "-D",
                str(data),
                "-A",
                "trust",
                "-U",
                "sga_e2e_owner",
                "--no-locale",
                "--encoding=UTF8",
            )
            run(
                "pg_ctl",
                "-D",
                str(data),
                "-l",
                str(work / "postgres.log"),
                "-o",
                f"-c listen_addresses='' -c unix_socket_directories='{directory}' -p 55441",
                "-w",
                "start",
            )
            cluster_started = True
            engine = create_engine(
                database_url.replace("/sga_test_private_e2e?", "/postgres?"),
                isolation_level="AUTOCOMMIT",
            )
            try:
                with engine.connect() as connection:
                    connection.execute(text("CREATE DATABASE sga_test_private_e2e"))
            finally:
                engine.dispose()
            # Inject the test connection: never consult an operator migration URL.
            engine = create_engine(database_url)
            try:
                with engine.begin() as connection:
                    config = Config(str(ROOT / "alembic.ini"))
                    config.attributes["connection"] = connection
                    command.upgrade(config, "head")
            finally:
                engine.dispose()
            asyncio.run(prepare())
            env = {
                **os.environ,
                "SGA_DATABASE_URL": database_url,
                "SGA_AUTH_ALLOWED_HOSTS": '["127.0.0.1:8443"]',
                "SGA_AUTH_ALLOWED_ORIGINS": json.dumps([origin]),
                "SGA_AUTH_COOKIE_SECURE": "false" if browser_qa else "true",
                "SGA_AUTH_ALLOW_INSECURE_DEV": "true" if browser_qa else "false",
                "SGA_COORDINATION_LOCK_FILE": str(work / "worker.lock"),
                "SGA_CRAWLER_ENABLED": "true",
                "WEB_CONCURRENCY": "1",
            }
            launch = (
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "sga.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8443",
                    "--no-proxy-headers",
                ]
                if browser_qa
                else [sys.executable, "scripts/run_private.py", "--port", "8443"]
            )
            server = subprocess.Popen(
                launch,
                cwd=ROOT,
                env=env,
                stdout=log,
                stderr=log,
            )
            with httpx.Client(
                base_url=origin,
                verify=context,
                trust_env=False,
                headers={"Origin": origin},
                timeout=120,
            ) as client:
                for _ in range(100):
                    if server.poll() is not None:
                        raise RuntimeError(
                            "Isolated HTTPS server stopped during startup"
                        )
                    try:
                        if client.get("/health").status_code == 200:
                            break
                    except httpx.ConnectError:
                        pass
                    time.sleep(0.1)
                else:
                    raise RuntimeError("HTTPS startup timed out")

                def expect(name, response, status):
                    if response.status_code != status:
                        raise RuntimeError(
                            f"{name}: HTTP {response.status_code}, expected {status}"
                        )
                    checks[name] = "passed"

                expect(
                    "unauthenticated_denied", client.get("/api/v1/auth/session"), 401
                )
                login = client.post(
                    "/api/v1/auth/login",
                    json={"login_name": "e2e-admin", "password": password},
                )
                expect("login", login, 200)
                cookies = login.headers.get_list("set-cookie")
                assert browser_qa or any(
                    "__Host-sga_session=" in value
                    and "HttpOnly" in value
                    and "Secure" in value
                    and "SameSite=strict" in value
                    for value in cookies
                )
                checks[
                    "dev_session_cookie" if browser_qa else "secure_session_cookie"
                ] = "passed"
                expect("authenticated_session", client.get("/api/v1/auth/session"), 200)
                evidence = {
                    "requested_url": "https://guavatrees.com/",
                    "request_count": 0,
                    "elapsed_ms": 0,
                    "completed_at": "2026-10-30T10:00:00Z",
                    "failures": [],
                    "pages": [
                        {
                            "final_url": "https://guavatrees.com/",
                            "http_status": 404,
                            "headings": [],
                            "meta_robots": [],
                            "internal_links": [],
                            "outbound_links": [],
                            "images": [],
                            "main_text": "",
                            "word_count": 0,
                            "fetched_at": "2026-10-30T10:00:00Z",
                            "content_fingerprint": "a" * 64,
                        }
                    ],
                }
                expect(
                    "missing_csrf_denied",
                    client.post("/api/v1/seo/audit", json={"crawl_evidence": evidence}),
                    403,
                )
                client.headers["X-CSRF-Token"] = client.cookies[
                    "sga_csrf_dev" if browser_qa else "__Host-sga_csrf"
                ]
                response = client.post(
                    "/api/v1/seo/audit", json={"crawl_evidence": evidence}
                )
                expect("synthetic_saved_evidence_audit", response, 200)
                audit = response.json()
                assert audit["status"] == "completed" and audit["pages_collected"] == 1
                assert audit["technical"]["findings"]
                assert all(
                    audit[name] is not None
                    for name in (
                        "technical",
                        "onpage",
                        "links",
                        "keywords",
                        "content",
                        "structured",
                    )
                )
                result["synthetic_audit"] = audit
                expect("dashboard_page", client.get("/"), 200)
                expect("dashboard_script", client.get("/dashboard.js"), 200)
                assert (
                    "frame-ancestors 'none'"
                    in client.get("/").headers["content-security-policy"]
                )
                expect("assigned_properties", client.get("/api/v1/properties"), 200)
                response = client.post(
                    "/api/v1/audit-runs", json={"crawl_evidence": evidence}
                )
                expect("durable_audit_accepted", response, 202)
                durable_id = response.json()["run_id"]
                for _ in range(100):
                    saved = client.get("/api/v1/audit-runs/" + durable_id)
                    if saved.json()["status"] != "running":
                        break
                    time.sleep(0.1)
                assert saved.json()["status"] == "completed", saved.text
                assert saved.json()["report"]["technical"]["findings"]
                assert saved.headers["cache-control"] == "no-store"
                checks["durable_report_saved"] = "passed"
                markdown = client.get("/api/v1/audit-runs/" + durable_id + "/markdown")
                assert markdown.status_code == 200
                assert markdown.headers["content-type"].startswith("text/markdown")
                assert markdown.headers["cache-control"] == "no-store"
                assert "attachment;" in markdown.headers["content-disposition"]
                assert "# SGA SEO audit report" in markdown.text
                assert "## Technical" in markdown.text
                assert len(markdown.content) < 1_000_000
                assert "Prioritized action plan" in markdown.text
                view = client.get("/api/v1/audit-runs/" + durable_id + "/view")
                assert view.status_code == 200 and view.json()["report"]["action_plan"]
                assert (
                    client.get(
                        "/api/v1/audit-runs/" + durable_id + "/actions.csv"
                    ).status_code
                    == 200
                )
                checks["compact_view_action_plan_csv"] = "passed"
                checks["markdown_export"] = "passed"
                with httpx.Client(
                    base_url=origin,
                    verify=context,
                    trust_env=False,
                    headers={"Origin": origin},
                    timeout=30,
                ) as other:
                    assert (
                        other.post(
                            "/api/v1/auth/login",
                            json={"login_name": "e2e-unassigned", "password": password},
                        ).status_code
                        == 200
                    )
                    assert other.get("/api/v1/audit-runs").json() == []
                    assert (
                        other.get(
                            "/api/v1/audit-runs/" + durable_id + "/markdown"
                        ).status_code
                        == 404
                    )
                    assert (
                        other.get(
                            "/api/v1/audit-runs/" + durable_id + "/view"
                        ).status_code
                        == 404
                    )
                    assert (
                        other.get(
                            "/api/v1/audit-runs/" + durable_id + "/actions.csv"
                        ).status_code
                        == 404
                    )
                    checks["unassigned_markdown_export_denied"] = "passed"
                    assert other.get("/api/v1/properties").json() == []
                    assert (
                        other.get("/api/v1/audit-runs/" + durable_id).status_code == 404
                    )
                    other.headers["X-CSRF-Token"] = other.cookies[
                        "sga_csrf_dev" if browser_qa else "__Host-sga_csrf"
                    ]
                    assert (
                        other.post(
                            "/api/v1/audit-runs", json={"crawl_evidence": evidence}
                        ).status_code
                        == 403
                    )
                    if keyword_research:
                        assert (
                            other.post(
                                "/api/v1/audit-runs/" + durable_id + "/research"
                            ).status_code
                            == 404
                        )
                        checks["unassigned_research_source_denied"] = "passed"
                    other.post("/api/v1/auth/logout")
                checks["unassigned_operator_history_denied"] = "passed"
                assert (
                    client.get("/api/v1/audit-runs?limit=1").json()[0]["run_id"]
                    == durable_id
                )
                assert client.get("/api/v1/audit-runs?limit=1&offset=1").json() == []

                modules = client.get("/api/v1/modules")
                assert modules.status_code == 200 and len(modules.json()) == 10
                checks["ten_specialists_in_catalog"] = "passed"
                specialist = {
                    "module": "performance",
                    "requested_url": "https://guavatrees.com/",
                    "evidence": {"requested_url": "https://guavatrees.com/"},
                }
                denied = {
                    **specialist,
                    "requested_url": "https://not-assigned.example/",
                }
                assert client.post("/api/v1/audit-runs", json=denied).status_code == 403
                checks["specialist_cross_property_denied"] = "passed"
                response = client.post("/api/v1/audit-runs", json=specialist)
                expect("specialist_durable_accepted", response, 202)
                specialist_id = response.json()["run_id"]
                for _ in range(100):
                    specialist_saved = client.get("/api/v1/audit-runs/" + specialist_id)
                    if specialist_saved.json()["status"] != "running":
                        break
                    time.sleep(0.1)
                assert specialist_saved.json()["status"] == "completed", (
                    specialist_saved.text
                )
                assert specialist_saved.json()["report"]["performance"] is not None
                checks["specialist_report_saved"] = "passed"

                if keyword_research:
                    assert next(
                        item for item in modules.json() if item["id"] == "research"
                    )["available"]
                    response = client.post(
                        "/api/v1/audit-runs/" + durable_id + "/research"
                    )
                    expect("research_run_accepted", response, 202)
                    research_id = response.json()["run_id"]
                    deadline = time.monotonic() + 45
                    while time.monotonic() < deadline:
                        research_saved = client.get(
                            "/api/v1/audit-runs/" + research_id
                        ).json()
                        if research_saved["status"] != "running":
                            break
                        time.sleep(0.2)
                    assert research_saved["status"] == "completed", research_saved
                    assert research_saved["report"]["source_run_id"] == durable_id
                    assert (
                        research_saved["report"]["research"]["contract_version"]
                        == "2.3"
                    )
                    checks["research_report_saved_with_lineage"] = "passed"

                # Simulate a row left running by an abrupt worker stop. Restart
                # must preserve completed reports and mark this row interrupted.
                interrupted_id = uuid4()
                engine = create_engine(database_url)
                try:
                    with engine.begin() as connection:
                        connection.execute(
                            text(
                                "INSERT INTO audit_runs (run_id,property_id,account_id,requested_url,status) "
                                "SELECT :id,property_id,account_id,requested_url,'running' FROM audit_runs WHERE run_id=:source"
                            ),
                            {"id": interrupted_id, "source": durable_id},
                        )
                finally:
                    engine.dispose()
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
                server = subprocess.Popen(
                    launch,
                    cwd=ROOT,
                    env=env,
                    stdout=log,
                    stderr=log,
                )
                for _ in range(200):
                    try:
                        if client.get("/health").status_code == 200:
                            break
                    except httpx.ConnectError:
                        pass
                    time.sleep(0.1)
                persisted = client.get("/api/v1/audit-runs/" + durable_id)
                assert persisted.json()["report"] == saved.json()["report"]
                assert (
                    client.get("/api/v1/audit-runs/" + str(interrupted_id)).json()[
                        "status"
                    ]
                    == "interrupted"
                )
                assert (
                    client.get("/api/v1/audit-runs/" + specialist_id).json()["report"]
                    == specialist_saved.json()["report"]
                )
                checks["specialist_history_survives_restart"] = "passed"
                if keyword_research:
                    assert (
                        client.get("/api/v1/audit-runs/" + research_id).json()["report"]
                        == research_saved["report"]
                    )
                    checks["research_report_survives_restart"] = "passed"
                checks["history_survives_restart"] = "passed"
                checks["interrupted_run_recovered"] = "passed"
                if automatic and not website_url:
                    response = client.post(
                        "/api/v1/audit-runs",
                        json={
                            "crawl_request": {
                                "url": "https://guavatrees.com/",
                                "max_pages": 1,
                                "max_depth": 0,
                            },
                            "automatic_specialists": True,
                        },
                    )
                    assert response.status_code == 202, response.text
                    automatic_id = response.json()["run_id"]
                    for _ in range(600):
                        automatic_saved = client.get(
                            "/api/v1/audit-runs/" + automatic_id
                        ).json()
                        if automatic_saved["status"] != "running":
                            break
                        time.sleep(1)
                    automatic_report = automatic_saved["report"]
                    assert automatic_report, automatic_saved
                    assert (
                        automatic_report["source_status"]["research"]["status"]
                        == "completed"
                    ), automatic_report["source_status"]
                    assert (
                        automatic_report["source_status"]["performance"]["status"]
                        == "completed"
                    ), automatic_report["source_status"]
                    for batch in automatic_report["research"]["batches"]:
                        child = client.get("/api/v1/audit-runs/" + batch["run_id"])
                        assert child.status_code == 200
                        assert child.json()["report"]["source_run_id"] == automatic_id
                        assert child.json()["report"]["research"]["foundation"]
                    export = client.get(
                        "/api/v1/audit-runs/" + automatic_id + "/markdown"
                    )
                    assert export.status_code == 200 and "## Research" in export.text
                    result["automatic_sources"] = {
                        "status": automatic_saved["status"],
                        "sources": automatic_report["source_status"],
                        "completed_modules": [
                            name
                            for name in (
                                "technical",
                                "onpage",
                                "links",
                                "keywords",
                                "content",
                                "structured",
                                "research",
                                "performance",
                                "competitors",
                                "backlinks",
                            )
                            if automatic_report.get(name)
                        ],
                    }
                    checks["automatic_live_collection_research_history_markdown"] = (
                        "passed"
                    )
                if full_site:
                    response = client.post(
                        "/api/v1/audit-runs",
                        json={
                            "crawl_request": {
                                "url": "https://guavatrees.com/",
                                "full_site": True,
                                "max_pages": 500,
                                "max_depth": 50,
                            }
                        },
                    )
                    assert response.status_code == 202, response.text
                    site_id = response.json()["run_id"]
                    for _ in range(1200):
                        site = client.get("/api/v1/audit-runs/" + site_id).json()
                        if site["status"] != "running":
                            break
                        time.sleep(1)
                    assert site["report"], site
                    result["full_site"] = {
                        "status": site["status"],
                        "specialist_failures": site["report"]["failures"],
                        "comparison_scope": site["report"]["site_comparisons"]["scope"],
                        "pages_compared": site["report"]["site_comparisons"][
                            "pages_compared"
                        ],
                        "global_findings": len(
                            site["report"]["site_comparisons"]["findings"]
                        ),
                        "pages": site["report"]["pages_collected"],
                        "coverage": site["report"]["coverage"],
                        "modules": [
                            name
                            for name in (
                                "technical",
                                "onpage",
                                "links",
                                "keywords",
                                "content",
                                "structured",
                            )
                            if site["report"].get(name)
                        ],
                    }
                    assert len(result["full_site"]["modules"]) == 6
                    assert not site["report"]["failures"], site["report"]["failures"]
                    comparison = site["report"]["site_comparisons"]
                    assert (
                        comparison["input_page_responses"]
                        == site["report"]["pages_collected"]
                    )
                    assert (
                        comparison["pages_compared"]
                        + comparison["non_successful_responses"]
                        + comparison["duplicate_successful_responses"]
                        == comparison["input_page_responses"]
                    )
                    assert site["report"]["pages_collected"] > 10
                    markdown = client.get("/api/v1/audit-runs/" + site_id + "/markdown")
                    assert markdown.status_code == 200
                    assert len(markdown.content) < 1_000_000
                    assert "## Broken internal links" in markdown.text
                    assert "## Action register" in markdown.text
                    assert "Download Actions CSV" not in markdown.text
                    output.with_suffix(".md").write_text(markdown.text)
                    assert all(
                        row["processed_page_responses"]
                        == site["report"]["pages_collected"]
                        for row in site["report"]["coverage"]["modules"].values()
                    )
                    assert site["report"]["coverage"]["robots_policies"]
                    assert site["report"]["coverage"]["sitemap_documents"]
                    result["full_site"]["markdown_bytes"] = len(markdown.content)
                    checks["full_site_durable_audit_and_markdown"] = "passed"
                if live_crawl:
                    response = client.post(
                        "/api/v1/seo/audit",
                        json={
                            "crawl_request": {
                                "url": "https://guavatrees.com/",
                                "max_pages": 1,
                                "max_depth": 0,
                            }
                        },
                    )
                    result["live_http_status"] = response.status_code
                    if response.status_code == 200:
                        result["live_audit"] = response.json()
                        checks["live_crawl_audit"] = (
                            "passed"
                            if result["live_audit"]["pages_collected"] > 0
                            and result["live_audit"]["status"] == "completed"
                            else "incomplete"
                        )
                    else:
                        checks["live_crawl_audit"] = "failed"
                if website_url:
                    expect(
                        "unenrolled_public_host_denied",
                        client.post(
                            "/api/v1/seo/audit",
                            json={
                                "crawl_request": {
                                    "url": website_url,
                                    "max_pages": 1,
                                    "max_depth": 0,
                                }
                            },
                        ),
                        403,
                    )
                    enrollment = {
                        "url": website_url,
                        "display_name": "Disposable adaptive website",
                    }
                    created = client.post("/api/v1/properties", json=enrollment)
                    expect("public_website_enrollment", created, 201)
                    expect(
                        "duplicate_host_conflict",
                        client.post("/api/v1/properties", json=enrollment),
                        409,
                    )
                    enrolled_id = created.json()["property_id"]
                    entry = next(
                        p
                        for p in client.get("/api/v1/properties").json()
                        if p["property_id"] == enrolled_id
                    )
                    assert len(entry["hosts"]) == 2
                    start = client.post(
                        "/api/v1/audit-runs",
                        json={
                            "automatic_specialists": automatic,
                            "crawl_request": {
                                "url": website_url,
                                "full_site": True,
                                "max_pages": 12,
                                "max_depth": 4,
                            },
                        },
                    )
                    expect("adaptive_audit_started", start, 202)
                    adaptive_id = start.json()["run_id"]
                    for _ in range(600):
                        saved = client.get("/api/v1/audit-runs/" + adaptive_id).json()
                        if saved["status"] != "running":
                            break
                        time.sleep(1)
                    report = saved["report"]
                    assert report and report["pages_collected"] > 10
                    assert not report["failures"] or all(
                        f["module"] in {"competitors", "backlinks"}
                        for f in report["failures"]
                    ), report.get("failures")
                    assert all(
                        report.get(name)
                        for name in (
                            "technical",
                            "onpage",
                            "links",
                            "keywords",
                            "content",
                            "structured",
                        )
                    )
                    profile = report["site_profile"]
                    assert profile["website_type"] != "unknown" and profile["evidence"]
                    view = client.get("/api/v1/audit-runs/" + adaptive_id + "/view")
                    assert view.status_code == 200
                    assert view.json()["report"]["site_profile"] == profile
                    actions = view.json()["report"]["action_plan"]["actions"]
                    assert actions and all(a.get("priority_reason") for a in actions)
                    markdown = client.get(
                        "/api/v1/audit-runs/" + adaptive_id + "/markdown"
                    )
                    assert (
                        markdown.status_code == 200
                        and "Website type and audit focus" in markdown.text
                    )
                    assert profile["website_type"] in markdown.text
                    assert (
                        client.get(
                            "/api/v1/audit-runs/" + adaptive_id + "/actions.csv"
                        ).status_code
                        == 200
                    )
                    if automatic:
                        assert report.get("research") and report.get("performance")
                    with httpx.Client(
                        base_url=origin,
                        verify=context,
                        trust_env=False,
                        headers={"Origin": origin},
                    ) as outsider:
                        assert (
                            outsider.post(
                                "/api/v1/auth/login",
                                json={
                                    "login_name": "e2e-unassigned",
                                    "password": password,
                                },
                            ).status_code
                            == 200
                        )
                        outsider.headers["X-CSRF-Token"] = outsider.cookies[
                            "__Host-sga_csrf"
                        ]
                        assert (
                            outsider.post(
                                "/api/v1/properties", json=enrollment
                            ).status_code
                            == 403
                        )
                        assert (
                            outsider.get(
                                "/api/v1/audit-runs/" + adaptive_id + "/view"
                            ).status_code
                            == 404
                        )
                        assert (
                            outsider.post(
                                "/api/v1/seo/audit",
                                json={"crawl_request": {"url": website_url}},
                            ).status_code
                            == 403
                        )
                    output.with_suffix(".md").write_text(markdown.text)
                    result["adaptive_website"] = {
                        "url": website_url,
                        "pages_collected": report["pages_collected"],
                        "profile": profile,
                        "coverage": report["coverage"]["modules"],
                        "global_pages_compared": report["site_comparisons"][
                            "pages_compared"
                        ],
                        "source_status": report.get("source_status", {}),
                        "markdown_bytes": len(markdown.content),
                        "grouped_actions": len(actions),
                    }
                    checks["adaptive_public_website_audit_exports_and_isolation"] = (
                        "passed"
                    )

                async def seed_grouped_history():
                    from datetime import UTC, datetime, timedelta

                    from sga.database.models import AuditRun, Property

                    database = Database(settings)
                    try:
                        async with database.transaction() as session:
                            source = await session.get(AuditRun, UUID(durable_id))
                            parent = AuditRun(
                                property_id=source.property_id,
                                account_id=source.account_id,
                                requested_url="https://guavatrees.com/",
                                status="completed",
                                run_kind="website",
                                created_at=datetime.now(UTC) - timedelta(days=1),
                                report_json={"full_site": True},
                            )
                            session.add(parent)
                            await session.flush()
                            children = []
                            for index in range(2):
                                child = AuditRun(
                                    property_id=source.property_id,
                                    account_id=source.account_id,
                                    requested_url=f"https://guavatrees.com/batch-{index}",
                                    status="completed",
                                    run_kind="research_batch",
                                    parent_run_id=parent.run_id,
                                )
                                session.add(child)
                                await session.flush()
                                children.append(str(child.run_id))
                            hidden = Property(
                                display_name="Unassigned grouping isolation fixture",
                                state="active",
                                registered_by_account_id=source.account_id,
                                approved_by_account_id=source.account_id,
                                approved_at=datetime.now(UTC),
                            )
                            session.add(hidden)
                            await session.flush()
                            bad = AuditRun(
                                property_id=hidden.property_id,
                                account_id=source.account_id,
                                requested_url="https://hidden.example/",
                                status="completed",
                                run_kind="research_batch",
                                parent_run_id=parent.run_id,
                            )
                            session.add(bad)
                            await session.flush()
                            return str(parent.run_id), children, str(bad.run_id)
                    finally:
                        await database.dispose()

                group_id, child_ids, hidden_child = asyncio.run(seed_grouped_history())
                first = client.get("/api/v1/audit-runs?limit=1").json()
                roots = client.get("/api/v1/audit-runs?limit=100").json()
                assert first[0] == roots[0] and first[0]["run_kind"] == "website"
                website_roots = [r for r in roots if r["run_kind"] == "website"]
                assert roots[: len(website_roots)] == website_roots
                assert [r["created_at"] for r in website_roots] == sorted(
                    (r["created_at"] for r in website_roots), reverse=True
                )
                assert next(r for r in roots if r["run_id"] == group_id)["child_count"] == 2
                assert not set(child_ids).intersection(r["run_id"] for r in roots)
                assert all(r["parent_run_id"] is None for r in roots)
                children = client.get(
                    "/api/v1/audit-runs/" + group_id + "/children"
                ).json()
                assert {r["run_id"] for r in children} == set(child_ids)
                assert (
                    len(
                        client.get(
                            "/api/v1/audit-runs/"
                            + group_id
                            + "/children?limit=1&offset=1"
                        ).json()
                    )
                    == 1
                )
                assert (
                    client.get("/api/v1/audit-runs/" + hidden_child).status_code == 404
                )
                assert (
                    client.get(
                        "/api/v1/audit-runs/" + str(uuid4()) + "/children"
                    ).status_code
                    == 404
                )
                checks["website_first_paginated_history_and_nested_batch_isolation"] = (
                    "passed"
                )
                if browser_qa:
                    print(
                        "Browser QA ready at http://127.0.0.1:8443; synthetic test account only.",
                        flush=True,
                    )
                    for _ in range(600):
                        if Path("/private/tmp/sga-browser-qa-done").exists():
                            break
                        time.sleep(1)
                asyncio.run(revoke())
                expect(
                    "revoked_report_denied",
                    client.get("/api/v1/audit-runs/" + durable_id),
                    404,
                )
                assert client.get("/api/v1/audit-runs").json() == []
                assert (
                    client.get(
                        "/api/v1/audit-runs/" + group_id + "/children"
                    ).status_code
                    == 404
                )
                checks["revoked_history_hidden"] = "passed"
                expect(
                    "revoked_property_denied",
                    client.post("/api/v1/seo/audit", json={"crawl_evidence": evidence}),
                    403,
                )
                logout = client.post("/api/v1/auth/logout")
                if logout.status_code not in (200, 204):
                    raise RuntimeError(f"logout: HTTP {logout.status_code}")
                checks["logout"] = "passed"
                expect(
                    "session_rejected_after_logout",
                    client.get("/api/v1/auth/session"),
                    401,
                )
        finally:
            if server is not None:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
            if cluster_started:
                run("pg_ctl", "-D", str(data), "-m", "fast", "-w", "stop")
            log.close()
    with output.open("x", encoding="utf-8") as report:
        json.dump(result, report, indent=2)
        report.write("\n")
    print(json.dumps(checks, indent=2))
    print(f"Verification report: {output.resolve()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live-crawl", action="store_true")
    parser.add_argument("--full-site", action="store_true")
    parser.add_argument("--automatic", action="store_true")
    parser.add_argument(
        "--website-url",
        help="Enroll and audit a new public HTTPS website in the disposable workspace",
    )
    parser.add_argument("--keyword-research", action="store_true")
    parser.add_argument(
        "--browser-qa",
        action="store_true",
        help="Isolated loopback HTTP development fixture for browser QA; never changes operator settings",
    )
    args = parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("output must be a new file in an existing directory")
    verify(
        args.output,
        args.live_crawl,
        args.browser_qa,
        args.keyword_research,
        args.full_site,
        args.automatic,
        args.website_url,
    )
