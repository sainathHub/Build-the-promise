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
- `docs/run-log.md` — 23 example scenarios with their output
- `docs/api.md` — interfaces and data format

---

## How it works — the flow and how delays are calculated

The system carries only one question:

> Can the factory promise this product, quantity and the delivery date? Else what is the delay?

Every number it gives is calculated from factory data. The language model can explain a result, but it
cannot calculate or change a date, quantity or likelihood.

The example used throughout is the enquiry from the brief: **250 of the 60mm coupling by the 20th**
(Jaw Coupling 60mm, Factory A, asked on Monday 14 Dec 2026 at 16:40). The numbers below are the real
output from `docs/run-log.md`.

---

### The overall flow

We go from extraction of the current promise → internal system analysis → promise adjustments if any.

```
 1. Customer enquiry            mailbox → enquiry
 2. Understand the request      product + quantity + date (+ any earlier promise someone claims)
 3. Fetch factory information   ERP + Production, read fresh each time
 4. Material analysis           when is every part ready?
 5. Production analysis         which lines, how many minutes, when are they free?
 6. Production scheduling       place the work on the lines
 7. Delivery estimation         date, quantity, likelihood, what would change it
 8. Human review and approval   a person sends the offer; the customer accepts
 ─────────────── the promise is now a commitment ───────────────
 9. Production monitoring       watch for line stops, late work, stock and supplier changes
10. Impact analysis             which promises are now late, and what can we do?
11. Human decision              a planner chooses
12. Customer communication      tell each customer what they are entitled to know
13. Historical audit            keep every answer exactly as it was given
```

---

### Stage 1 — Customer enquiry

An email arrives in the mailbox. A background worker reads the mailbox every few seconds and processes
each message exactly once. The same message twice, the same text resent, and a colleague's internal
forward all become **one enquiry**: one quotation, one reservation.

### Stage 2 — Understand the request

We extract the present promise: product + quantity + delivery date.

- **Product:** matched against the product names and aliases. If the message names several products,
  or none clearly, we ask instead of guessing.
- **Quantity:** sizes inside a product name ("60mm") are not read as quantities.
- **Unit:** if the product is sold in sets, "40 sets" could mean 40 sets or 40 pieces, so we ask.
- **Date:** "the 20th" is read against the day the email arrived, so it means 20 Dec 2026.
- **Earlier promise:** "Ravi already confirmed the 15th" is a claim, not a request. We check it against
  what the system actually recorded. Nothing was recorded, so it is shown to the rep as **unverified**
  and never repeated to the customer.

Anything the data cannot settle becomes a question for the customer or the rep. A reply in the same
email thread fills in the missing field, and the enquiry is answered automatically.

### Stage 3 — Fetch factory information

All details for the product and its sub-part hierarchy, with their availabilities and any delays, are
read fresh from the two systems that own them:

| From | What |
|---|---|
| ERP | product, two-level bill of materials, stock (on hand, reserved, blocked), purchase orders, prices, open orders |
| Production | lines, calendars with shifts and holidays, maintenance, downtime, overtime options, routings, work orders, 12 months of planned vs actual completion |

This snapshot is stored with the answer, so the answer can be replayed later exactly as it was given.

---

### Stage 4 — Material analysis: the material delay

We use the information above to find when every part is available.

**Step A — Requirements.** Multiply through the bill of materials:

```
required_component_quantity = requested_quantity × quantity_per_parent
```

| Part | Per coupling | For 250 |
|---|---|---|
| Coupling hub 60mm (made in the factory) | 2 | 500 |
| Elastomer spider M (bought) | 1 | 250 |
| Carton box M (bought) | 1 | 250 |

**Step B — Usable stock.**

```
usable_stock = on_hand − reserved − blocked − held_by_open_offers
shortage     = max(0, required − usable_stock)
```

The last term matters. Stock held for another customer's open offer is not offered again (Rule 2).

**Step C — Incoming supply.** Incoming supply is not treated as current stock. A purchase order counts
from the day it becomes usable:

```
usable_from = expected_receipt_date + material_usable_after_receipt_days   (Factory A: 1 day)
```

**Step D — Made sub-components.** A part made in the factory comes from free stock first. Only the
shortfall is made, and making it takes production time (stage 5). We do not pretend a sub-part is ready
just because its raw material exists.

**Step E — Material-ready date.**

```
material_ready_date = latest ready date among the required parts
```

We use the latest date because the parts arrive in parallel. We do not add their waiting times together.

**In the example:**

