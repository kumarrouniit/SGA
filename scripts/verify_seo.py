"""Run the SEO suite and require both live Anthropic smoke tests to pass."""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from sga.config import Settings

ROOT = Path(__file__).resolve().parents[1]
LIVE_TESTS = (
    (
        "SGA_RUN_CLAUDE_INTEGRATION",
        "tests/test_live_claude.py::test_live_claude_seo_analysis",
    ),
    (
        "SGA_RUN_CLAUDE_HAIKU_LIVE",
        "tests/test_live_claude_haiku.py::test_live_claude_haiku_low_effort_structured_seo_response",
    ),
)


def run_pytest(arguments, environment):
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rs", "--tb=short", *arguments],
        cwd=ROOT,
        env=environment,
        check=False,
    ).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-only", action="store_true", help="Run both live tests.")
    args = parser.parse_args()
    key = Settings(_env_file=ROOT / ".env").anthropic_api_key
    if not key or not key.get_secret_value().strip():
        parser.error("Configure ANTHROPIC_API_KEY before running SEO verification.")

    environment = dict(os.environ)
    environment.pop("ANTHROPIC_API_KEY", None)
    for flag, _ in LIVE_TESTS:
        environment.pop(flag, None)

    with TemporaryDirectory(prefix="sga-seo-verification-") as work:
        directory = Path(work)
        environment["SGA_COORDINATION_LOCK_FILE"] = str(directory / "worker.lock")
        results = []
        if not args.live_only:
            results.append(
                run_pytest(
                    [f"--deselect={node_id}" for _, node_id in LIVE_TESTS], environment
                )
            )
        for index, (flag, node_id) in enumerate(LIVE_TESTS):
            print(f"Running {node_id}", flush=True)
            result_path = directory / f"claude-{index}.xml"
            status = run_pytest(
                [f"--junitxml={result_path}", node_id],
                {**environment, flag: "1", "ANTHROPIC_API_KEY": key.get_secret_value()},
            )
            if status == 0:
                cases = ElementTree.parse(result_path).findall(".//testcase")
                if (
                    len(cases) != 1
                    or cases[0].get("name") != node_id.split("::", 1)[1]
                    or cases[0].find("skipped") is not None
                ):
                    print(f"Live test did not execute: {node_id}", file=sys.stderr)
                    status = 1
            results.append(status)
    return int(any(results))


if __name__ == "__main__":
    sys.exit(main())
