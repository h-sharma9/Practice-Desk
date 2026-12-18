"""One firm per identity. Every resource lookup starts from the server-side session."""

import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import time
from collections import deque
from contextlib import asynccontextmanager
from threading import Lock

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image
from pydantic import BaseModel, Field

from .search import answer
from .store import (
    DATA,
    MAX_BYTES,
    PUBLIC,
    ROOT,
    accept,
    account,
    allowed,
    assign,
    db,
    hashed,
    init,
    label,
    uid,
    verify,
)


@asynccontextmanager
async def lifespan(app):
    init()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
templates = Jinja2Templates(directory=ROOT / "templates")
COOKIE = dict(httponly=True, secure=os.getenv("COOKIE_SECURE") == "1", samesite="lax")
DUMMY = hashed(uid())
AUTH_LIMIT = int(os.getenv("DESK_LOGIN_LIMIT", "0"))
_attempts = deque()
_attempt_lock = Lock()


@app.get("/healthz")
def health():
    """Report readiness without exposing jobs, filenames or tenant details."""
    try:
        with db() as c:
            c.execute("SELECT 1 FROM jobs LIMIT 1").fetchone()
        if os.getenv("DESK_REQUIRE_WORKER") == "1":
            age = time.time() - (DATA / "worker.alive").stat().st_mtime
            if not 0 <= age < 30:
                raise OSError("Worker heartbeat expired")
    except (OSError, sqlite3.Error):
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ok"}


def check_auth_limit(email):
    if AUTH_LIMIT <= 0:
        return
    key = hashlib.sha256(email.encode()).digest()
    with _attempt_lock:
        now = time.monotonic()
        while _attempts and _attempts[0][0] <= now - 60:
            _attempts.popleft()
        if len(_attempts) >= AUTH_LIMIT or sum(k == key for _, k in _attempts) >= 10:
            raise HTTPException(
                429, "Too many attempts. Try again in a minute.", headers={"Retry-After": "60"}
            )
        _attempts.append((now, key))


@app.middleware("http")
async def secure(request: Request, call_next):
    if request.method == "POST":
        length = request.headers.get("content-length", "")
        if not re.fullmatch("[0-9]{1,10}", length) or int(length) > (
            MAX_BYTES + 65536 if request.headers.get("content-type", "").startswith("multipart/") else 16384
        ):
            return JSONResponse({"detail": "Request too large or missing length."}, 413)
        if not request.headers.get("x-csrf") or request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "Refresh the page and try again."}, 403)
    response = await call_next(request)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        }
    )
    if COOKIE["secure"]:
        response.headers["Strict-Transport-Security"] = "max-age=86400"
    return response


@app.exception_handler(RequestValidationError)
async def invalid_payload(req, e):
    # Do not echo input fields such as a rejected password.
    return JSONResponse(
        {
            "detail": "Check the submitted fields. Passwords need 10–256 characters."
            if req.url.path == "/auth"
            else "Check the submitted fields."
        },
        422,
    )


@app.exception_handler(ValueError)
async def bad_input(req, e):
    return JSONResponse({"detail": str(e)}, 400)


@app.exception_handler(sqlite3.IntegrityError)
async def conflict(req, e):
    return JSONResponse(
        {"detail": "That name or account is unavailable, or the assignment is invalid."}, 409
    )


def deny():
    raise HTTPException(404, "Unavailable or access removed.")


def session_key(req):
    return hashlib.sha256(req.cookies.get("desk", "").encode()).hexdigest()


def identity(c, req, admin=False):
    u = c.execute(
        """SELECT u.id,u.email,u.role,u.firm,u.epoch,f.name AS practice,s.csrf
        FROM sessions s JOIN users u ON u.id=s.user JOIN firms f ON f.id=u.firm
        WHERE s.token=? AND s.expires>? AND NOT EXISTS
        (SELECT 1 FROM review_firms WHERE firm=u.firm AND expires<=?)""",
        (session_key(req), time.time(), time.time()),
    ).fetchone()
    if not u:
        raise HTTPException(401, "Sign in again.")
    if req.method == "POST" and not hmac.compare_digest(
        req.headers.get("x-csrf", "").encode(), u["csrf"].encode()
    ):
        raise HTTPException(403, "Refresh the page and try again.")
    if admin and u["role"] != "admin":
        deny()
    return u


def workspace(c, req, cid):
    u = identity(c, req)
    client = allowed(c, u, cid)
    if not client:
        deny()
    return u, client


def document(c, req, cid, did, cols=PUBLIC, ready=True, staff=False):
    u, client = workspace(c, req, cid)
    if staff and u["role"] == "client":
        deny()
    row = c.execute(
        f"SELECT {cols} FROM jobs WHERE id=? AND firm=? AND client=?"
        + (" AND state='Ready'" if ready else ""),
        (did, u["firm"], cid),
    ).fetchone()
    if not row:
        deny()
    return row


class Credentials(BaseModel):
    email: str = Field(max_length=240)
    password: str = Field(min_length=10, max_length=256)
    firm: str | None = None
    review_days: int | None = Field(default=None, ge=1, le=90)


