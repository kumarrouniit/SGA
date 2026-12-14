"""Bounded local Lighthouse measurement in a fresh, disposable Chrome profile."""

import asyncio
import json
import logging
import os
import re
import shutil
import signal
import tempfile
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from sga.automatic_sources import SourceUnavailable
from sga.crawler.errors import DnsRejected, UrlRejected
from sga.crawler.urls import canonicalize_url, resolve_public_addresses
from sga.measurement_proxy import MeasurementProxy
from sga.performance.schemas import PerformanceAuditRequest, PerformanceEvidenceSource

logger = logging.getLogger(__name__)


class LighthouseTransientError(SourceUnavailable):
    """A fresh isolated measurement can recover a browser/trace failure."""


async def lighthouse_input(url, settings, *, run_id=None, diagnostics=None):
    if run_id is not None:
        run_id = UUID(str(run_id))
        if diagnostics is None:
            diagnostics = []
    url = canonicalize_url(url)
    from urllib.parse import urlsplit

    try:
        await resolve_public_addresses(urlsplit(url).hostname)
    except (DnsRejected, UrlRejected):
        raise SourceUnavailable(
            "Performance target failed public DNS validation."
        ) from None
    node, cli, chrome = (
        settings.lighthouse_node,
        settings.lighthouse_cli,
        settings.lighthouse_chrome,
    )
    if not all(path and path.is_file() for path in (node, cli, chrome)):
        raise SourceUnavailable(
            "Local Lighthouse is not installed or its executable paths are invalid."
        )
    # One recovery attempt, sharing the original total collection deadline.
    async with asyncio.timeout(150):
        for attempt in range(2):
            try:
                async with MeasurementProxy() as proxy:
                    return await _measure(
                        url, settings, proxy, node, cli, chrome, run_id, diagnostics
                    )
            except LighthouseTransientError:
                logger.warning(
                    "lighthouse_measurement_retry",
                    extra={
                        "retry_count": attempt,
                        "error_category": "browser_or_trace_failure",
                    },
                )
                if attempt:
                    raise
            except TimeoutError:
                if attempt:
                    raise
                logger.warning("lighthouse_attempt_timeout")


@contextmanager
def _retain_on_failure(work, settings, run_id, diagnostics):
    try:
        yield
    except (Exception, asyncio.CancelledError):
        if run_id is not None:
            try:
                run_directory = settings.lighthouse_diagnostics_root / str(run_id)
                run_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                saved = Path(tempfile.mkdtemp(prefix="attempt-", dir=run_directory))
                for name in (
                    "report.json",
                    "lighthouse.stdout.log",
                    "lighthouse.stderr.log",
                    "chrome.log",
                ):
                    source = work / name
                    if source.is_file():
                        shutil.copyfile(source, saved / name)
                diagnostics.append(
                    {"directory": str(saved), "files": sorted(p.name for p in saved.iterdir())}
                )
            except OSError:
                logger.error("lighthouse_diagnostics_save_failed")
                diagnostics.append({"error": "Lighthouse failure artifacts could not be saved."})
        raise


async def _measure(url, settings, proxy, node, cli, chrome, run_id, diagnostics):
    with (
        tempfile.TemporaryDirectory(prefix="sga-lighthouse-") as directory,
        ExitStack() as stack,
    ):
        work = Path(directory)
        stack.enter_context(_retain_on_failure(work, settings, run_id, diagnostics))
        output = work / "report.json"
        command = [
            str(node),
            str(cli),
            url,
            "--quiet",
            "--only-categories=performance",
            "--max-wait-for-load=35000",
            "--output=json",
            "--output-path=" + str(output),
            "--chrome-flags=--headless --no-first-run --no-default-browser-check --proxy-server=http://127.0.0.1:"
            + str(proxy.port)
            + " --proxy-bypass-list=<-loopback> --user-data-dir="
            + str(work / "profile"),
        ]
        stdout = stderr = asyncio.subprocess.DEVNULL
        extra_env = {}
        if run_id is not None:
            command.remove("--quiet")
            command[-1] += " --enable-logging"
            extra_env["CHROME_LOG_FILE"] = str(work / "chrome.log")
            stdout = stack.enter_context((work / "lighthouse.stdout.log").open("wb"))
            stderr = stack.enter_context((work / "lighthouse.stderr.log").open("wb"))
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=stdout,
            stderr=stderr,
            start_new_session=True,
            env={
                "PATH": str(node.parent) + ":/usr/bin:/bin:/usr/sbin:/sbin",
                "HOME": str(Path.home()),
                "CHROME_PATH": str(chrome),
                "TMPDIR": directory,
                **extra_env,
            },
        )
        try:
            async with asyncio.timeout(70):
                await process.wait()
        except (TimeoutError, asyncio.CancelledError):
            if process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGINT)
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(process.wait(), timeout=5)
                except TimeoutError:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    await process.wait()
            raise
        if not output.is_file() or output.stat().st_size > 16_000_000:
            raise LighthouseTransientError(
                f"Lighthouse produced no bounded report (exit {process.returncode})."
            )
        try:
            raw = json.loads(output.read_text())
            runtime = raw.get("runtimeError")
            if runtime or process.returncode != 0:
                code = (
                    runtime.get("code", "UNKNOWN")
                    if isinstance(runtime, dict)
                    else "PROCESS_EXIT"
                )
                if not isinstance(code, str) or not re.fullmatch(
                    r"[A-Z][A-Z0-9_]{0,63}", code
                ):
                    code = "UNKNOWN"
                raise LighthouseTransientError(
                    f"Lighthouse measurement failed ({code}; exit {process.returncode})."
                )
            score = raw.get("categories", {}).get("performance", {}).get("score")
            if type(score) not in (int, float) or not 0 <= score <= 1:
                raise LighthouseTransientError(
                    "Lighthouse did not produce a valid performance score."
                )
            final = canonicalize_url(raw["finalUrl"])
            completeness = "complete"
            if len(json.dumps(raw).encode()) > 240_000:
                keep = {
                    "largest-contentful-paint",
                    "interaction-to-next-paint",
                    "interactive",
                    "cumulative-layout-shift",
                    "server-response-time",
                    "first-contentful-paint",
                    "total-blocking-time",
                    "speed-index",
                }
                raw = {
                    k: v
                    for k, v in raw.items()
                    if k
                    in {
                        "requestedUrl",
                        "finalUrl",
                        "fetchTime",
                        "lighthouseVersion",
                        "configSettings",
                        "categories",
                    }
                } | {
                    "audits": {
                        k: v for k, v in raw.get("audits", {}).items() if k in keep
                    }
                }
                completeness = "truncated"
            source = PerformanceEvidenceSource(
                source_type="lighthouse_json",
                source_id="automatic-local-lighthouse-mobile",
                requested_url=url,
                audited_url=final,
                device_strategy="mobile",
                captured_at=datetime.now(UTC),
                source_version=raw.get("lighthouseVersion", "local Lighthouse"),
                raw_evidence=raw,
                completeness=completeness,
            )
            return PerformanceAuditRequest(requested_url=url, evidence_sources=[source])
        except UrlRejected:
            raise SourceUnavailable(
                "Lighthouse final URL is outside the authorized property."
            ) from None
        except (KeyError, TypeError, ValueError, AttributeError):
            raise SourceUnavailable(
                "Local Lighthouse evidence failed validation."
            ) from None
