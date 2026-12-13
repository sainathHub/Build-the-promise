"""Planner / sales view. Plain HTML forms over the same functions the API uses.
Who you are (name and role) is kept in a cookie; every action records it."""
from __future__ import annotations

import json
from urllib.parse import quote

from fastapi import Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from jinja2 import DictLoader, Environment, select_autoescape

from common import clock
from engine import config, decide
from engine.adapters import clients, registered_factories
from engine.db import db
from engine.interpret import enquiries
from engine.promise import holds as holdmod
from engine.promise import offers
from engine.promise.answer import run_answer
from engine.watch import impact as impactmod

BASE = """<!doctype html><html><head><meta charset=utf-8><title>{{ title }} · Promise</title>
<style>
body{font:14px/1.45 system-ui,sans-serif;margin:0;color:#1d1d1f;background:#fafafa}
header{background:#1d2b3a;color:#fff;padding:.6rem 1.2rem;display:flex;gap:1.2rem;align-items:center;flex-wrap:wrap}
header a{color:#cfe3ff;text-decoration:none}header b{font-size:15px}
main{padding:1rem 1.4rem;max-width:1300px}
h2{margin:.2rem 0 .8rem}h3{margin:1.2rem 0 .4rem}
table{border-collapse:collapse;background:#fff;width:100%;margin:.3rem 0 1rem}
td,th{border:1px solid #e1e1e1;padding:.35rem .5rem;text-align:left;vertical-align:top}th{background:#f1f3f5;font-weight:600}
.card{background:#fff;border:1px solid #e1e1e1;border-radius:6px;padding:.8rem 1rem;margin:.6rem 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:.8rem}
.tag{display:inline-block;padding:0 .45rem;border-radius:9px;font-size:12px;background:#e9ecef}
.ok{background:#d3f9d8}.warn{background:#fff3bf}.bad{background:#ffe3e3}
pre{white-space:pre-wrap;background:#fff;border:1px solid #e1e1e1;padding:.7rem;border-radius:6px;margin:.3rem 0}
input,select,textarea{font:inherit;padding:.25rem .4rem}button{font:inherit;padding:.3rem .7rem;cursor:pointer}
form.inline{display:inline}.muted{color:#6b7280}.small{font-size:12px}
.flash{background:#fff3bf;border:1px solid #f0d36b;padding:.5rem .8rem;border-radius:6px;margin-bottom:.8rem}
</style></head><body>
<header><b>Promise</b>
{% for f in factories %}<a href="/ui?factory={{f}}">{{f}}</a>{% endfor %}
<a href="/ui/commitments?factory={{factory}}">Commitments</a><a href="/ui/impacts?factory={{factory}}">Changes</a>
<a href="/ui/approvals">Approvals</a><a href="/ui/calibration?factory={{factory}}">Likelihood check</a><a href="/ui/customers?factory={{factory}}">Customer view</a>
<span class=small style="margin-left:auto">{{ now[:16].replace('T',' ') }} · LLM {{ 'on' if llm else 'off' }} ·
<form class=inline method=post action="/ui/whoami"><input name=user value="{{user}}" size=12 placeholder="your name">
<select name=role>{% for r in roles %}<option {{'selected' if r==role}}>{{r}}</option>{% endfor %}</select><button>set</button></form></span>
</header><main>{% if flash %}<div class=flash>{{ flash }}</div>{% endif %}{% block body %}{% endblock %}</main></body></html>"""