@app.get("/login")
def login(req: Request):
    key = uid()
    res = templates.TemplateResponse(request=req, name="login.html", context=dict(csrf=key))
    res.set_cookie("entry", key, max_age=1800, **COOKIE)
    return res


@app.post("/auth")
def auth(req: Request, body: Credentials):
    if not hmac.compare_digest(
        req.cookies.get("entry", "").encode(), req.headers.get("x-csrf", "").encode()
    ):
        raise HTTPException(403, "Refresh and try again.")
    email = body.email.strip().lower()
    check_auth_limit(email)
    if body.firm is None:
        with db() as c:
            row = c.execute(
                """SELECT id,password FROM users u WHERE email=? AND NOT EXISTS
                (SELECT 1 FROM review_firms WHERE firm=u.firm AND expires<=?)""",
                (email, time.time()),
            ).fetchone()
        if not verify(body.password, row["password"] if row else DUMMY) or not row:
            raise HTTPException(401, "Check your email and password.")
        user = row["id"]
    else:
        secret = hashed(body.password)
    token = secrets.token_urlsafe(32)
    with db(True) as c:
        if body.firm is not None:
            fid = uid()
            c.execute("INSERT INTO firms(id,name) VALUES(?,?)", (fid, label(body.firm)))
            if body.review_days is not None:
                c.execute(
                    "INSERT INTO review_firms VALUES(?,?)", (fid, time.time() + body.review_days * 86400)
                )
            user = account(c, fid, email, secret, "admin")
        c.execute("DELETE FROM sessions WHERE expires<? OR token=?", (time.time(), session_key(req)))
        c.execute(
            "INSERT INTO sessions VALUES(?,?,?,?)",
            (hashlib.sha256(token.encode()).hexdigest(), user, uid(), time.time() + 43200),
        )
    res = JSONResponse({"ok": True})
    res.delete_cookie("entry")
    res.set_cookie("desk", token, max_age=43200, **COOKIE)
    return res


@app.post("/logout")
def logout(req: Request):
    with db(True) as c:
        identity(c, req)
        c.execute("DELETE FROM sessions WHERE token=?", (session_key(req),))
    res = JSONResponse({"ok": True})
    res.delete_cookie("desk")
    return res


@app.get("/")
@app.get("/c/{cid}")
@app.get("/c/{cid}/documents")
@app.get("/c/{cid}/view/{did}")
@app.get("/people")
def home(req: Request, cid: str = "", did: str = ""):
    with db() as c:
        try:
            u = identity(c, req, req.url.path == "/people")
        except HTTPException as e:
            if e.status_code == 401:
                return RedirectResponse("/login")
            raise
        clients = c.execute(
            """SELECT id,name FROM clients WHERE firm=? AND
            (?='admin' OR id IN (SELECT client FROM grants WHERE user=? AND firm=?)) ORDER BY name""",
            (u["firm"], u["role"], u["id"], u["firm"]),
        ).fetchall()
        if not cid and req.url.path == "/" and clients:
            return RedirectResponse("/c/" + clients[0]["id"])
        client = allowed(c, u, cid) if cid else None
        if cid and not client:
            deny()
        if did:
            document(c, req, cid, did, staff=True)
        page = (
            "view"
            if did
            else "people"
            if not cid
            else "documents"
            if req.url.path.endswith("/documents")
            else "chat"
        )
        return templates.TemplateResponse(
            request=req,
            name="desk.html",
            context=dict(user=u, csrf=u["csrf"], client=client, clients=clients, page=page, did=did),
        )


class Name(BaseModel):
    name: str


@app.post("/api/clients")
def create_client(req: Request, data: Name):
    with db(True) as c:
        u = identity(c, req, True)
        cid = uid()
        c.execute("INSERT INTO clients(id,firm,name) VALUES(?,?,?)", (cid, u["firm"], label(data.name)))
    return dict(id=cid)


@app.get("/api/people")
def people(req: Request):
    with db() as c:
        u = identity(c, req, True)
        return [
            dict(
                r,
                clients=[
                    a[0]
                    for a in c.execute(
                        "SELECT client FROM grants WHERE firm=? AND user=?", (u["firm"], r["id"])
                    )
                ],
            )
            for r in c.execute("SELECT id,email,role FROM users WHERE firm=? ORDER BY email", (u["firm"],))
        ]


class Access(BaseModel):
    clients: list[str]
    role: str = ""
    email: str = ""


@app.post("/api/people")
def create_member(req: Request, data: Access):
    if data.role not in ("accountant", "client"):
        deny()
    with db() as c:
        identity(c, req, True)
    password = secrets.token_urlsafe(18)
    secret = hashed(password)
    with db(True) as c:
        u = identity(c, req, True)
        member = account(c, u["firm"], data.email, secret, data.role)
        assign(c, u["firm"], member, data.clients)
    return dict(id=member, password=password)


@app.post("/api/people/{member}")
def access(req: Request, member: str, data: Access):
    with db(True) as c:
        u = identity(c, req, True)
        assign(c, u["firm"], member, data.clients)
    return dict(ok=True)


