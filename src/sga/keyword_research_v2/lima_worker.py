"""Bounded local-VM transport; analysis retains the Linux systemd supervisor controls.

Only validated JSON is sent to a configured Lima guest. No host environment,
credentials or operator files are copied to the guest by this transport.
"""

import os
import re
import subprocess
import uuid
from pathlib import Path

from sga.keyword_research_v2.topic_intelligence_schemas import MAX_M103_RESPONSE_BYTES
from sga.keyword_research_v2.topic_intelligence_worker import (
    MAX_WORKER_ERROR_BYTES,
    MAX_WORKER_INPUT_BYTES,
    _read_worker_response,
    _SystemdUserManager,
    _worker_command,
    _worker_error,
)


class LimaSystemdManager(_SystemdUserManager):
    def __init__(self, instance: str, executable: str, python: str | None):
        super().__init__()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", instance):
            raise ValueError("Invalid Lima instance name")
        if (
            not Path(executable).is_absolute()
            or not python
            or not Path(python).is_absolute()
        ):
            raise ValueError("Lima executable and guest Python must use absolute paths")
        self.python = python
        # Never preserve the host environment in the guest or use a shell string.
        self.prefix = [executable, "shell", "--workdir", "/tmp", instance, "--"]
        self.systemctl = [*self.prefix, "systemctl", "--user", "--no-pager"]
        self.directory: str | None = None

    def _run(self, command, *, input_data=None, timeout=5):
        try:
            result = subprocess.run(
                [*self.prefix, *command],
                input=input_data,
                capture_output=True,
                timeout=timeout,
                check=False,
                env={
                    key: os.environ[key]
                    for key in ("HOME", "PATH", "USER", "LOGNAME", "TMPDIR", "LANG")
                    if key in os.environ
                },
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise _worker_error(
                "resource_enforcement_unavailable",
                "The local Linux keyword worker is unavailable. Start its configured Lima VM.",
            ) from exc
        if result.returncode:
            raise _worker_error(
                "resource_enforcement_unavailable",
                "The local Linux worker runtime is unavailable or incompatible. Check its installation.",
            )
        return result.stdout

    def probe(self):
        # Checks are inside the guest, never faked by claiming macOS has RLIMIT_AS.
        result = self._run(
            [
                self.python,
                "-I",
                "-c",
                (
                    "import platform,resource,subprocess;"
                    "from sga.keyword_research_v2.topic_intelligence_worker import WORKER_MEMORY_LIMIT_BYTES;"
                    "assert platform.system()=='Linux' and hasattr(resource,'RLIMIT_AS');"
                    "assert WORKER_MEMORY_LIMIT_BYTES==1073741824;"
                    "subprocess.run(['systemctl','--user','show-environment'],check=True,stdout=subprocess.DEVNULL);"
                    "print('sga-linux-worker-v1')"
                ),
            ]
        )
        if result.strip() != b"sga-linux-worker-v1":
            raise _worker_error(
                "resource_enforcement_unavailable",
                "Unexpected keyword worker handshake.",
            )

    def prepare(self, input_path: Path, output_path: Path):
        self.directory = "/tmp/sga-m103-" + uuid.uuid4().hex
        self._run(
            [
                self.python,
                "-I",
                "-c",
                (
                    "import os,pathlib,sys;"
                    "p=pathlib.Path(sys.argv[1]);os.mkdir(p,0o700);"
                    f"data=sys.stdin.buffer.read({MAX_WORKER_INPUT_BYTES + 1});"
                    f"assert len(data)<={MAX_WORKER_INPUT_BYTES};"
                    "(p/'input.json').write_bytes(data);(p/'input.json').chmod(0o600)"
                ),
                self.directory,
            ],
            input_data=input_path.read_bytes(),
        )
        return _worker_command(
            Path(self.directory) / "input.json",
            Path(self.directory) / "output.json",
            self.python,
        )

    def start(self, unit, command):
        # The existing manager verifies MemoryMax, no swap, runtime and cgroup kill.
        # TimeoutStartSec also bounds oneshot execution if the host disconnects.
        arguments = [
            *self.prefix,
            "systemd-run",
            "--user",
            "--no-pager",
            f"--unit={unit}",
            "--service-type=oneshot",
            "--no-block",
        ]
        from sga.keyword_research_v2.topic_intelligence_worker import (
            _SYSTEMD_PROPERTIES,
        )

        arguments += [
            f"--property={key}={value}" for key, value in _SYSTEMD_PROPERTIES.items()
        ]
        arguments += [
            "--property=TimeoutStartSec=30s",
            "--property=UMask=0077",
            "--property=RemainAfterExit=yes",
            "--",
            *command,
        ]
        self._run(arguments[len(self.prefix) :])

    def read_response(self, output_path):
        bound = MAX_M103_RESPONSE_BYTES + MAX_WORKER_ERROR_BYTES
        data = self._run(
            [
                self.python,
                "-I",
                "-c",
                (
                    "import pathlib,sys;"
                    "p=pathlib.Path(sys.argv[1])/'output.json';"
                    f"assert 0<p.stat().st_size<={bound};"
                    f"data=p.open('rb').read({bound + 1});assert len(data)<={bound};"
                    "sys.stdout.buffer.write(data)"
                ),
                self.directory,
            ]
        )
        if len(data) > bound:
            raise _worker_error(
                "oversized_output", "VM worker response exceeds its limit."
            )
        output_path.write_bytes(data)
        return _read_worker_response(output_path)

    def show(self, unit):
        # Use the same exact property verification as native Linux, plus the
        # oneshot startup deadline, which persists independently of the Mac API.
        from sga.keyword_research_v2.topic_intelligence_worker import (
            _SYSTEMD_SHOW_PROPERTIES,
        )

        result = self._run(
            [
                "systemctl",
                "--user",
                "--no-pager",
                "show",
                unit,
                *[f"--property={prop}" for prop in _SYSTEMD_SHOW_PROPERTIES],
                "--property=TimeoutStartUSec",
            ]
        )
        state = dict(
            line.split("=", 1) for line in result.decode().splitlines() if "=" in line
        )
        if (
            state.get("LoadState") != "not-found"
            and state.get("TimeoutStartUSec") != "30s"
        ):
            raise _worker_error(
                "resource_enforcement_unavailable",
                "The VM worker startup deadline is not enforced.",
            )
        return state

    def stop(self, unit):
        self._run(["systemctl", "--user", "stop", unit])

    def cleanup(self, unit):
        super().cleanup(unit)
        if self.directory:
            directory = self.directory
            self._run(
                [
                    self.python,
                    "-I",
                    "-c",
                    (
                        "import pathlib,shutil,sys;"
                        "p=pathlib.Path(sys.argv[1]);"
                        "assert p.parent==pathlib.Path('/tmp') and p.name.startswith('sga-m103-');"
                        "shutil.rmtree(p,ignore_errors=True)"
                    ),
                    directory,
                ]
            )
            self.directory = None
