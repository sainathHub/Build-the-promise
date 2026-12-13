# Reading Note — Build: The Promise

## What the problem really is
Computing a delivery date once is the easy part. The product is a **promise ledger**: every "yes" consumes capacity and stock that nobody else may be offered, an unaccepted "yes" must give them back, and every accepted "yes" must stay true (or be honestly re-negotiated) while lines stop, stock moves and new orders arrive. Two things make it hard: **concurrency** (two reps, one slot) and **time** (what was true, and when we learned it). The language model is a convenience for reading and writing text; it must never be the source of a number.

## Sentences that conflict, and how I resolved each
1. **Rule 5 (tell the customer within 15 min) vs Rule 6 (human decision before anything is sent).** A person may not decide within 15 minutes. Resolution: a pre-approved rule (data, per factory) lets the system send "your date is under review" with no internal reasons as soon as a committed date is at risk. A *new* date is only sent after a recorded decision, and is sent within 15 minutes of that decision.
2. **"Record a promise when a person accepts it."** Resolution: the *customer* accepts; a rep records the acceptance. Sending the offer is a separate recorded human decision (Rule 6).
3. **Rule 2 (never offer capacity offered to someone else) vs answering a rep quickly.** Resolution: answering a real enquiry takes a short provisional hold atomically; pure what-if questions hold nothing.
4. **Rule 1 (same numbers with the LLM off) vs "read an enquiry".** Resolution: a deterministic parser produces every field that feeds a number. The LLM is a second opinion; if it disagrees, the system asks the rep instead of choosing.
5. **Rule 9 ("the best plan") vs "a person decides" and a 1–2 day timebox.** Resolution: a declared objective (meet existing commitments first, then earliest completion, then lowest cost) with a documented heuristic, not a claimed optimum. People choose between proposals.
6. **"The basis for it" vs Rule 8 (no internal reasons to customers).** Resolution: two audiences. Staff see the full basis; customers see a whitelisted projection.
7. **Rule 7 (never rewrite the past) vs late updates.** Resolution: every answer stores its inputs; replay shows the answer as given and, separately, facts that were true then but recorded later.
8. **"By the 20th" can fall on a non-working day (20 Dec 2026 is a Sunday).** Resolution: "on or before"; dispatch happens only on working days.
9. **"Ravi already confirmed the 15th."** Resolution: not binding unless the system recorded an offer or commitment; flagged to the rep as unverified, never repeated to the customer as fact.
10. **Sales head "move our largest customer ahead" vs Rule 2.** Moving one order takes capacity already promised to others. Resolution: shown as a what-if (who moves, by how much); nothing changes without a decision, and those customers are then notified.

## What I will not build
Real email/SMTP, real authentication (header-based roles only), an optimal solver, transport scheduling, tax and currency, reading PDF attachments (an attachment triggers a clarification), executing split shipments, ERP/Production user interfaces beyond their APIs.

## Questions I would ask you (max three)
1. Is each product made on a single line (the three lines are alternatives), or does it pass through several lines in sequence?
2. May a pre-approved rule send customers an automatic "date under review" notice, or must a person approve every customer message?
3. When you compare our likelihood with your history, what is the event: production completed by its planned date, or delivery by the committed date?
