"""Mailbox stand-in: inbound enquiries, customer replies, internal forwards,
threads, attachments, and outbound mail sent by the engine."""
from fastapi import Body, Header, HTTPException
from pydantic import BaseModel

from common import clock
from common.standin import make_app

app, store = make_app("mailbox", "Mailbox stand-in")


class Attachment(BaseModel):
    filename: str
    content_type: str = "application/octet-stream"
    size: int = 0


class MessageIn(BaseModel):
    message_id: str
    thread_id: str | None = None
    in_reply_to: str | None = None
    sender: str
    to: list[str] = []
    subject: str = ""
    body: str = ""
    kind: str = "INBOUND"  # INBOUND | INTERNAL_FORWARD | OUTBOUND
    attachments: list[Attachment] = []
    received_at: str | None = None


@app.post("/factories/{factory_id}/import")
def import_bundle(factory_id: str, bundle: dict = Body(...)):
    with store.tx() as c:
        c.execute("DELETE FROM docs WHERE factory_id=?", (factory_id,))
        for m in bundle.get("messages", []):
            store.put(c, factory_id, "messages", m["message_id"], m)
        store.emit(c, factory_id, "FACTORY_IMPORTED", {"messages": len(bundle.get("messages", []))}, source="import")
    return {"factory_id": factory_id, "imported": len(bundle.get("messages", []))}


@app.post("/factories/{factory_id}/messages")
def receive(factory_id: str, m: MessageIn):
    """Deliver a message into the mailbox. The same message_id twice is stored once."""
    with store.tx() as c:
        existing = store.get(factory_id, "messages", m.message_id, c)
        if existing:
            return existing | {"duplicate": True}
        data = m.model_dump()
        data["thread_id"] = data["thread_id"] or m.message_id
        data["received_at"] = data["received_at"] or clock.now_iso()
        store.put(c, factory_id, "messages", m.message_id, data)
        store.emit(c, factory_id, "MESSAGE_RECEIVED" if m.kind != "OUTBOUND" else "MESSAGE_SENT",
                   {"message_id": m.message_id, "thread_id": data["thread_id"], "kind": m.kind},
                   occurred_at=data["received_at"], source="external" if m.kind != "OUTBOUND" else "engine")
    return data


@app.get("/factories/{factory_id}/messages/{message_id}")
def get_message(factory_id: str, message_id: str):
    m = store.get(factory_id, "messages", message_id)
    if not m:
        raise HTTPException(404, "message not found")
    return m


@app.get("/factories/{factory_id}/messages")
def list_messages(factory_id: str, kind: str | None = None):
    rows = store.all(factory_id, "messages")
    return sorted([m for m in rows if not kind or m["kind"] == kind], key=lambda m: m["received_at"])


@app.get("/factories/{factory_id}/threads/{thread_id}")
def thread(factory_id: str, thread_id: str):
    rows = [m for m in store.all(factory_id, "messages") if m["thread_id"] == thread_id]
    return sorted(rows, key=lambda m: m["received_at"])


class OutboundIn(BaseModel):
    to: str
    subject: str
    body: str
    thread_id: str | None = None
    in_reply_to: str | None = None
    customer_id: str | None = None


@app.post("/factories/{factory_id}/outbound")
def send(factory_id: str, o: OutboundIn, idempotency_key: str = Header(...)):
    """Send mail to a customer. One message per idempotency key."""
    mid = f"OUT-{idempotency_key}"
    return receive(factory_id, MessageIn(message_id=mid, thread_id=o.thread_id or mid, in_reply_to=o.in_reply_to,
                                         sender="sales@factory", to=[o.to], subject=o.subject, body=o.body,
                                         kind="OUTBOUND"))
