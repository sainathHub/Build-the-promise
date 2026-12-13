"""Load a factory bundle through the documented stand-in interfaces, then register it.

    python -m scripts.load_factory seed/factory_a/bundle.json
    python -m scripts.load_factory their_factory.json --erp http://host:9002 --production http://host:9003 ...

This is the same path a reviewer uses to load their own data.
"""
import argparse
import json

import httpx

from engine.config import DEFAULT_URLS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle")
    ap.add_argument("--engine", default="http://127.0.0.1:8700")
    for k, v in DEFAULT_URLS.items():
        ap.add_argument(f"--{k.replace('_', '-')}", default=v)
    a = ap.parse_args()
    b = json.load(open(a.bundle))
    fid = b["factory"]["id"]
    urls = {"erp": a.erp, "production": a.production, "mailbox": a.mailbox, "customer_feed": a.customer_feed}
    with httpx.Client(timeout=120) as h:
        for name, body in (("erp", b["erp"]), ("production", b["production"] | {"factory": b["factory"]}), ("mailbox", b.get("mailbox", {}))):
            r = h.post(f"{urls[name]}/factories/{fid}/import", json=body)
            r.raise_for_status()
            print(f"{fid}: {name} imported {r.json()['imported']}")
        r = h.post(f"{a.engine}/factories", json={"factory_id": fid, "urls": urls})
        r.raise_for_status()
        print(f"{fid}: registered with engine: {r.json()}")


if __name__ == "__main__":
    main()
