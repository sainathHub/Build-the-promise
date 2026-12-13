# Interfaces

Five processes, each reachable only over HTTP. Default ports are `PORT_BASE` (8700) + offset; every service
also has `GET /health`. Interactive OpenAPI docs are at `/docs` on each port.

| Service | Port | Owns |
|---|---|---|
| Engine | 8700 | enquiries, answers, holds, commitments, decisions, approvals, impacts, notifications, audit |
| Mailbox | 8701 | inbound and outbound messages, threads |
| ERP | 8702 | customers, items, BOM, stock, purchase orders, prices, quotations, sales orders |
| Production | 8703 | factory, lines, calendars, maintenance, downtime, overtime, routings, work orders, history |
| Customer feed | 8704 | what customers may see, nothing else |

The engine never reads another service's database. Everything it knows came through these endpoints.

## Loading a factory (no code change)

```
python -m scripts.load_factory path/to/bundle.json            # services on the default ports
python -m scripts.load_factory bundle.json --erp http://host:9002 --production http://host:9003 \
       --mailbox http://host:9001 --customer-feed http://host:9004 --engine http://host:9000
```

This posts each section of the bundle to the stand-ins' `POST /factories/{factory_id}/import`, then registers the
factory with the engine (`POST /factories {factory_id, urls}`), which imports its open orders as commitments.
Your own systems can stand in for any of the four, as long as they answer the same endpoints.

## Bundle schema

One JSON file per factory. Ids are free text and only need to agree with each other. Dates are `YYYY-MM-DD`,
times ISO 8601 with offset. Weekdays: Monday = 0 … Sunday = 6.

```jsonc
{
  "factory": {
    "id": "FAC-A", "name": "…", "timezone": "Asia/Kolkata", "currency": "INR",
    "email_domain": "factory-a.example",          // mail from here is internal (forwards are unwrapped)
    "dispatch_calendar_id": "CAL-A",
    "policies": {
      "provisional_hold_minutes": 120,             // how long an answer holds capacity before an offer is sent
      "offer_hold_hours": 48,                      // how long a sent offer is valid (never beyond the price's validity)
      "dispatch_lead_working_days": 1,
      "at_risk_probability_threshold": 0.5,        // a commitment below this P(on time) is at risk
      "likelihood_prior_strength": 20,             // shrinkage of a line's delay history toward the factory's
      "horizon_days": 120,
      "material_usable_after_receipt_days": 1,
      "pre_approved_rules": ["AUTO_NOTIFY_UNDER_REVIEW"]   // rules approved in advance (Rule 6)
    }
  },
  "erp": {
    "customers":       [{"id", "name", "email_domains": [], "tier", "contact"}],
    "items":           [{"id", "name", "kind": "FINISHED|SUB|RAW", "make_or_buy": "MAKE|BUY", "base_uom",
                         "aliases": [], "sales_uom": {"uom": "set", "pieces_per_uom": 4}, "purchase_lead_days", "family"}],
    "bom":             [{"parent_id", "children": [{"child_id", "qty_per"}]}],
    "stock":           [{"item_id", "on_hand", "reserved", "blocked"}],
    "purchase_orders": [{"id", "item_id", "qty", "expected_date", "status": "CONFIRMED|RECEIVED", "supplier"}],
    "prices":          [{"id", "item_id", "unit_price", "currency", "valid_from", "valid_to"}],
    "sales_orders":    [{"id", "customer_id", "item_id", "qty", "unit", "committed_date", "status": "OPEN",
                         "customer_po", "created_at", "reserved": [{"item_id", "qty"}]}]
  },
  "production": {
    "lines":            [{"id", "name", "calendar_id", "cost_per_hour", "status": "ACTIVE"}],
    "calendars":        [{"id", "name", "shifts": [{"weekdays": [0,1,2,3,4], "start": "06:00", "end": "14:00"}], "holidays": []}],
    "maintenance":      [{"id", "line_id", "start", "end", "reason"}],
    "downtime":         [{"id", "line_id", "start", "end", "reason"}],
    "overtime_options": [{"id", "line_id", "day", "minutes", "cost_per_hour", "note"}],
    "overtime_applied": [],
    "routings":         [{"item_id", "operations": [{"seq", "name",
                           "eligible": [{"line_id", "setup_min", "minutes_per_unit"}]}]}],   // several lines = alternatives
    "work_orders":      [{"id", "item_id", "qty", "line_id", "operation_seq", "segments": [{"day", "minutes"}],
                          "status": "PLANNED|IN_PROGRESS", "planned_start", "planned_end", "sales_order_id", "sequence"}],
    "history":          [{"work_order_id", "item_id", "line_id", "planned_completion", "actual_completion",
                          "planned_qty", "completed_qty"}]                                    // drives the likelihoods
  },
  "mailbox": {"messages": []}
}
```

`seed/factory_a/bundle.json` (39 products, 200 open orders, 12 months of history) and `seed/factory_b/bundle.json`
(another country, another week) are complete examples; `seed/generate.py` produces them.

## Stand-in endpoints

All paths are under `/factories/{factory_id}`. Every write appends to that service's event log, read with
`GET /factories/{factory_id}/events?after_seq=N` → `{events: [{seq, type, occurred_at, recorded_at, source, payload}], last_seq}`.
`occurred_at` is when it happened in the world; `recorded_at` is when the service was told. Writes that create
things accept an `Idempotency-Key` header and return the same result when repeated.