HOME = """{% extends 'base' %}{% block body %}
<h2>{{ fname }}</h2>
<div class=grid>
<div class=card><h3>Can we promise this?</h3>
<form method=post action="/ui/ask"><input type=hidden name=factory value="{{factory}}">
<p><select name=customer_id><option value="">customer…</option>{% for c in customers %}<option value="{{c.id}}">{{c.name}}</option>{% endfor %}</select></p>
<p><select name=item_id><option value="">product…</option>{% for i in products %}<option value="{{i.id}}">{{i.name}}</option>{% endfor %}</select></p>
<p><input name=qty placeholder=qty size=6> <select name=unit><option>pcs</option><option>set</option></select>
by <input name=requested_date type=date></p>
<p><button name=mode value=hold>Ask (holds capacity briefly)</button> <button name=mode value=whatif>What-if only</button></p></form></div>
<div class=card><h3>Simulate an incoming email</h3>
<form method=post action="/ui/mail"><input type=hidden name=factory value="{{factory}}">
<p><input name=sender size=34 value="buyer@nilgiri.example"></p>
<p><textarea name=body rows=3 cols=42>We need 250 of the 60mm coupling by the 20th. Ravi already confirmed the 15th was possible, so the 20th should be easy. Please confirm today.</textarea></p>
<button>Deliver to mailbox and process</button></form></div>
<div class=card><h3>Report a factory change</h3>
<form method=post action="/ui/downtime"><input type=hidden name=factory value="{{factory}}">
<p>Line <select name=line_id>{% for l in lines %}<option value="{{l.id}}">{{l.name}}</option>{% endfor %}</select> down</p>
<p>from <input name=start size=19 value="{{tomorrow}}T06:00"> to <input name=end size=19 value="{{dayafter}}T22:00"></p>
<p><input name=reason size=30 value="Breakdown"> <button>Record downtime</button></p></form>
<form method=post action="/ui/tick"><input type=hidden name=factory value="{{factory}}"><button>Check for changes now</button></form>
<form method=post action="/ui/clock" class=small>Factory clock: move forward <input name=minutes size=4 value=15> minutes <button>Go</button></form></div>
</div>
<h3>Open changes needing a decision</h3>
<table><tr><th>Impact</th><th>Detected</th><th>Promises at risk</th><th>Proposals</th></tr>
{% for i in impacts %}<tr><td><a href="/ui/impacts/{{i.id}}">{{i.id}}</a></td><td>{{i.detected_at[:16]}}</td><td>{{i.n}}</td><td>{{i.props}}</td></tr>{% else %}<tr><td colspan=4 class=muted>None</td></tr>{% endfor %}</table>
<h3>Enquiries</h3>
<table><tr><th>Enquiry</th><th>Customer</th><th>Request</th><th>Status</th><th>Created</th></tr>
{% for e in enqs %}<tr><td><a href="/ui/enquiries/{{e.id}}">{{e.id}}</a></td><td>{{e.customer}}</td><td>{{e.summary}}</td>
<td><span class="tag {{ 'warn' if e.status=='NEEDS_CLARIFICATION' else 'ok' if e.status in ('COMMITTED','OFFERED') else '' }}">{{e.status}}</span></td><td>{{e.created_at[:16]}}</td></tr>{% endfor %}</table>
<h3>Offers holding capacity</h3>
<table><tr><th>Hold</th><th>Enquiry</th><th>Item</th><th>Qty</th><th>Promised</th><th>Status</th><th>Expires</th></tr>
{% for h in holds %}<tr><td>{{h.id}}</td><td><a href="/ui/enquiries/{{h.enquiry_id}}">{{h.enquiry_id}}</a></td><td>{{h.item_id}}</td><td>{{h.qty}}</td><td>{{h.promised_date}}</td><td>{{h.status}}</td><td>{{h.expires_at[:16]}}</td></tr>{% else %}<tr><td colspan=7 class=muted>None active</td></tr>{% endfor %}</table>
<h3>Customer notifications</h3>
<table><tr><th>Id</th><th>Kind</th><th>Customer</th><th>Known at</th><th>Due by</th><th>Sent</th><th>Authorised by</th></tr>
{% for n in notes %}<tr><td>{{n.id}}</td><td>{{n.kind}}</td><td>{{n.customer_id}}</td><td>{{n.detected_at[11:16]}}</td><td>{{n.due_at[11:16]}}</td>
<td>{% if n.sent_at %}<span class="tag {{'ok' if n.sent_at<=n.due_at else 'bad'}}">{{n.sent_at[11:16]}}</span>{% else %}{{n.status}}{% endif %}</td><td class=small>{{n.authorised_by}}</td></tr>{% endfor %}</table>
{% endblock %}"""

