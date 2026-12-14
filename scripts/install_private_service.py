"""Install the private HTTPS launcher as a per-user macOS LaunchAgent."""

import os
import plistlib
import subprocess
import sys
from pathlib import Path

LABEL = "com.sga.private"


def main() -> None:
    if sys.platform != "darwin":
        raise SystemExit("This installer supports macOS only.")
    root = Path(__file__).resolve().parents[1]
    agents = Path.home() / "Library/LaunchAgents"
    logs = Path.home() / "Library/Logs/SGA"
    agents.mkdir(parents=True, exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name in ("service.log", "service-error.log"):
        path = logs / name
        path.touch(mode=0o600, exist_ok=True)
        path.chmod(0o600)
    target = agents / f"{LABEL}.plist"
    definition = {
        "Label": LABEL,
        "ProgramArguments": [
            str(root / ".venv/bin/python"),
            str(root / "scripts/run_private.py"),
            "--enable-crawler",
        ],
        "WorkingDirectory": str(root),
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 30,
        "ProcessType": "Background",
        "Umask": 0o077,
        "StandardOutPath": str(logs / "service.log"),
        "StandardErrorPath": str(logs / "service-error.log"),
    }
    content = plistlib.dumps(definition)
    if target.exists() and target.read_bytes() != content:
        raise SystemExit(
            f"Existing service definition differs; review {target} before replacing it."
        )
    with target.open("wb") as output:
        output.write(content)
    target.chmod(0o600)
    domain = f"gui/{os.getuid()}"
    service = f"{domain}/{LABEL}"
    loaded = (
        subprocess.run(
            ["launchctl", "print", service], capture_output=True, check=False
        ).returncode
        == 0
    )
    if not loaded:
        subprocess.run(["launchctl", "bootstrap", domain, str(target)], check=True)
    print(f"Installed {LABEL}; HTTPS endpoint: https://127.0.0.1:8000")
    print(f"Logs: {logs}")


if __name__ == "__main__":
    main()