**Mailbox** — `POST /messages` `{message_id, sender, subject, body, kind: INBOUND|INTERNAL_FORWARD, thread_id?,
in_reply_to?, attachments?, received_at?}` (the same `message_id` twice is stored once; reply `duplicate: true`) ·
`GET /messages`, `/messages/{id}`, `/threads/{thread_id}` · `POST /outbound` (engine only, idempotent).
Events: `MESSAGE_RECEIVED`, `MESSAGE_SENT`.

**ERP** — `GET /customers`, `/customers/resolve?email=`, `/items`, `/items/{id}`, `/bom`, `/items/{id}/bom`,
`/stock`, `/purchase-orders`, `/prices?item_id=&on=`, `/sales-orders?status=open`, `/quotations` ·
`POST /quotations` (idempotent; a repeat with changes becomes a revision) · `POST /sales-orders` (idempotent;
reserves stock) · `PATCH /sales-orders/{id}` `{committed_date?, status?, source?}` ·
`PATCH /purchase-orders/{id}` `{expected_date?, qty?, status?, occurred_at?}` ·
`POST /stock-movements` `{item_id, qty_delta, kind: CONSUME|RECEIVE|BLOCK|UNBLOCK, reason, occurred_at?}`.
Events: `QUOTATION_SAVED`, `SALES_ORDER_CREATED`, `SALES_ORDER_UPDATED`, `PURCHASE_ORDER_UPDATED`, `STOCK_MOVED`.

**Production** — `GET /factories/{id}` (with policies), `/lines`, `/calendars`, `/maintenance`, `/downtime`,
`/overtime-options`, `/overtime-applied`, `/routings`, `/work-orders?status=open`, `/history` ·
`POST /downtime` `{line_id, start, end, reason, occurred_at?}` · `POST /work-orders` (idempotent) ·
`PATCH /work-orders/{id}` `{delay_minutes?, line_id?, segments?, status?, actual_completion?, completed_qty?, occurred_at?, reason?, source?}`
(status `COMPLETED` with `actual_completion` adds a history row) ·
`POST /overtime` `{line_id, day, minutes, cost_per_hour, decision_ref}` (needs `Idempotency-Key`).
Events: `DOWNTIME_ADDED`, `WORK_ORDER_CREATED`, `WORK_ORDER_UPDATED`, `WORK_ORDER_LATE`, `WORK_ORDER_COMPLETED`, `OVERTIME_APPLIED`.

**Customer feed** — writes need `X-Service-Token` (the engine's): `PUT /customers/{customer_id}` `{display_name, token}`,
`PUT /orders/{order_ref}` with exactly `{customer_id, order_ref, product, qty, unit, committed_date, status, message, as_of}`
(any other field is refused with 422), `POST /heartbeat`. Customers read with their own token
(`X-Customer-Token` header or `?token=`): `GET /me/orders`, `GET /me/orders/{order_ref}`, `GET /ui`.
Each row adds `information_age_minutes` and `last_checked_at`.

## Engine endpoints

Callers identify themselves with `X-User` and `X-Role` (`sales_rep`, `planner`, `sales_head`, `approver`,
`ops_head`); each decision records both with a reason. Errors: 403 role not allowed, 404 unknown, 409 conflict
(expired, already decided, capacity gone), 422 missing reason or bad input, 502 a stand-in failed.

| | |
|---|---|
| `POST /promise-checks` | `{factory_id, customer_id, item_id, qty, unit, requested_date}` → answer + provisional hold |
| `POST /what-if` | same, holds nothing |
| `POST /enquiries`, `GET /enquiries/{id}`, `POST /enquiries/{id}/clarify`, `/answer`, `/override` | rep-created enquiries, filling gaps, answering, asking to override |
| `GET /answers/{id}`, `GET /answers/{id}/replay` | the answer as given; recomputed from its stored inputs; what was true then but recorded later; what happened next |
| `POST /holds/{id}/send-offer` `{reason}`, `/accept` `{reason, customer_reference?}`, `/release` | offer, acceptance (re-checks the capacity is still there), release |
| `GET /commitments`, `/commitments/{id}` | current committed date, version history, projection, messages sent |
| `GET /impacts`, `/impacts/{id}`, `POST /impacts/{id}/decide` `{proposal_id, reason}` | what a change puts at risk, proposals, the decision |
| `POST /what-if/expedite` `{factory_id, sales_order_id | customer_id}` | who would move if one order jumps the queue |
| `GET /approvals`, `POST /approvals/{id}/decide` `{decision, reason}` | routed overrides and messages needing approval |
| `GET /capacity?factory_id=` | free minutes per line and day after work orders and open offers; free stock |
| `GET /likelihood/calibration?factory_id=` | time-split check of the likelihoods against history |
| `GET /notifications`, `/decisions`, `/audit` | every customer message with its authority and timing; every decision; everything |
| `POST /admin/tick` | run the watcher once (the background worker does this every few seconds) |
| `POST /admin/clock` `{freeze? , advance_minutes?, unfreeze?}` | the shared clock, for demos and tests |
| `POST /admin/llm` `{enabled, fake?}` | switch the language model; `fake` = `agreeable`, `adversarial` or `refusing` (offline) |

Planner view: `http://127.0.0.1:8700/ui`. Customer view: `http://127.0.0.1:8704/ui?token=…`.
