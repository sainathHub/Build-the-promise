# The Promise

A system that answers one question for a factory: **can we promise this order?**
It gives a date, a quantity and how likely it is to hold, keeps that promise up to date when the factory
changes, and tells customers what they need to know.

## Run it

```
make install
make up
```

Then open:

- Planner / sales view: http://127.0.0.1:8700/ui
- Customer view: http://127.0.0.1:8704/ui?token=fac-a-c001

Press Ctrl+C to stop. `make reseed` starts again with fresh data.

## Try it

1. Click **Deliver to mailbox and process** to send the sample customer email. You get the answer.
2. Set your role to `sales_rep` (top right), then **Send offer** and **Record acceptance**.
3. Under **Report a factory change**, mark Line 2 as down. You see which orders are at risk and the options.
4. Set your role to `planner` and choose an option.
5. Open the customer view to see what the customer sees.

## Tests

```
make test
```

## Load your own factory

```
.venv/bin/python -m scripts.load_factory my_factory.json
```

The file format is in `docs/api.md`. Examples are in `seed/`.

## Documents

- `Probelm_Analysis_And_Design.md` — problem analysis and design
- `docs/how-it-works.md` — the flow step by step, and how delays are calculated
- `docs/run-log.md` — 23 example scenarios with their output
- `docs/api.md` — interfaces and data format