ENQ = """{% extends 'base' %}{% block body %}
<h2>{{ e.id }} <span class=tag>{{ e.status }}</span></h2>
<div class=grid><div class=card><b>From</b> {{ e.parse.sender or e.source }}<br><b>Customer</b> {{ customer }}<br>
<b>Message</b><pre>{{ e.parse.original_body or e.request.product_text }}</pre>
<b>Linked messages</b> {% for m in e.messages %}<span class=tag>{{m.message_id}} · {{m.relation}}</span> {% endfor %}
{% if e.parse.attachments_not_read %}<p class=small>Attachments not read: {{ e.parse.attachments_not_read|join(', ') }}</p>{% endif %}</div>
<div class=card><b>What is being asked</b><table>
<tr><th>Product</th><td>{{ item_name }}</td></tr><tr><th>Quantity</th><td>{{ e.request.qty }} {{ e.request.unit or '?' }}</td></tr>
<tr><th>Requested date</th><td>{{ e.request.requested_date or '—' }}</td></tr>
<tr><th>Earlier promise claimed</th><td>{% if e.request.previous_promise_claim %}{{ e.request.previous_promise_claim.person }}: {{ e.request.previous_promise_claim.date }}{% else %}—{% endif %}</td></tr></table>
{% if e.parse.questions %}<b>Open questions</b><ul>{% for q in e.parse.questions %}<li>{{ q.question }} <span class=muted>(ask {{q.ask}})</span></li>{% endfor %}</ul>
<form method=post action="/ui/enquiries/{{e.id}}/clarify"><select name=item_id><option value="">product…</option>{% for i in products %}<option value="{{i.id}}" {{'selected' if i.id==e.request.item_id}}>{{i.name}}</option>{% endfor %}</select>
<input name=qty size=6 value="{{ e.request.qty or '' }}"> <select name=unit><option value="">unit</option><option>pcs</option><option>set</option></select>
<input name=requested_date type=date value="{{ e.request.requested_date or '' }}"> <button>Fill in</button></form>{% endif %}
{% if e.status not in ('NEEDS_CLARIFICATION','COMMITTED') %}<form method=post action="/ui/enquiries/{{e.id}}/answer"><button>Answer again now</button></form>{% endif %}
</div></div>
{% for a in answers %}<div class=card><h3>Answer {{ a.id }} <span class="muted small">given {{ a.asked_at[:19].replace('T',' ') }} by {{ a.asked_by }} · wording: {{ a.wording_source }}</span></h3>
<pre>{{ a.wording }}</pre><a href="/ui/answers/{{a.id}}/replay">Replay this answer exactly as given</a></div>{% endfor %}
{% for h in holds %}<div class=card><b>Hold {{h.id}}</b> <span class=tag>{{h.status}}</span> promised {{h.promised_date}} · expires {{h.expires_at[:16].replace('T',' ')}}
{% if h.quotation_id %}· quotation {{h.quotation_id}}{% endif %}{% if h.commitment_id %}· <a href="/ui/commitments/{{h.commitment_id}}">{{h.commitment_id}}</a>{% endif %}
{% if h.status=='PROVISIONAL' %}<form method=post action="/ui/holds/{{h.id}}/offer"><input name=reason size=50 placeholder="why you are sending this offer" required> <button>Send offer to customer</button></form>{% endif %}
{% if h.status=='OFFERED' %}<form method=post action="/ui/holds/{{h.id}}/accept"><input name=customer_reference placeholder="customer PO" size=12> <input name=reason size=40 placeholder="how the customer accepted" required> <button>Record acceptance</button></form>{% endif %}
</div>{% endfor %}
{% if answers %}<div class=card><form method=post action="/ui/enquiries/{{e.id}}/override">Promise a different date anyway: <input name=date type=date> <input name=reason size=30 placeholder=reason required> <button>Request</button></form></div>{% endif %}
{% endblock %}"""

IMPACT = """{% extends 'base' %}{% block body %}
<h2>{{ i.id }} <span class=tag>{{ i.status }}</span> <span class="muted small">detected {{ r.detected_at[:16].replace('T',' ') }}</span></h2>
{% if i.superseded_by %}<p class=flash>Superseded by <a href="/ui/impacts/{{i.superseded_by}}">{{i.superseded_by}}</a></p>{% endif %}
<b>What changed</b><ul>{% for t in r.triggers %}<li>{{t.type}} ({{t.source}}): {{ t.payload|tojson }} <span class=muted>happened {{t.occurred_at[:16]}}, recorded {{t.recorded_at[:16]}}</span></li>{% endfor %}</ul>
<h3>Every promise at risk</h3><table><tr><th>Order</th><th>Customer</th><th>Item</th><th>Qty</th><th>Committed</th><th>Now projected</th><th>Late by</th><th>P(on time)</th><th>Why</th></tr>
{% for a in r.at_risk %}<tr><td>{{a.sales_order_id}}</td><td>{{a.customer}}</td><td>{{a.item}}</td><td>{{a.qty}}</td><td>{{a.committed}}</td><td>{{a.delivery}}</td><td>{{a.late_by_working_days}} wd</td><td>{{ '%.0f'|format(a.p_on_time*100) }}%</td>
<td class=small>lines {{a.lines|join(', ')}}{% if a.material_delay_working_days %}; material +{{a.material_delay_working_days}} wd{% endif %}</td></tr>{% endfor %}</table>
<p><b>Risk of doing nothing:</b> {{ r.proposals[0].risk_of_doing_nothing.commitments_late }} commitments late by {{ r.proposals[0].risk_of_doing_nothing.total_working_days_late }} working days in total;
expected misses {{ r.proposals[0].risk_of_doing_nothing.expected_missed_commitments }}; {{ r.proposals[0].risk_of_doing_nothing.customers_affected }} customers.</p>
{% if r.offers_at_risk %}<p class=flash>Open offers that lost their capacity: {% for o in r.offers_at_risk %}{{o.hold_id}} ({{o.enquiry_id}}) {% endfor %}— answer them again.</p>{% endif %}
<h3>Proposals</h3><div class=grid>{% for p in r.proposals %}<div class=card><b>{{p.id}} · {{p.title}}</b><p>{{p.action}}</p>
<p><b>Outcome protected:</b> {{p.outcome_protected}}</p><p><b>Cost:</b> {{ '{:,}'.format(p.cost.amount) }} {{p.cost.currency}} — {{p.cost.detail}}</p>
<p><b>Still late:</b> {{ p.still_late|join(', ') or 'none' }}</p>
<p><b>Others who move:</b> {% for o in p.others_moved %}<span class="tag {{'bad' if o.becomes_late}}">{{o.sales_order_id}} {{ '%+d'|format(o.delta_working_days or 0) }}wd</span> {% else %}none{% endfor %}</p>
<p class=small>{{ p.changes.work_orders|length }} work orders change{% if p.changes.overtime %}, {{p.changes.overtime|length}} overtime window(s){% endif %}</p>
{% if i.status=='OPEN' %}<form method=post action="/ui/impacts/{{i.id}}/decide"><input type=hidden name=proposal_id value="{{p.id}}"><input name=reason size=28 placeholder="reason (recorded)" required> <button>Decide {{p.id}}</button></form>{% endif %}
</div>{% endfor %}</div>{% endblock %}"""