| Part | Need | From stock | The rest | Ready |
|---|---|---|---|---|
| Hub 60mm | 500 | 350 (all the free stock) | **150 machined** on Line 1 | after machining, 15 Dec |
| Spider M | 250 | 180 | **70 from PUR-0001** (due 15 Dec) | **16 Dec** (usable 1 day after receipt) |
| Carton box M | 250 | 250 | — | 14 Dec |
| Steel bar (for the 150 hubs) | 180 | 180 | — | 14 Dec |

So assembly cannot start before **16 Dec**. That is the material delay.

---

### Stage 5 — Production analysis: how much time, and when is it free

**Duration of each operation** (from the routing):

```
operation_minutes = setup_minutes + quantity × minutes_per_unit
```

| Operation | Line | Calculation | Minutes |
|---|---|---|---|
| Machine 150 hubs | Line 1 | 60 + 150 × 2.0 | 360 |
| Assemble 250 couplings | Line 2 | 45 + 250 × 2.4 | 645 |
| … or on the alternative line | Line 1 | 60 + 250 × 3.9 | 1035 |

We keep every eligible line as an alternative. We don't pick a line just because it is listed first.

**Free capacity per line per day:**

```
capacity = shift minutes on that day − holidays − planned maintenance − downtime + applied overtime
free     = capacity − minutes already taken by work orders − minutes held by other open offers
```

Existing work orders are re-flowed in their sequence. If a job runs late, its unfinished minutes move to
the next working day and push the queue behind it. A late job never disappears, and it never overlaps
another.

On Monday 14 Dec, Line 2 had about 288 free minutes a day for the rest of the week. Line 3 had none on
17 Dec (planned maintenance).

### Stage 6 — Production scheduling: the queue delay

The scheduler is deterministic code, not something the language model makes up.

1. Each operation can start once its materials are ready and the previous operation has finished (the
   next operation starts the next working day).
2. Fill the earliest free minutes on the line, splitting the work across days if needed.
3. Try every eligible line. Keep the one that **finishes earliest**; if two finish the same day, take the
   **cheaper** one (minutes × line cost per hour).

The objective is stated, not claimed to be optimal: keep existing promises, then the earliest delivery,
then the lowest cost.

**In the example:**

```
Line 1   15 Dec          machine 150 hubs            360 min
Line 2   16 → 18 Dec     assemble 250 couplings      645 min   (about 288 free minutes a day)
         Line 1 would also finish on 18 Dec, but costs more, so Line 2 is chosen
```

The queue delay is the time spent waiting for free minutes: 645 minutes of work takes three days on
Line 2 because the rest of each day is already taken by other orders.

---

### Stage 7 — Delivery estimation: the delay against the requested date

**Dates.** Production completion, ready to dispatch and delivery are kept separate:

```
production_finish = last day of the last operation                      18 Dec
delivery_date     = production_finish + dispatch working days (1)       19 Dec (Saturday is a working day)
can_meet          = delivery_date ≤ requested_date                      19 Dec ≤ 20 Dec → yes
```

20 Dec is a Sunday, so "by the 20th" means on or before it.

**If the date cannot be met**, the answer gives:
- the delay: the earliest date the full quantity can be delivered;
- the largest quantity that *can* be delivered by the requested date. It is found by searching the
  planner itself, so it is exact: that quantity fits, one more does not.

**What would change it.** Each case is recalculated, not guessed:
- "If PUR-0001 arrives 3 working days late, delivery moves to 23 Dec."
- "If Line 2 loses 16 Dec, delivery is unchanged (19 Dec): the work fits elsewhere."
- "If other open offers lapse, the earliest date would be …"

**Price of yes.** What this answer uses up for the next person, for example "Takes 350 of the 350 free
Coupling hub 60mm".

---

### How the likelihood is calculated (the historical delay)

The event we predict:

> The probability that the complete quantity is delivered on or before the offered date.

**1. Measure past delays.** For each of the 1,830 finished jobs in the 12-month history:

```
delay = working days between planned_completion and actual_completion     (0 = on time)
```

**2. A delay distribution per line.** Count how often each delay happened on each line. Line 2 is late
far more often than Line 1.

**3. Don't over-trust small samples.** A line's own history is blended with the whole factory's history:

```
P_line(delay) = ( n × P_own(delay) + k × P_factory(delay) ) / ( n + k )        k = 20, from factory policy
```

A line with a few hundred jobs keeps mostly its own pattern. A line with only a handful borrows from the
factory.

**4. Leave room for a delay never seen.** A small chance, `1 / (n + 2)`, is kept for a very long delay.
So even a clean history never gives 100%.

**5. Combine the operations.** If an order goes through two lines, their delays add up. The two
distributions are combined (convolved) to get the distribution of the total delay.

