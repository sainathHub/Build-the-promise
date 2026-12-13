# Design note — The Promise

A promise engine between four systems it does not own (mailbox, ERP, production, customer feed), each a
separate process reached only over HTTP. `make up` starts all five; `make test` runs the rule tests;
`make runlog` regenerates `docs/run-log.md` from a fresh system.

## Where the truth lives

| Fact | Owner | The engine keeps |
|---|---|---|
| Customers, items, BOM, stock, POs, prices, sales orders | ERP | nothing; reads each time |
| Lines, calendars, maintenance, downtime, routings, work orders, history | Production | nothing; reads each time |
| Messages | Mailbox | which message ids it has processed |
| What a customer sees | Customer feed | — |
| Enquiries, answers (with their inputs), holds, commitments and their versions, decisions, approvals, impacts, notifications, audit | **Engine** | all of it, append-only where it matters |

Each stand-in keeps an event log with `occurred_at` (in the world) and `recorded_at` (when the system was
told); the engine polls it with a cursor. A factory is a bundle loaded through the same endpoints
(`scripts/load_factory.py`); no code names a factory, line, product, calendar or time zone (Rule 10, tested
with a third factory built from renamed data on a Tue–Thu half-day calendar in US Central time).

## Answering

1. **Read.** A deterministic parser extracts product, quantity (sizes in product names are masked), unit,
   requested date and any *claimed* earlier promise ("Ravi confirmed the 15th"), which is checked against
   recorded offers and reported as unverified. Several products, none, or "40 sets" of a set item → a question,
   never a guess; a reply in the thread fills it. Duplicates are caught by message id, text and request
   fingerprint; forwards are unwrapped.
2. **Plan.** Capacity is minutes per line per day (calendar − maintenance − downtime + overtime). Work
   orders are re-flowed in sequence, so a late job pushes the queue. Material is netted in time (on hand −
   blocked − reserved − held, plus PO receipts from the day usable); a shared sub-component comes from free
   stock first and only the shortfall is made. Each operation takes the eligible line that finishes earliest
   (then cheapest). Declared objective, not claimed optimum: keep commitments, then earliest, then cost.
3. **Answer.** Earliest full delivery; if the date cannot be met, the largest quantity that can (exact
   search); the binding constraint; the basis; what would change it (PO 3 days late, a lost line day, other
   offers lapsing — each recomputed); and the price of yes (what it uses up for the next person).

## Holds: never offering the same thing twice (Rules 2, 3)

Answering a real enquiry takes a **provisional hold** on exactly the minutes and stock its plan claims. The
check and the claim happen inside one `BEGIN IMMEDIATE` SQLite transaction, so two reps asking at the same
moment are serialised and the second is offered what is left (tested with threads). What-ifs hold nothing.
A hold lapses after 120 minutes unless an offer is sent; an offer is valid 48 hours or until its price
expires. Expiry applies **at read time**; a sweeper marks it later. Acceptance re-checks that the capacity
still exists (a breakdown may have taken it) and converts the hold into an ERP sales order and work orders
under idempotency keys.

## Likelihood (Rule 4)

"Likelihood" means P(the full quantity is delivered on or before the offered date). For each line, the delay
in working days between planned and actual completion is taken from 12 months of history and shrunk toward
the factory-wide distribution with strength *k* (a line with little history borrows from the factory). A
rule-of-succession tail keeps a small chance of a long delay never seen, so a short clean history never
gives 100%. The delays of an order's operations are convolved; the answer is the probability that the total
fits in the slack. **Checked** on a time split (fit on the first 75%, score the last 25%): Brier 0.0998
against 0.1077 for one factory-wide rate; Lines 1 and 3 within four points of what happened. **Known miss:**
Line 2 is predicted 62% on time at zero slack and was 48%, because it was worse in October–November; a
year-long fit does not see seasons. The calibration page shows it.

## Change, proposals, decisions (Rules 5, 6, 9)

A watcher pass reads new events and re-projects every commitment. If the set at risk changed it writes an
**impact**: the change (both times), each commitment at risk with projected date and P(on time), offers whose
capacity is gone, and proposals — do nothing (with its risk), overtime from the data's options, an
alternative line, re-sequencing by due date — each with the outcome protected, cost, who still misses and who
else moves. **Nothing is applied until a planner decides** (role-checked, reason required); then the engine
writes the production changes, a new committed-date *version* and the ERP date.

**Rule 5 vs Rule 6.** A person may not decide within 15 minutes. So a rule approved in advance (factory data:
`AUTO_NOTIFY_UNDER_REVIEW`) lets the engine tell affected customers *"under review, your committed date has
not been changed"* within 15 minutes of the system learning of the change (`recorded_at`, not `occurred_at`).
A new date goes only after a recorded decision, within 15 minutes of it. Every notification stores its
authority (`decision:DEC-…` or `rule:…`), detected time, due time and sent time; a message with no authority
waits for an approver.

## Privacy (Rule 8)

Staff see the whole basis. The customer feed accepts only a whitelisted view (order, product, quantity,
date, status, templated message, as-of); any other field is refused even from the engine. A customer token
sees only its orders, each with how old the information is. Templates name no lines, costs or customers.

## Replay and the past (Rule 7)

An answer is stored with a compressed snapshot of its inputs and the holds it saw. Replay shows it as
given, recomputes and compares, lists facts true then but recorded later, and what happened next.
Versions, decisions and notifications are appended, never edited; every write carries an idempotency key.

## The language model (Rule 1)

Off by default (`LLM_ENABLED=false`). It **may**: give a second reading of an email (a disagreement with the
parser becomes a question for the rep), and reword staff answers and customer messages from the template.
It **may not**: produce any date, quantity, likelihood or choice the system uses. Its wording is rejected if
it contains any number not in the template; a refusal, error or timeout falls back to the template.
Tests run the same answers with the model off and with three offline stand-ins (polite, number-changing,
refusing) and compare every number.

## What I chose not to build

Optimal scheduling (greedy with a declared objective instead), multi-level BOMs beyond two levels,
partial deliveries as separate promises, reading attachments (listed as unread), authentication beyond
roles in headers, and a real mail server. Each is an extension behind the same interfaces.
