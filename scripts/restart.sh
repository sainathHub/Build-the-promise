#!/bin/sh
# Dev helper: stop the services this project's run.py started, wipe data, freeze the clock, start again.
cd "$(dirname "$0")/.."
if [ -f var/run.pid ]; then kill "$(cat var/run.pid)" 2>/dev/null; sleep 2; fi
rm -rf var && mkdir var
.venv/bin/python -c "from common import clock; clock.freeze('${FREEZE:-2026-12-14T16:40:00+05:30}')"
ENGINE_WORKER=${ENGINE_WORKER:-off} nohup .venv/bin/python run.py > var/run.out 2>&1 &
for i in $(seq 1 60); do grep -q "FAC-B: registered" var/run.out 2>/dev/null && break; sleep 1; done
grep -E "registered|Error" var/run.out | cut -c1-100
