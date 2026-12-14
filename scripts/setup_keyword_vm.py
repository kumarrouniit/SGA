"""Install a versioned, credential-free keyword runtime in an existing local Lima VM."""

import argparse
import hashlib
import io
import json
import os
import plistlib
import shutil
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", default="sga-linux")
    parser.add_argument("--configure", action="store_true")
    parser.add_argument("--install-login-agent", action="store_true")
    args = parser.parse_args()
    lima = shutil.which("limactl")
    if not lima:
        raise SystemExit(
            "Install Lima and create the local VM before running this installer."
        )
    subprocess.run([lima, "start", args.instance], check=True)
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as bundle:
        paths = [ROOT / name for name in ("pyproject.toml", "uv.lock", "README.md")]
        paths += sorted((ROOT / "src").rglob("*.py"))
        for path in paths:
            if path.is_symlink():
                raise SystemExit(
                    "Source symlinks are not accepted by the worker installer"
                )
            info = bundle.gettarinfo(str(path), arcname=str(path.relative_to(ROOT)))
            info.mtime = 0
            with path.open("rb") as source:
                bundle.addfile(info, source)
    data = archive.getvalue()
    release = hashlib.sha256(data).hexdigest()[:20]
    install = r"""
import io,json,os,pathlib,subprocess,sys,tarfile
root=pathlib.Path.home()/'.local/share/sga-keyword-worker'
root.mkdir(parents=True,exist_ok=True,mode=0o700)
release=root/'releases'/sys.argv[1]
release.mkdir(parents=True,exist_ok=True,mode=0o700)
with tarfile.open(fileobj=io.BytesIO(sys.stdin.buffer.read()),mode='r:gz') as archive:
    archive.extractall(release,filter='data')
uv=pathlib.Path.home()/'.local/bin/uv'
subprocess.run([str(uv),'sync','--frozen','--no-dev','--python','3.12'],cwd=release,check=True,stdout=sys.stderr)
python=release/'.venv/bin/python'
subprocess.run([str(python),'-I','-c','from sga.keyword_research_v2.topic_intelligence_worker import IsolatedKeywordResearchSupervisor; IsolatedKeywordResearchSupervisor()._manager.probe()'],check=True)
link=root/'current.new'
link.unlink(missing_ok=True)
link.symlink_to(release,target_is_directory=True)
link.replace(root/'current')
print(json.dumps({'python':str(root/'current/.venv/bin/python'),'release':sys.argv[1]}))
"""
    completed = subprocess.run(
        [
            lima,
            "shell",
            "--workdir",
            "/tmp",
            args.instance,
            "--",
            "python3",
            "-c",
            install,
            release,
        ],
        input=data,
        stdout=subprocess.PIPE,
        check=True,
    )
    installed = json.loads(completed.stdout)
    if args.configure:
        path = ROOT / ".env"
        existing = path.read_text() if path.exists() else ""
        values = {
            "SGA_KEYWORD_WORKER_LIMA_INSTANCE": args.instance,
            "SGA_KEYWORD_WORKER_LIMA_EXECUTABLE": lima,
            "SGA_KEYWORD_WORKER_LIMA_PYTHON": installed["python"],
        }
        lines = [
            line
            for line in existing.splitlines()
            if line.split("=", 1)[0].strip() not in values
        ]
        lines.extend(key + "=" + json.dumps(value) for key, value in values.items())
        path.write_text("\n".join(lines) + "\n")
        path.chmod(0o600)
    if args.install_login_agent:
        target = Path.home() / "Library/LaunchAgents/com.sga.keyword-vm.plist"
        logs = Path.home() / "Library/Logs/SGA"
        logs.mkdir(parents=True, exist_ok=True, mode=0o700)
        definition = {
            "Label": "com.sga.keyword-vm",
            "ProgramArguments": [lima, "start", args.instance],
            "RunAtLoad": True,
            "ProcessType": "Background",
            "Umask": 0o077,
            "StandardOutPath": str(logs / "keyword-vm.log"),
            "StandardErrorPath": str(logs / "keyword-vm-error.log"),
        }
        content = plistlib.dumps(definition)
        if target.exists() and target.read_bytes() != content:
            raise SystemExit(
                "Existing keyword VM login service differs; review before replacing it."
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        target.chmod(0o600)
        domain = f"gui/{os.getuid()}"
        if subprocess.run(
            ["launchctl", "print", domain + "/com.sga.keyword-vm"],
            capture_output=True,
            check=False,
        ).returncode:
            subprocess.run(["launchctl", "bootstrap", domain, str(target)], check=True)
    print("Installed local keyword worker release " + installed["release"])
    print("Restart SGA to load the new worker configuration.")


if __name__ == "__main__":
    main()
