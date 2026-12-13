"""Common FastAPI scaffolding for every stand-in: health, event log, import, reset."""
import os
from pathlib import Path

from fastapi import FastAPI, Header

from common import clock
from common.store import Store


def var_path(name: str) -> Path:
    return clock.VAR_DIR / f"{name}.db"


def make_app(name: str, title: str) -> tuple[FastAPI, Store]:
    store = Store(var_path(name))
    app = FastAPI(title=title, description=f"Stand-in for the factory {name} system. Reachable only through this API.")

    @app.get("/health")
    def health():
        return {"service": name, "ok": True, "now": clock.now_iso()}

    @app.get("/factories/{factory_id}/events")
    def events(factory_id: str, after_seq: int = 0, limit: int = 500):
        """Ordered change log. Poll with the last seq you processed."""
        return {"events": store.events(factory_id, after_seq, limit), "last_seq": store.last_seq(factory_id)}

    @app.post("/admin/reset")
    def reset(factory_id: str | None = None):
        store.reset(factory_id)
        return {"reset": True, "factory_id": factory_id}

    return app, store


def idem_key(value: str | None) -> str | None:
    return value
