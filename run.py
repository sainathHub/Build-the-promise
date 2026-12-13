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
BASE = int(os.environ.get("PORT_BASE", "8700"))
SEED_NOW = "2026-12-14T16:40:00+05:30"
SERVICES = [
    ("mailbox", "standins.mailbox.app:app", BASE + 1),
    ("erp", "standins.erp.app:app", BASE + 2),
    ("production", "standins.production.app:app", BASE + 3),
    ("customer_feed", "standins.customer_feed.app:app", BASE + 4),
    ("engine", "engine.app:app", BASE),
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
    ap.add_argument("--real-time", action="store_true",
                    help="use the machine's clock instead of starting at the seed data's Monday 16:40")
    args = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)
    var = Path(os.environ.get("PROMISE_VAR", ROOT / "var"))
    if args.reseed and var.exists():
        shutil.rmtree(var)
    fresh = not (var / "engine.db").exists()
    var.mkdir(exist_ok=True)
    (var / "run.pid").write_text(str(os.getpid()))
    from common import clock
    if fresh and not args.no_seed and not args.real_time and not clock.CLOCK_FILE.exists():
        clock.run_from(SEED_NOW)   # the seed data describes Monday 14 Dec 2026 at 16:40; time runs on from there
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
        print(f"services up: engine :{BASE} | mailbox :{BASE+1} | erp :{BASE+2} | production :{BASE+3} | customer feed :{BASE+4}")
        if fresh and not args.no_seed:
            subprocess.run([sys.executable, "-m", "scripts.load_factory", "seed/factory_a/bundle.json", "--engine", f"http://127.0.0.1:{BASE}"], cwd=ROOT, env=env, check=True)
            subprocess.run([sys.executable, "-m", "scripts.load_factory", "seed/factory_b/bundle.json", "--engine", f"http://127.0.0.1:{BASE}"], cwd=ROOT, env=env, check=True)
        print(f"factory clock: {clock.now_iso()}  (change it from the planner view or POST /admin/clock)")
        print(f"planner view:  http://127.0.0.1:{BASE}/ui")
        print(f"customer view: http://127.0.0.1:{BASE+4}/ui   (tokens listed in the planner view under Customers)")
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
