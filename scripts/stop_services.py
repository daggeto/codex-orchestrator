"""Stop checkout-owned service listeners without project dependencies."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
DRAIN_POLL_SECONDS = 3


def probe(argv: list[str]) -> str:
    result = subprocess.run(argv, capture_output=True, text=True, timeout=5)
    # lsof and ps return 1 when the requested process/listener no longer exists.
    if result.returncode not in (0, 1) or result.stderr.strip():
        raise RuntimeError(f"Cannot inspect service: {result.stderr.strip() or argv[0]}")
    return result.stdout.strip()


def identity(pid: int) -> str:
    return probe(["ps", "-p", str(pid), "-o", "lstart="])


def belongs_to_checkout(pid: int, api: bool) -> bool:
    cwd = probe(["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"])
    directories = [Path(line[1:]).resolve() for line in cwd.splitlines() if line.startswith("n")]
    expected = ROOT if api else ROOT / "web"
    if expected not in directories:
        return False
    argv = shlex.split(probe(["ps", "-p", str(pid), "-o", "args="]))
    if api:
        return any(
            Path(arg).name == "orch" and "start" in argv[index + 1:]
            for index, arg in enumerate(argv)
        ) or any(argv[index:index + 3] == ["-m", "orchestrator", "start"] for index in range(len(argv)))
    return any(arg.endswith("/vite/bin/vite.js") or Path(arg).name == "vite" for arg in argv)


def port_number(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 65535:
        raise argparse.ArgumentTypeError("port must be between 1 and 65535")
    return number


def drain_request(port: int, method: str) -> dict | None:
    """Call the API's drain endpoint; None when this service has no drain support."""
    request = urllib.request.Request(f"http://127.0.0.1:{port}/api/service/drain", method=method,
                                     data=b"" if method != "GET" else None)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 405):
            return None
        raise RuntimeError(f"Drain request failed with HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        return None


def describe(entry: dict) -> str:
    title = entry.get("title") or entry.get("task_id") or "task"
    return f"{title} ({entry.get('workflow') or 'task'}: {entry.get('step')})"


def drain(port: int, timeout: int) -> None:
    """Pause new work and wait until no agent turn is running."""
    status = drain_request(port, "POST")
    if status is None:
        print("This API cannot drain; stopping running work now.", flush=True)
        return
    deadline = time.monotonic() + timeout
    shown: list[str] = []
    try:
        while status.get("active"):
            lines = [describe(entry) for entry in status["active"]]
            if lines != shown:
                print("Waiting for running agent work to finish (new work is paused):", flush=True)
                for line in lines:
                    print(f"  - {line}", flush=True)
                shown = lines
            if time.monotonic() >= deadline:
                drain_request(port, "DELETE")
                raise RuntimeError(
                    f"Agent work still running after {timeout // 60} min: {'; '.join(lines)}. "
                    "The service keeps running. Use make stop ARGS='--now' to stop anyway.")
            time.sleep(DRAIN_POLL_SECONDS)
            status = drain_request(port, "GET") or {}
    except KeyboardInterrupt:
        drain_request(port, "DELETE")
        raise RuntimeError("Stop cancelled; the service keeps running and accepts new work again.") from None
    waiting = status.get("waiting_for_you") or []
    if waiting:
        print(f"{len(waiting)} task(s) waiting for your answer will ask again after the restart.", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-port", type=port_number, default=8420)
    parser.add_argument("--web-port", type=port_number, default=5173)
    parser.add_argument("--preview-port", type=port_number, default=4173)
    parser.add_argument("--timeout", type=int, default=30, help="shutdown wait in seconds (default: 30)")
    parser.add_argument("--now", action="store_true",
                        help="stop immediately, interrupting running agent turns")
    parser.add_argument("--drain-timeout", type=int, default=900,
                        help="seconds to wait for running agent turns before giving up (default: 900)")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.drain_timeout <= 0:
        parser.error("--drain-timeout must be positive")
    for tool in ("lsof", "ps"):
        if not shutil.which(tool):
            raise RuntimeError(f"{tool} is required to identify service processes")

    services: dict[int, tuple[str, str]] = {}
    refused = False
    # Inspect every listener before sending any signals.
    for label, port, api in (("API", args.api_port, True), ("web", args.web_port, False),
                             ("preview", args.preview_port, False)):
        listeners = probe(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"])
        for pid in sorted({int(value) for value in listeners.split()}):
            started = identity(pid)
            if not started:
                continue
            if not belongs_to_checkout(pid, api):
                print(f"Refusing to stop PID {pid} on port {port}: not a verified {label} service for {ROOT}.", file=sys.stderr)
                refused = True
                continue
            services[pid] = (started, label)

    if not args.now and any(label == "API" for _, label in services.values()):
        drain(args.api_port, args.drain_timeout)

    pending = {}
    for pid, (started, label) in services.items():
        if identity(pid) != started:
            continue
        try:
            os.kill(pid, signal.SIGINT)
        except ProcessLookupError:
            continue
        print(f"Stopping {label} (PID {pid})…", flush=True)
        pending[pid] = started

    deadline = time.monotonic() + args.timeout
    while pending:
        pending = {pid: started for pid, started in pending.items() if identity(pid) == started}
        if not pending:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Shutdown timed out for PIDs {', '.join(map(str, pending))}; no force kill sent")
        time.sleep(0.2)
    if services:
        print("Service shutdown complete.")
    elif not refused:
        print("No services running on the selected ports.")
    return 1 if refused else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