API = "/api/c/{cid}"
DOC = API + "/d/{did}"


@app.get(API)
def listing(req: Request, cid: str):
    with db() as c:
        u, cl = workspace(c, req, cid)
        return dict(
            version=cl["version"],
            documents=[
                dict(d)
                for d in c.execute(
                    f"SELECT {PUBLIC} FROM jobs WHERE firm=? AND client=? ORDER BY created DESC",
                    (u["firm"], cid),
                )
            ],
        )


@app.post(API + "/upload", status_code=202)
def upload(req: Request, cid: str, file: UploadFile):
    with db() as c:
        workspace(c, req, cid)
    data = file.file.read(MAX_BYTES + 1)
    with db(True) as c:
        u, _ = workspace(c, req, cid)
        return accept(c, u, cid, file.filename, data)


@app.get(DOC)
def status(req: Request, cid: str, did: str):
    with db() as c:
        return dict(document(c, req, cid, did, ready=False))


@app.post(DOC + "/retry")
def retry(req: Request, cid: str, did: str):
    with db(True) as c:
        d = document(c, req, cid, did, ready=False, staff=True)
        if d["state"] != "Failed":
            raise HTTPException(409, "Only failed jobs can be retried.")
        c.execute(
            """UPDATE jobs SET state='Queued',attempts=0,due=0,error=NULL,stage='extraction' WHERE id=?""",
            (did,),
        )
    return dict(ok=True)


@app.get(DOC + "/json")
def export(req: Request, cid: str, did: str, download: bool = False):
    with db() as c:
        d = document(c, req, cid, did, "result", staff=True)
        headers = {"Content-Disposition": f'attachment; filename="{did}.json"'} if download else {}
        return Response(d["result"], media_type="application/json", headers=headers)


@app.get(DOC + "/original")
def original(req: Request, cid: str, did: str):
    with db() as c:
        d = document(c, req, cid, did, staff=True)
    return FileResponse(
        DATA / "uploads" / did / "original", filename=d["name"], media_type="application/octet-stream"
    )


@app.get(DOC + "/page/{page}")
def render(req: Request, cid: str, did: str, page: int, crop: int = 0):
    with db() as c:
        d = document(c, req, cid, did, "pages,published")
        if not 1 <= page <= d["pages"]:
            deny()
        path = DATA / "uploads" / did / d["published"] / f"{page}.jpg"
        if not crop:
            return FileResponse(path, media_type="image/jpeg")
        line = (
            c.execute(
                """SELECT json_extract(result,?) FROM jobs WHERE id=?""",
                (f"$.pages[{page - 1}].lines[{crop - 1}].source.box", did),
            ).fetchone()[0]
            if crop > 0
            else None
        )
        if not line:
            deny()
    with Image.open(path) as im:
        x, y, r, b = json.loads(line)
        w, h = im.size
        out = io.BytesIO()
        im.crop(
            (max(0, int(x * w) - 9), max(0, int(y * h) - 9), min(w, int(r * w) + 9), min(h, int(b * h) + 9))
        ).save(out, "PNG")
        return Response(out.getvalue(), media_type="image/png")


def selection(c, req, cid, scope):
    u, cl = workspace(c, req, cid)
    if scope:
        document(c, req, cid, scope)
    return u, cl


class Question(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    scope: str = ""
    thread: str = Field(default="main", pattern=r"^[\w-]{1,64}$")


@app.post(API + "/ask")
def ask(req: Request, cid: str, data: Question):
    if not data.query.strip():
        raise ValueError("Enter a question.")
    with db() as c:
        u, cl = selection(c, req, cid, data.scope)
        result = answer(c, u, cl, data.scope, data.query)
    with db(True) as c:
        fresh, current = selection(c, req, cid, data.scope)
        if fresh["epoch"] != u["epoch"] or cl["version"] != current["version"]:
            raise HTTPException(409, "The workspace changed. Please ask again.")
        c.execute(
            "INSERT INTO messages(firm,client,user,thread,scope,query,answer,created) VALUES(?,?,?,?,?,?,?,?)",
            (u["firm"], cid, u["id"], data.thread, data.scope, data.query, json.dumps(result), time.time()),
        )
    return result


@app.get(API + "/history")
def history(req: Request, cid: str, scope: str = "", thread: str = "main"):
    with db() as c:
        u, cl = selection(c, req, cid, scope)
        args = (u["firm"], cid, u["id"], scope)
        where = " FROM messages WHERE firm=? AND client=? AND user=? AND scope=?"
        chats = c.execute(
            "SELECT thread, max(id) AS latest, query"
            + where
            + " GROUP BY thread ORDER BY latest DESC LIMIT 40",
            args,
        )
        msgs = c.execute(
            "SELECT query,answer" + where + " AND thread=? ORDER BY id DESC LIMIT 50", (*args, thread)
        )
        return dict(
            threads=[dict(t) for t in chats],
            messages=[dict(query=m[0], result=json.loads(m[1])) for m in msgs][::-1],
        )
