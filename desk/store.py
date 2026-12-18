import hashlib
import hmac
import os
import re
import secrets
import shutil
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from threading import BoundedSemaphore

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv("DESK_DATA", "data")).resolve()
MAX_BYTES = 24 * 1024**2
PUBLIC = "id,name,format,created,state,stage,attempts,error,pages,warnings"
HASH_SLOTS = BoundedSemaphore(3)


def uid():
    return secrets.token_hex(16)


@contextmanager
def db(write=False):
    con = sqlite3.connect(DATA / "desk.sqlite", timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield con
        con.commit()
    finally:
        con.close()


def init():
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    (DATA / "uploads").mkdir(mode=0o700, exist_ok=True)
    with db() as c:
        c.commit()
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript((ROOT / "schema.sql").read_text())


def hashed(password, salt=None):
    salt = salt or uid()
    with HASH_SLOTS:
        return (
            salt
            + "."
            + hashlib.scrypt(
                password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=2, maxmem=64 * 1024**2
            ).hex()
        )


def verify(password, record):
    return hmac.compare_digest(hashed(password, record.split(".")[0]), record)


def label(name):
    name = " ".join(name.split())
    if not 1 <= len(name) <= 80:
        raise ValueError("Choose a name of 1–80 characters.")
    return name


def account(c, firm, email, password_hash, role, identifier=None):
    email = email.strip().lower()
    if not re.fullmatch(r"[^@\s]{1,100}@[^@\s.][^@\s]{0,120}\.\w{2,24}", email):
        raise ValueError("Enter a valid email address.")
    user = identifier or uid()
    c.execute(
        "INSERT INTO users(id,firm,email,password,role) VALUES(?,?,?,?,?)",
        (user, firm, email, password_hash, role),
    )
    return user


def assign(c, firm, user, clients):
    person = c.execute(
        "SELECT role FROM users WHERE id=? AND firm=? AND role!='admin'", (user, firm)
    ).fetchone()
    if not person or (person[0] == "client" and len(clients) > 1):
        raise ValueError("Client accounts can have one workspace at most.")
    c.execute("DELETE FROM grants WHERE user=? AND firm=?", (user, firm))
    for cid in set(clients):
        c.execute("INSERT INTO grants VALUES(?,?,?)", (user, cid, firm))
    c.execute("UPDATE users SET epoch=epoch+1 WHERE id=?", (user,))


def allowed(c, u, cid):
    return c.execute(
        """SELECT * FROM clients WHERE id=? AND firm=?
        AND (?='admin' OR EXISTS(SELECT 1 FROM grants WHERE user=? AND client=clients.id AND firm=clients.firm))""",
        (cid, u["firm"], u["role"], u["id"]),
    ).fetchone()


def accept(c, u, cid, name, data):
    # Called within an immediate transaction by both the web handler and the local seed tool.
    if not allowed(c, u, cid):
        raise PermissionError
    name = re.sub(r"[^\w .()+-]", "_", (name or "").replace("\\", "/").split("/")[-1]).strip(" .")[-160:]
    kind = Path(name).suffix.lower().lstrip(".")
    if kind == "jpg":
        kind = "jpeg"
    signature = {"pdf": b"%PDF-", "png": b"\x89PNG\r\n\x1a\n", "jpeg": b"\xff\xd8\xff"}
    if len(data) > MAX_BYTES:
        raise ValueError("Over 24 MiB. Split or compress this file.")
    if kind not in signature or not data.startswith(signature[kind]):
        raise ValueError("Use a non-empty PDF, PNG or JPEG matching its extension.")
    sha = hashlib.sha256(data).hexdigest()
    keys = (u["firm"], cid)
    old = c.execute(
        f"SELECT {PUBLIC} FROM jobs WHERE firm=? AND client=? AND sha=?", (*keys, sha)
    ).fetchone()
    if old:
        return dict(old, duplicate=True)
    if shutil.disk_usage(DATA).free < len(data) + 64 * 1024**2:
        raise ValueError("Storage is low. Free space on the data volume before uploading.")
    if (
        kind == "pdf"
        and c.execute(
            "SELECT count(*) FROM jobs WHERE firm=? AND client=? AND format='pdf'", keys
        ).fetchone()[0]
        >= 50
    ):
        raise ValueError("This workspace already has 50 PDFs.")
    doc = uid()
    path = DATA / "uploads" / doc
    path.mkdir(mode=0o700)
    with (path / "original").open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    c.execute(
        "INSERT INTO jobs(id,firm,client,name,sha,format,created) VALUES(?,?,?,?,?,?,?)",
        (doc, *keys, name, sha, kind, time.time()),
    )
    return dict(c.execute(f"SELECT {PUBLIC} FROM jobs WHERE id=?", (doc,)).fetchone(), duplicate=False)
