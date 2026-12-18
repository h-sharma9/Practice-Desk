"""Local-only bootstrap. A private manifest owns the random IDs and passwords."""

import argparse
import json
import os
import secrets
from pathlib import Path

from .store import DATA, accept, account, assign, db, hashed, init, uid

FIXTURES = Path("inputs/UBI_SDE_Dense_Demo_Fixtures")
CLIENTS = ["Juniper Transit", "Meridian Venue Works", "Cedar Fulfilment"]
ROLES = {
    "owner": (0, "admin", []),
    "staff": (0, "accountant", [0, 1]),
    "juniper": (0, "client", [0]),
    "unassigned": (0, "accountant", []),
    "partner": (1, "admin", []),
    "cedar": (1, "accountant", [2]),
}


def seed(load=False):
    init()
    file = DATA / "demo-credentials.json"
    if not file.exists():
        manifest = dict(
            firms=[uid(), uid()],
            clients=[uid() for _ in CLIENTS],
            accounts={
                k: dict(id=uid(), email=k + "@example.test", password=secrets.token_urlsafe(18))
                for k in ROLES
            },
        )
        with os.fdopen(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump(manifest, f, indent=2)
    m = json.loads(file.read_text())
    with db(True) as c:
        for fid, name in zip(m["firms"], ["Alder Accounting", "Birch Advisory"], strict=False):
            c.execute("INSERT OR IGNORE INTO firms(id,name) VALUES(?,?)", (fid, name))
        for i, name in enumerate(CLIENTS):
            c.execute(
                "INSERT OR IGNORE INTO clients(id,firm,name) VALUES(?,?,?)",
                (m["clients"][i], m["firms"][int(i >= 2)], name),
            )
        for key, (n, role, workspaces) in ROLES.items():
            entry = m["accounts"][key]
            fid = m["firms"][n]
            if c.execute("SELECT id FROM users WHERE id=? AND firm=?", (entry["id"], fid)).fetchone():
                continue
            u = account(c, fid, entry["email"], hashed(entry["password"]), role, entry["id"])
            if role != "admin":
                assign(c, fid, u, [m["clients"][j] for j in workspaces])
    if load:
        for i, cid in enumerate(m["clients"], 1):
            folder = next(FIXTURES.glob(f"{i:02}_*"))
            for p in sorted(folder.iterdir()):
                if p.suffix.lower() not in (".pdf", ".jpg", ".png", ".jpeg"):
                    continue
                with db(True) as c:
                    user = c.execute(
                        "SELECT * FROM users WHERE id=?",
                        (m["accounts"]["owner" if i <= 2 else "partner"]["id"],),
                    ).fetchone()
                    accept(c, user, cid, p.name, p.read_bytes())
    return m


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixtures", action="store_true")
    seed(parser.parse_args().fixtures)
    print("Private credentials in", DATA / "demo-credentials.json")