**6. Compare with the slack.**

```
slack      = working days between the planned delivery and the offered date
likelihood = P(total delay ≤ slack)
```

**In the example:** delivery 19 Dec, offered 20 Dec (a Sunday), so the slack is **0 working days**. Both
Line 1 (machining) and Line 2 (assembly) must be on time, which gives **51%**. An offer one week later has
more slack and gets a much higher number.

**Checked against history.** The model is fitted on the first 75% of the history and scored on the last
25%, which it has never seen. Its Brier score is 0.0998, against 0.1077 for a single factory-wide
on-time rate (lower is better). Lines 1 and 3 predict close to what happened.

**Known weakness:** Line 2 was predicted 62% on time but was 48% in the October–November season. A
year-long average does not see seasons. The **Likelihood check** page shows this.

---

### Stage 8 — Human review and approval

A rep sends the offer with a reason. This is a recorded decision. Only then does the customer get an
email.

- **Before the offer:** the answer holds its capacity and stock for 2 hours.
- **After the offer:** the hold lasts 48 hours (or until the price expires, whichever is sooner).
- **If nobody accepts:** the hold lapses and the capacity is free again at once.

When the customer accepts, the rep records it:
- **ERP:** a sales order, reserving the stock.
- **Production:** work orders for the machining and the assembly.
- **Engine:** a commitment for 20 Dec.

If the factory has changed in the meantime so that the offer's capacity is gone, acceptance is refused
and the enquiry must be answered again.

---

### Stage 9 — Production monitoring

Monitoring observes changes. It does not rewrite accepted commitments by itself.

The worker reads each system's change log:

| Change | Effect |
|---|---|
| Line down (downtime) | that line's capacity for those days becomes 0 |
| Work finishes late | the unfinished minutes move to later days and push the queue |
| Supplier moves a purchase order | the part is ready later |
| Stock used or blocked | less usable stock |
| New order | more work in the queue |

Each change keeps two times: **when it happened** and **when the system was told**. The 15-minute
promise to customers counts from when the system was told.

### Stage 10 — Impact analysis: the new delay for every promise

For every commitment, the system recalculates. It re-flows the queue with the change, re-checks the
materials, and computes:

```
projected_delivery = production finish under the new situation + dispatch days
late_by            = working days between committed date and projected delivery
at_risk            = projected_delivery > committed_date
p_on_time          = likelihood with the remaining slack
```

**In the example**, Line 2 is down on 15–16 Dec. Line 2's queue slips by two days, and six commitments
become late:

| Order | Customer | Committed | Now projected | P(on time) |
|---|---|---|---|---|
| SO-00002 | Kosi Agro Tools | 16 Dec | 18 Dec | 0% |
| SO-00004 | Sabari Lifts | 17 Dec | 18 Dec | 6% |
| SO-00007 | Brahmaputra Blowers | 17 Dec | 19 Dec | 0% |
| SO-00008 | Krishna Water Systems | 19 Dec | 21 Dec | 3% |
| SO-00013 | Shakti Heavy Industries | 22 Dec | 23 Dec | 3% |
| SO-00201 | Nilgiri (our 250 couplings) | 20 Dec | 21 Dec | 3% |

**Proposals.** Each one states the outcome it protects, the cost, who is still late and who else moves:

| Proposal | What it does |
|---|---|
| P0 | Do nothing. Shows the risk: how many orders are late, by how many days in total. |
| P1 | Overtime, using the overtime options in the data, at their cost. |
| P2 | Move work to another line that has free time. |
| P3 | Re-sequence the queue by due date. |

We don't invent options the factory cannot run.

### Stage 11 — Human decision

A planner chooses a proposal and gives a reason. A sales rep cannot. Only then does the system change
work orders in production, write a **new version** of each committed date (the old one is kept) and
update the ERP.

### Stage 12 — Customer communication

- **Within 15 minutes of the system knowing:** affected customers are told *"under review, your
  committed date has not changed"*. A rule approved in advance covers this, because a person may not
  decide within 15 minutes.
- **After the decision:** customers whose date really moved get the new date, within 15 minutes of the
  decision.
- **What customers see:** only their own orders, the committed date, the status and how old the
  information is. Never another customer, a line, a cost or an internal reason.

### Stage 13 — Historical audit

Every answer is stored with the factory snapshot it used and the offers it saw. Replay shows:
- the answer exactly as it was given;
- a recomputation from the stored inputs, which must be identical;
- facts that were already true then but only recorded later (for example, a slip that happened at 16:30
  but was reported at 17:00);
- what happened next.

Nothing already said is rewritten.
