# The Promise

Answers *"can we promise this?"* for a factory, keeps the promise honest when the factory changes, and tells
customers what they are entitled to know — on top of four systems it does not own.

## One command

```
make install && make up          # creates .venv, starts everything, loads both seed factories
```

| | |
|---|---|
| Planner / sales view | http://127.0.0.1:8700/ui |
| Customer view | http://127.0.0.1:8704/ui?token=fac-a-c001 (all tokens: planner view → Customer view) |
| Engine API + OpenAPI | http://127.0.0.1:8700/docs |
| Mailbox · ERP · Production · Customer feed | ports 8701 · 8702 · 8703 · 8704 (each has `/docs`) |

The seed data describes **Monday 14 Dec 2026, 16:40**, so the factory clock starts there and runs at normal
speed (the planner view can move it forward; `python run.py --real-time` uses the machine's clock instead).
A background worker reads the mailbox and the factory's change logs every 5 seconds. `make reseed` starts
over. Ports move together with `PORT_BASE=9700 make up`.

Developed and tested on Python 3.14 (macOS); it should run on 3.12+ but that is untested.
Without `make`: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python run.py`.

## Try it

1. Planner view → **Simulate an incoming email** (pre-filled with the brief's enquiry) → you land on the
   answer: date, quantity, basis, likelihood, what would change it, and Ravi's 15th flagged as unverified.
2. Set your role in the header (`sales_rep`), **Send offer**, then **Record acceptance** — a sales order appears
   in the ERP, work orders in production, and the order in Nilgiri's customer view.
3. **Report a factory change**: Line 2 down tomorrow and the day after → the impact page lists every promise at
   risk and the proposals; affected customers already see *under review*. Switch to `planner` and decide.
4. Open the answer again → **Replay**: identical, plus what was true then but recorded later.

`docs/run-log.md` walks through 23 such scenarios with real output.

## Tests and run log

```
make test      # 42 tests, ~25 s: every rule, a concurrent race, model off vs on; each module starts its own system
make runlog    # regenerates docs/run-log.md from a fresh system and checks each scenario
```

## Your own data, or a second factory

Write a bundle (schema in [docs/api.md](docs/api.md); `seed/factory_*/bundle.json` are full examples) and:

```
.venv/bin/python -m scripts.load_factory my_factory.json
```

It goes in through the stand-ins' documented import endpoints and is registered with the engine; no code
change. Your own systems can replace any stand-in if they serve the same endpoints (pass their URLs:
`--erp http://… --production http://… --mailbox http://… --customer-feed http://…`).

## The language model

Off by default; every number comes from the planner. `LLM_ENABLED=true` (with `ant auth login` or
`ANTHROPIC_API_KEY`) uses `claude-opus-5-5` for a second reading of emails (a disagreement becomes a
question) and for wording, rejected if it changes any number. `POST /admin/llm {"enabled": true, "fake":
"adversarial"}` uses an offline stand-in to see this without a key.

## Where things are

| | |
|---|---|
| `docs/reading-note.md` | written before any code: the conflicts in the brief and how each is resolved |
| `docs/design-note.md` | the design in two pages: where the truth lives, holds, likelihood, the model's role |
| `docs/api.md` | every interface and the bundle schema |
| `docs/run-log.md` | 23 scenarios, generated |
| `standins/` | mailbox, ERP, production, customer feed (FastAPI + SQLite each) |
| `engine/` | `interpret/` reading · `plan/` capacity, material, scheduler · `likelihood/` · `promise/` answers, holds, offers · `watch/` projection, impact, proposals · `notify.py` · `replay.py` · `ui.py` |
| `seed/generate.py` | makes the two seed factories (deterministic) |
| `tests/` | one file per rule |
