"""One command: start the four stand-ins and the engine, wait for health, load seed data.

    python run.py            # start everything, seed if empty
    python run.py --reseed   # wipe var/ and seed fresh
"""
import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
SERVICES = [
    ("mailbox", "standins.mailbox.app:app", 8701),
    ("erp", "standins.erp.app:app", 8702),
    ("production", "standins.production.app:app", 8703),
    ("customer_feed", "standins.customer_feed.app:app", 8704),
    ("engine", "engine.app:app", 8700),
]


def wait_health(port: int, timeout: float = 30) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise SystemExit(f"service on port {port} did not become healthy")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reseed", action="store_true", help="wipe local data and load the seed factories again")
    ap.add_argument("--no-seed", action="store_true")
    args = ap.parse_args()
    var = ROOT / "var"
    if args.reseed and var.exists():
        shutil.rmtree(var)
    fresh = not (var / "engine.db").exists()
    var.mkdir(exist_ok=True)
    (var / "run.pid").write_text(str(os.getpid()))
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    env = os.environ | {"PYTHONPATH": str(ROOT)}
    procs = []
    for name, target, port in SERVICES:
        log = open(var / f"{name}.log", "a")
        procs.append(subprocess.Popen([sys.executable, "-m", "uvicorn", target, "--port", str(port), "--log-level", "warning"],
                                      cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT))
    try:
        for _, _, port in SERVICES:
            wait_health(port)
        print("services up: engine :8700 | mailbox :8701 | erp :8702 | production :8703 | customer feed :8704")
        if fresh and not args.no_seed:
            subprocess.run([sys.executable, "-m", "scripts.load_factory", "seed/factory_a/bundle.json"], cwd=ROOT, env=env, check=True)
            subprocess.run([sys.executable, "-m", "scripts.load_factory", "seed/factory_b/bundle.json"], cwd=ROOT, env=env, check=True)
        print("planner view:  http://127.0.0.1:8700/ui")
        print("customer view: http://127.0.0.1:8704/ui   (tokens listed in the planner view under Customers)")
        print("Ctrl+C to stop")
        signal.pause()
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait(timeout=10)


if __name__ == "__main__":
    main()
