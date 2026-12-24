"""Seed and measure both sizes against a dedicated loopback demo backend."""
from __future__ import annotations

import argparse
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ops_acceptance_bench import NoRedirect
from ops_demo import ROOT, create, environment, lock_demo, reset


def wait_for_api(base: str, process: subprocess.Popen) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline and process.poll() is None:
        try:
            with opener.open(base + "/api/insights/operations/health", timeout=1):
                raise RuntimeError("demo health unexpectedly requires no authentication")
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and process.poll() is None:
                return
            raise
        except urllib.error.URLError:
            time.sleep(0.1)
    raise RuntimeError("demo backend did not start; inspect the backend log")


def measure(directory: Path, scale: str, seed_date: date, phase: str, sha: str, port: int, concurrency: int) -> None:
    demo = create(directory / f"demo-{scale}")
    reset(demo, seed_date, scale)
    base = f"http://127.0.0.1:{port}"
    password = secrets.token_urlsafe(18)
    env = environment(demo)
    env.update(ADMIN_PASSWORD=password, ADMIN_TOKEN_SECRET=secrets.token_urlsafe(32))
    with lock_demo(demo, exclusive=True) as lock, (directory / f"backend-{scale}.log").open("x") as log:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port), "--no-access-log"],
            cwd=demo, env=env, stdout=log, stderr=subprocess.STDOUT, pass_fds=(lock.fileno(),),
        )
        try:
            wait_for_api(base, process)
            subprocess.run(
                [sys.executable, str(ROOT / "scripts/ops_acceptance_bench.py"), "--base", base,
                 "--manifest", str(ROOT / "scripts/ops_round2_read_profile.json"),
                 "--output", str(directory / f"{scale}.json"), "--phase", phase, "--sha", sha,
                 "--concurrency", str(concurrency)],
                env=dict(os.environ, DEMO_SYNTHETIC_CONFIRM="1", DEMO_ADMIN_PASSWORD=password), check=True,
            )
        finally:
            process.terminate()
            process.wait(timeout=30)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new absolute directory outside checkout")
    parser.add_argument("--phase", choices=("baseline", "final"), required=True)
    parser.add_argument("--date", type=date.fromisoformat, default=datetime.now(ZoneInfo("Asia/Shanghai")).date())
    parser.add_argument("--port", type=int, default=18284)
    parser.add_argument("--concurrency", type=int, choices=range(1, 17), default=1)
    args = parser.parse_args()
    directory = args.output
    if (not directory.is_absolute() or directory.resolve().is_relative_to(ROOT)
            or any(part.is_symlink() for part in (directory, *directory.parents))):
        parser.error("output must be a new absolute non-symlink directory outside checkout")
    if not 1024 <= args.port <= 65535:
        parser.error("port must be unprivileged")
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    directory.mkdir(mode=0o700)
    for scale in ("full", "light"):
        measure(directory, scale, args.date, args.phase, sha, args.port, args.concurrency)


if __name__ == "__main__":
    main()
