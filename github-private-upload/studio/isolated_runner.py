
"""Isolated diagnostic runner for AI Studio v0.44.

Only fixed, built-in probes are supported.
Untrusted AI-generated code cannot be submitted through this API.
"""

import hashlib
import json
import os
from pathlib import Path
import resource
import shutil
import signal
import subprocess
import tempfile
import time

MEMORY_LIMIT = 256 * 1024 * 1024
CPU_LIMIT = 3
WALL_LIMIT = 8
FILE_LIMIT = 1024 * 1024
OUTPUT_LIMIT = 16384

PROBES = {
    "smoke": (
        "import os, resource\n"
        "print('SANDBOX_OK')\n"
        "print('NETWORK_NS=' + os.readlink('/proc/self/ns/net'))\n"
        "print('MEMORY=' + str(resource.getrlimit(resource.RLIMIT_AS)[0]))\n"
        "print('CPU=' + str(resource.getrlimit(resource.RLIMIT_CPU)[0]))\n"
    ),
    "failure": "import sys\nsys.exit(7)\n",
    "timeout": "while True:\n    pass\n",
}


class IsolationError(RuntimeError):
    pass


def _limits():
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_LIMIT, CPU_LIMIT))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT, FILE_LIMIT))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _command(probe):
    if probe not in PROBES:
        raise IsolationError("UNKNOWN_PROBE")

    executable = shutil.which("bwrap")
    if not executable:
        raise IsolationError("BWRAP_UNAVAILABLE")

    if not Path("/usr/bin/python3").is_file():
        raise IsolationError("PYTHON_UNAVAILABLE")

    command = [
        executable,
        "--die-with-parent",
        "--new-session",
        "--unshare-user",
        "--unshare-pid",
        "--unshare-net",
        "--unshare-ipc",
        "--unshare-uts",
    ]

    for directory in ("/usr", "/lib", "/lib64", "/etc"):
        if Path(directory).exists():
            command.extend(["--ro-bind", directory, directory])

    command.extend([
        "--proc", "/proc",
        "--dev", "/dev",
        "--tmpfs", "/tmp",
        "--dir", "/work",
        "--chdir", "/work",
        "--clearenv",
        "--setenv", "HOME", "/work",
        "--setenv", "PATH", "/usr/bin:/bin",
        "--",
        "/usr/bin/python3",
        "-I",
        "-S",
        "-c",
        PROBES[probe],
    ])
    return command


def run_probe(probe, *, approved=False):
    """Execute only an approved built-in diagnostic probe."""

    if approved is not True:
        raise IsolationError("EXECUTION_NOT_APPROVED")

    command = _command(probe)
    host_network = os.readlink("/proc/self/ns/net")
    started = time.monotonic()

    with tempfile.TemporaryFile() as stdout:
        with tempfile.TemporaryFile() as stderr:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                preexec_fn=_limits,
                start_new_session=True,
                close_fds=True,
            )

            timed_out = False

            try:
                returncode = process.wait(timeout=WALL_LIMIT)
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                returncode = process.wait()

            stdout.seek(0)
            stderr.seek(0)

            out = stdout.read(OUTPUT_LIMIT + 1)
            err = stderr.read(OUTPUT_LIMIT + 1)

    output_truncated = (
        len(out) > OUTPUT_LIMIT or len(err) > OUTPUT_LIMIT
    )

    out = out[:OUTPUT_LIMIT].decode("utf-8", errors="replace")
    err = err[:OUTPUT_LIMIT].decode("utf-8", errors="replace")

    checks = {}

    if probe == "smoke":
        values = dict(
            line.split("=", 1)
            for line in out.splitlines()
            if "=" in line
        )

        checks = {
            "execution": "SANDBOX_OK" in out,
            "network_namespace": (
                bool(values.get("NETWORK_NS"))
                and values["NETWORK_NS"] != host_network
            ),
            "memory_limit": (
                values.get("MEMORY") == str(MEMORY_LIMIT)
            ),
            "cpu_limit": (
                values.get("CPU") == str(CPU_LIMIT)
            ),
        }

    passed = (
        not timed_out
        and returncode == 0
        and not output_truncated
        and (all(checks.values()) if checks else True)
    )

    return {
        "schema_version": 1,
        "probe": probe,
        "passed": passed,
        "timed_out": timed_out,
        "returncode": returncode,
        "duration_seconds": round(time.monotonic() - started, 3),
        "stdout": out,
        "stderr": err,
        "output_truncated": output_truncated,
        "checks": checks,
        "ai_code_executed": False,
    }


def save_report(directory, report):
    """Create a new private JSON report without overwriting."""

    directory = Path(directory)

    if directory.is_symlink():
        raise IsolationError("INVALID_REPORT_DIRECTORY")

    directory.mkdir(parents=True, exist_ok=True)

    payload = json.dumps(
        report,
        ensure_ascii=False,
        indent=2,
    ).encode("utf-8")

    if len(payload) > 65536:
        raise IsolationError("REPORT_TOO_LARGE")

    digest = hashlib.sha256(payload).hexdigest()[:16]
    filename = f"sandbox-{time.time_ns()}-{digest}.json"

    target = directory / filename
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW

    fd = os.open(target, flags, 0o600)

    with os.fdopen(fd, "wb") as handle:
        handle.write(payload)

    return target