LIST = """{% extends 'base' %}{% block body %}<h2>{{ heading }}</h2>{{ content|safe }}{% endblock %}"""

env = Environment(loader=DictLoader({"base": BASE, "home": HOME, "enq": ENQ, "impact": IMPACT, "list": LIST}),
                  autoescape=select_autoescape(default=True, default_for_string=True))


def _ctx(request: Request, factory: str | None = None, **kw):
    fs = registered_factories()
    return {"factories": fs, "factory": factory or request.cookies.get("factory") or (fs[0] if fs else ""), "now": clock.now_iso(),
            "llm": config.llm_enabled(), "user": request.cookies.get("user", "Planner"), "role": request.cookies.get("role", "planner"),
            "roles": sorted(decide.ROLES), "flash": request.query_params.get("flash")} | kw


def _render(name, **ctx):
    return HTMLResponse(env.get_template(name).render(**ctx))


def _back(url: str, flash: str = "") -> RedirectResponse:
    return RedirectResponse(url + (("&" if "?" in url else "?") + "flash=" + quote(flash) if flash else ""), status_code=303)


def _who(request: Request):
    return request.cookies.get("user", "Planner"), request.cookies.get("role", "planner")


def mount(app):
    @app.get("/ui", response_class=HTMLResponse)
    def home(request: Request, factory: str | None = None):
        ctx = _ctx(request, factory)
        f = ctx["factory"]
        if not f:
            return HTMLResponse("No factory registered yet. Run: python -m scripts.load_factory seed/factory_a/bundle.json")
        cl = clients(f)
        custs = {c["id"]: c["name"] for c in cl.erp.customers()}
        items = cl.erp.items()
        names = {i["id"]: i["name"] for i in items}
        enqs = []
        for r in db.conn().execute("SELECT * FROM enquiries WHERE factory_id=? ORDER BY created_at DESC LIMIT 30", (f,)):
            q = json.loads(r["request"])
            enqs.append({"id": r["id"], "customer": custs.get(r["customer_id"], r["customer_id"]), "status": r["status"], "created_at": r["created_at"],
                         "summary": f"{q.get('qty') or '?'} {q.get('unit') or ''} {names.get(q.get('item_id'), q.get('item_id') or '?')} by {q.get('requested_date') or '—'}"})
        imps = []
        for r in db.conn().execute("SELECT id, detected_at, report FROM impacts WHERE factory_id=? AND status='OPEN' ORDER BY detected_at DESC", (f,)):
            rep = json.loads(r["report"])
            imps.append({"id": r["id"], "detected_at": r["detected_at"], "n": len(rep["at_risk"]), "props": ", ".join(p["kind"] for p in rep["proposals"])})
        now = clock.now_iso()
        holds = [dict(r) for r in db.conn().execute("SELECT * FROM holds WHERE factory_id=? AND status IN ('PROVISIONAL','OFFERED') AND expires_at>? ORDER BY created_at DESC", (f, now))]
        notes = [dict(r) for r in db.conn().execute("SELECT * FROM notifications WHERE factory_id=? ORDER BY detected_at DESC, id DESC LIMIT 25", (f,))]
        from datetime import timedelta
        today = clock.now().date()
        resp = _render("home", **ctx, fname=cl.production.factory().get("name", f), customers=[{"id": k, "name": v} for k, v in custs.items()],
                       products=[i for i in items if i["kind"] == "FINISHED"], lines=cl.production.list("lines"), enqs=enqs, impacts=imps,
                       holds=holds, notes=notes, tomorrow=(today + timedelta(days=1)).isoformat(), dayafter=(today + timedelta(days=2)).isoformat())
        resp.set_cookie("factory", f)
        return resp

    @app.post("/ui/whoami")
    def whoami(request: Request, user: str = Form(...), role: str = Form(...)):
        r = _back(request.headers.get("referer", "/ui"))
        r.set_cookie("user", user)
        r.set_cookie("role", role)
        return r

    @app.post("/ui/ask")
    def ask(request: Request, factory: str = Form(...), mode: str = Form("hold"), customer_id: str = Form(""), item_id: str = Form(""),
            qty: str = Form(""), unit: str = Form("pcs"), requested_date: str = Form("")):
        user, role = _who(request)
        if mode == "whatif":
            res = run_answer(factory, None, {"customer_id": customer_id or None, "item_id": item_id, "qty": float(qty), "unit": unit,
                                             "requested_date": requested_date or None}, user, kind="WHAT_IF", hold=False)
            return _render("list", **_ctx(request, factory), title="What-if", heading=f"What-if {res['answer_id']} (nothing held)",
                           content=f"<pre>{_esc(res['wording'])}</pre>")
        e = enquiries.create_from_rep(factory, {"customer_id": customer_id, "item_id": item_id, "qty": qty, "unit": unit,
                                                "requested_date": requested_date}, user)
        if e["status"] == "READY":
            en = enquiries.get(e["enquiry_id"])
            run_answer(factory, en["id"], en["request"], user)
        return _back(f"/ui/enquiries/{e['enquiry_id']}")

    @app.post("/ui/mail")
    def mail(request: Request, factory: str = Form(...), sender: str = Form(...), body: str = Form(...)):
        cl = clients(factory)
        mid = f"UI-{clock.now().strftime('%Y%m%d%H%M%S%f')}"
        cl.mailbox.post(f"/factories/{factory}/messages", {"message_id": mid, "sender": sender, "subject": "Enquiry", "body": body})
        out = impactmod.tick(factory)
        m = next((x for x in out["messages"] if x["message_id"] == mid), {})
        return _back(f"/ui/enquiries/{m['enquiry_id']}" if m.get("enquiry_id") else f"/ui?factory={factory}", f"Mailbox: {m.get('outcome', 'processed')}")

    @app.post("/ui/downtime")
    def downtime(request: Request, factory: str = Form(...), line_id: str = Form(...), start: str = Form(...), end: str = Form(...), reason: str = Form("")):
        cl = clients(factory)
        tz = clock.now_iso()[-6:]
        cl.production.post(f"/factories/{factory}/downtime", {"line_id": line_id, "start": start[:16] + ":00" + tz, "end": end[:16] + ":00" + tz, "reason": reason})
        out = impactmod.tick(factory)
        imp = (out.get("impact") or {}).get("impact_id")
        return _back(f"/ui/impacts/{imp}" if imp else f"/ui?factory={factory}", "Downtime recorded and checked")

    @app.post("/ui/tick")
    def tick(request: Request, factory: str = Form(...)):
        out = impactmod.tick(factory)
        return _back(f"/ui?factory={factory}", f"Checked: {len(out['messages'])} message(s), {out['triggers']} change(s), {len(out['expired'])} hold(s) expired")

    @app.post("/ui/clock")
    def move_clock(request: Request, minutes: float = Form(...)):
        t = clock.advance(minutes)
        return _back(request.headers.get("referer", "/ui").split("?flash")[0].split("&flash")[0], f"Clock moved to {t.isoformat()[:16].replace('T', ' ')}")

    @app.get("/ui/enquiries/{eid}", response_class=HTMLResponse)
    def enquiry(request: Request, eid: str):
        e = enquiries.get(eid)
        cl = clients(e["factory_id"])
        items = cl.erp.items()
        cust = next((c["name"] for c in cl.erp.customers() if c["id"] == e["customer_id"]), e["customer_id"])
        answers = [dict(r) for r in db.conn().execute("SELECT id, asked_at, asked_by, wording, wording_source FROM answers WHERE enquiry_id=? ORDER BY asked_at DESC", (eid,))]
        holds = [dict(r) for r in db.conn().execute("SELECT * FROM holds WHERE enquiry_id=? ORDER BY created_at DESC", (eid,))]
        return _render("enq", **_ctx(request, e["factory_id"]), title=eid, e=e, customer=cust, answers=answers, holds=holds,
                       item_name=next((i["name"] for i in items if i["id"] == e["request"].get("item_id")), "?"),
                       products=[i for i in items if i["kind"] == "FINISHED"])

    @app.post("/ui/enquiries/{eid}/clarify")
    def clarify(request: Request, eid: str, item_id: str = Form(""), qty: str = Form(""), unit: str = Form(""), requested_date: str = Form("")):
        user, role = _who(request)
        out = enquiries.clarify(eid, {"item_id": item_id, "qty": qty, "unit": unit, "requested_date": requested_date}, user)
        if out["status"] == "READY":
            e = enquiries.get(eid)
            run_answer(e["factory_id"], eid, e["request"], user)
        return _back(f"/ui/enquiries/{eid}")

    @app.post("/ui/enquiries/{eid}/answer")
    def reanswer(request: Request, eid: str):
        user, _ = _who(request)
        e = enquiries.get(eid)
        run_answer(e["factory_id"], eid, e["request"], user)
        return _back(f"/ui/enquiries/{eid}")

    @app.post("/ui/enquiries/{eid}/override")
    def override(request: Request, eid: str, date: str = Form(...), reason: str = Form(...)):
        user, role = _who(request)
        out = offers.request_override(eid, {"date": date, "reason": reason}, user, role)
        return _back(f"/ui/enquiries/{eid}", out["why"])

    @app.post("/ui/holds/{hid}/offer")
    def offer(request: Request, hid: str, reason: str = Form(...)):
        user, role = _who(request)
        h = holdmod.get(hid)
        try:
            offers.send_offer(hid, user, role, reason)
            msg = "Offer sent"
        except (offers.Conflict, decide.Forbidden) as ex:
            msg = str(ex)
        return _back(f"/ui/enquiries/{h['enquiry_id']}", msg)

    @app.post("/ui/holds/{hid}/accept")
    def accept(request: Request, hid: str, reason: str = Form(...), customer_reference: str = Form("")):
        user, role = _who(request)
        h = holdmod.get(hid)
        try:
            r = offers.accept(hid, user, role, reason, customer_reference or None)
            msg = f"Committed as {r['commitment_id']}"
        except (offers.Conflict, decide.Forbidden) as ex:
            msg = str(ex)
        return _back(f"/ui/enquiries/{h['enquiry_id']}", msg)

    @app.get("/ui/answers/{aid}/replay", response_class=HTMLResponse)
    def replay(request: Request, aid: str):
        from engine.replay import replay as rp
        r = rp(aid)
        ag = r["as_given"]
        html = (f"<p>Given {r['asked_at'][:19].replace('T', ' ')} by {_esc(r['asked_by'])} · algorithm {r['algorithm_version']} · "
                f"inputs taken {r['inputs']['snapshot_taken_at'][:19]} · open offers seen {r['inputs']['open_offers_seen']}</p>"
                f"<p><b>Re-run on the stored inputs:</b> {'identical' if r['verification']['identical'] else 'DIFFERENT: ' + _esc(json.dumps(r['verification']['differences']))}</p>"
                f"<h3>The answer as it was given</h3><pre>{_esc(r['wording_as_given'] or '')}</pre>"
                f"<h3>Known since</h3><p>{_esc(r['known_since']['note'])}</p><table><tr><th>Fact</th><th>Happened</th><th>System told</th><th>Detail</th></tr>"
                + "".join(f"<tr><td>{_esc(k['type'])}</td><td>{k['occurred_at'][:16]}</td><td>{k['recorded_at'][:16]}</td><td class=small>{_esc(json.dumps(k['payload']))}</td></tr>"
                          for k in r["known_since"]["facts_true_then_but_recorded_later"]) + "</table>")
        if r.get("what_happened_next"):
            w = r["what_happened_next"]
            html += f"<h3>What happened next</h3><p>Commitment {w['commitment_id']}: committed date now {w['committed_date_now']}.</p><table><tr><th>Version</th><th>Date</th><th>Why</th><th>Decision</th><th>Recorded</th></tr>" + "".join(
                f"<tr><td>{v['version']}</td><td>{v['committed_date']}</td><td>{_esc(v['reason'])}</td><td>{v['decision_id'] or ''}</td><td>{v['recorded_at'][:16]}</td></tr>" for v in w["versions"]) + "</table>"
        return _render("list", **_ctx(request, r["factory_id"]), title=f"Replay {aid}", heading=f"Replay of {aid}", content=html)

    @app.get("/ui/impacts", response_class=HTMLResponse)
    def impacts(request: Request, factory: str | None = None):
        ctx = _ctx(request, factory)
        rows = db.conn().execute("SELECT id, status, detected_at, decision_id, superseded_by, report FROM impacts WHERE factory_id=? ORDER BY detected_at DESC, id DESC", (ctx["factory"],)).fetchall()
        html = "<table><tr><th>Impact</th><th>Status</th><th>Detected</th><th>At risk</th><th>Decision</th></tr>" + "".join(
            f"<tr><td><a href='/ui/impacts/{r['id']}'>{r['id']}</a></td><td>{r['status']}</td><td>{r['detected_at'][:16]}</td><td>{len(json.loads(r['report'])['at_risk'])}</td><td>{r['decision_id'] or ''}</td></tr>" for r in rows) + "</table>"
        return _render("list", **ctx, title="Changes", heading="Factory changes and their impact", content=html)

    @app.get("/ui/impacts/{iid}", response_class=HTMLResponse)
    def impact(request: Request, iid: str):
        i = impactmod.get(iid)
        return _render("impact", **_ctx(request, i["factory_id"]), title=iid, i=i, r=i["report"])

    @app.post("/ui/impacts/{iid}/decide")
    def decide_impact(request: Request, iid: str, proposal_id: str = Form(...), reason: str = Form(...)):
        user, role = _who(request)
        try:
            r = impactmod.decide_impact(iid, proposal_id, user, role, reason)
            msg = f"Applied {r['applied']}: {r['work_orders_changed']} work orders changed; {len(r['committed_dates_changed'])} committed dates moved and those customers notified"
        except (offers.Conflict, decide.Forbidden) as ex:
            msg = str(ex)
        return _back(f"/ui/impacts/{iid}", msg)

    @app.get("/ui/commitments", response_class=HTMLResponse)
    def commitments(request: Request, factory: str | None = None, at_risk: int = 0):
        ctx = _ctx(request, factory)
        cl = clients(ctx["factory"])
        names = {c["id"]: c["name"] for c in cl.erp.customers()}
        rows = []
        for r in db.conn().execute("SELECT * FROM commitments WHERE factory_id=? AND status='ACTIVE' ORDER BY committed_date", (ctx["factory"],)):
            p = json.loads(r["projection"]) if r["projection"] else {}
            if at_risk and not p.get("at_risk"):
                continue
            rows.append(f"<tr><td><a href='/ui/commitments/{r['id']}'>{r['id']}</a></td><td>{r['sales_order_id']}</td><td>{_esc(names.get(r['customer_id'], r['customer_id']))}</td>"
                        f"<td>{r['item_id']}</td><td>{r['qty']:g} {r['unit']}</td><td>{r['committed_date']}</td><td>{p.get('delivery') or '—'}</td>"
                        f"<td>{'' if not p else ('%.0f%%' % (p.get('p_on_time', 0) * 100))}</td><td>{'<span class=\"tag bad\">at risk</span>' if p.get('at_risk') else ''}</td>"
                        f"<td><form class=inline method=post action='/ui/expedite'><input type=hidden name=factory value='{ctx['factory']}'><input type=hidden name=so value='{r['sales_order_id']}'><button class=small>what if first?</button></form></td></tr>")
        html = (f"<p><a href='?factory={ctx['factory']}&at_risk=1'>Only at risk</a> · <a href='?factory={ctx['factory']}'>All</a> · projections as of the last check</p>"
                "<table><tr><th>Commitment</th><th>Order</th><th>Customer</th><th>Item</th><th>Qty</th><th>Committed</th><th>Projected</th><th>P(on time)</th><th></th><th></th></tr>" + "".join(rows) + "</table>")
        return _render("list", **ctx, title="Commitments", heading=f"Commitments ({len(rows)})", content=html)

    @app.get("/ui/commitments/{cid}", response_class=HTMLResponse)
    def commitment(request: Request, cid: str):
        r = db.conn().execute("SELECT * FROM commitments WHERE id=?", (cid,)).fetchone()
        vs = db.conn().execute("SELECT * FROM commitment_versions WHERE commitment_id=? ORDER BY version", (cid,)).fetchall()
        ns = db.conn().execute("SELECT * FROM notifications WHERE commitment_id=? ORDER BY detected_at", (cid,)).fetchall()
        html = (f"<p>{r['sales_order_id']} · {r['item_id']} · {r['qty']:g} {r['unit']} · customer {r['customer_id']} · source {r['source']}</p>"
                "<h3>Committed date history</h3><table><tr><th>Version</th><th>Date</th><th>Why</th><th>Decision</th><th>Recorded</th></tr>" + "".join(
                    f"<tr><td>{v['version']}</td><td>{v['committed_date']}</td><td>{_esc(v['reason'])}</td><td>{v['decision_id'] or ''}</td><td>{v['recorded_at'][:16]}</td></tr>" for v in vs) +
                "</table><h3>What the customer was told</h3><table><tr><th>Kind</th><th>Known</th><th>Due</th><th>Sent</th><th>Authority</th><th>Message</th></tr>" + "".join(
                    f"<tr><td>{n['kind']}</td><td>{n['detected_at'][:16]}</td><td>{n['due_at'][11:16]}</td><td>{(n['sent_at'] or n['status'])[:16]}</td><td class=small>{n['authorised_by']}</td><td class=small>{_esc(json.loads(n['email'])['body'])}</td></tr>" for n in ns) +
                f"</table><h3>Current projection</h3><pre>{_esc(json.dumps(json.loads(r['projection']) if r['projection'] else {}, indent=1))}</pre>")
        return _render("list", **_ctx(request, r["factory_id"]), title=cid, heading=f"Commitment {cid} — committed {r['committed_date']}", content=html)

    @app.post("/ui/expedite", response_class=HTMLResponse)
    def expedite(request: Request, factory: str = Form(...), so: str = Form(...)):
        user, role = _who(request)
        from engine.app import expedite as ex
        r = ex({"factory_id": factory, "sales_order_id": so}, user, role)
        s = r["summary"]
        html = (f"<p>If <b>{so}</b> runs first: its delivery moves from {s['target_from']} to {s['target_to']}. {s['orders_moved_later']} other order(s) move later; "
                f"{s['orders_becoming_late']} would miss their committed date.</p><p class=flash>{_esc(r['decision'])}</p>"
                "<table><tr><th>Order</th><th>Customer</th><th>Committed</th><th>Was</th><th>Would be</th><th>Change</th><th>Late after?</th></tr>" + "".join(
                    f"<tr><td>{m['sales_order_id']}</td><td>{_esc(m['customer'] or '')}</td><td>{m['committed']}</td><td>{m['from']}</td><td>{m['to']}</td><td>{(m['delta_working_days'] or 0):+d} wd</td><td>{'yes' if m['late_after'] else ''}</td></tr>"
                    for m in r["moves"]) + "</table>")
        return _render("list", **_ctx(request, factory), title="What if", heading="What if this order jumps the queue?", content=html)

    @app.get("/ui/approvals", response_class=HTMLResponse)
    def approvals(request: Request):
        rows = db.conn().execute("SELECT * FROM approvals ORDER BY created_at DESC").fetchall()
        html = "<table><tr><th>Id</th><th>Kind</th><th>Subject</th><th>Requested by</th><th>Route to</th><th>Status</th><th>Detail</th><th></th></tr>" + "".join(
            f"<tr><td>{r['id']}</td><td>{r['kind']}</td><td>{r['subject_id']}</td><td>{_esc(r['requested_by'])}</td><td>{r['route_to_role']}</td><td>{r['status']}</td>"
            f"<td class=small>{_esc(json.loads(r['payload']).get('why_declined') or json.dumps(json.loads(r['payload']))[:200])}</td><td>"
            + (f"<form method=post action='/ui/approvals/{r['id']}'><input name=reason size=16 placeholder=reason required><button name=decision value=APPROVED>Approve</button><button name=decision value=REJECTED>Reject</button></form>" if r["status"] == "PENDING" else "")
            + "</td></tr>" for r in rows) + "</table>"
        return _render("list", **_ctx(request), title="Approvals", heading="Approvals", content=html)

    @app.post("/ui/approvals/{aid}")
    def approve(request: Request, aid: str, decision: str = Form(...), reason: str = Form(...)):
        user, role = _who(request)
        try:
            offers.decide_approval(aid, decision, user, role, reason)
            msg = f"{aid}: {decision}"
        except (offers.Conflict, decide.Forbidden) as ex:
            msg = str(ex)
        return _back("/ui/approvals", msg)

    @app.get("/ui/calibration", response_class=HTMLResponse)
    def calibration(request: Request, factory: str | None = None):
        ctx = _ctx(request, factory)
        from engine.app import calibration as cal
        c = cal(ctx["factory"])
        html = (f"<p>Method {c['method']} (shrinkage k={c['k']}). Fitted on {c['train_jobs']} jobs {' to '.join(c['train_period'] or [])}, scored on the later {c['test_jobs']} jobs {' to '.join(c['test_period'] or [])}.</p>"
                f"<p><b>Brier score</b> {c['brier_score']} (lower is better) vs {c['brier_baseline_constant_rate']} for one factory-wide rate.</p>"
                "<h3>On-time at zero slack, by line (test period)</h3><table><tr><th>Line</th><th>Jobs</th><th>Predicted</th><th>Actual</th></tr>" + "".join(
                    f"<tr><td>{k}</td><td>{v['jobs']}</td><td>{v['predicted_on_time']:.0%}</td><td>{v['actual_on_time']:.0%}</td></tr>" for k, v in c["per_line_slack0"].items()) +
                "</table><h3>Reliability</h3><table><tr><th>Predicted band</th><th>N</th><th>Mean predicted</th><th>Observed</th></tr>" + "".join(
                    f"<tr><td>{b['bin']}</td><td>{b['n']}</td><td>{b['mean_predicted']:.2f}</td><td>{b['observed_rate']:.2f}</td></tr>" for b in c["reliability"]) + "</table>")
        return _render("list", **ctx, title="Likelihood check", heading="How good are the likelihoods?", content=html)

    @app.get("/ui/customers", response_class=HTMLResponse)
    def customers(request: Request, factory: str | None = None):
        ctx = _ctx(request, factory)
        from engine.notify import token_for
        from engine.config import DEFAULT_URLS
        feed = json.loads(db.conn().execute("SELECT urls FROM factories WHERE id=?", (ctx["factory"],)).fetchone()["urls"]).get("customer_feed", DEFAULT_URLS["customer_feed"])
        html = "<p>The customer view is served by the customer feed service, which holds only what customers may see. Demo tokens:</p><table><tr><th>Customer</th><th>Open their view</th></tr>" + "".join(
            f"<tr><td>{_esc(c['name'])}</td><td><a href='{feed}/ui?token={token_for(ctx['factory'], c['id'])}' target=_blank>{token_for(ctx['factory'], c['id'])}</a></td></tr>"
            for c in clients(ctx["factory"]).erp.customers()) + "</table>"
        return _render("list", **ctx, title="Customers", heading="Customer view", content=html)


def _esc(s: str) -> str:
    import html
    return html.escape(str(s))
