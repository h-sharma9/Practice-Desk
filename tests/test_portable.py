"""Smoke tests runnable from a public checkout without the private assignment kit."""

import os
import re
import time
from collections import deque

import pymupdf
import pytest
from fastapi.testclient import TestClient

from desk import store, web, worker


@pytest.fixture
def server(monkeypatch, tmp_path):
    for module in (web, store, worker):
        monkeypatch.setattr(module, "DATA", tmp_path)
    monkeypatch.setattr(web, "_attempts", deque())
    with TestClient(web.app) as http:
        yield http


def signup(http, email, days=None):
    http.get("/login")
    user = dict(email=email, password=store.uid())
    res = http.post(
        "/auth",
        headers={"x-csrf": http.cookies["entry"]},
        json=dict(firm="Example", review_days=days, **user),
    )
    assert res.status_code == 200
    http.headers["x-csrf"] = re.search(r'name="csrf" content="(\w+)"', http.get("/").text)[1]
    return user


def test_expiring_review(server, record):
    """Reviewer expiry blocks login and invalidates open sessions without deleting data."""
    user = signup(server, "guest@example.test", 30)
    assert server.get("/api/people").status_code == 200
    with store.db(True) as c:
        assert (
            29 * 86400
            < c.execute("SELECT expires FROM review_firms").fetchone()[0] - time.time()
            <= 30 * 86400
        )
        c.execute("UPDATE review_firms SET expires=0")
    active = server.get("/api/people").status_code
    server.get("/login")
    login = server.post("/auth", headers={"x-csrf": server.cookies["entry"]}, json=user).status_code
    record("Expired temporary practice", [401, 401], [active, login])
    assert active == login == 401


def test_service_health(server, monkeypatch, record):
    """Report readiness only with a current worker heartbeat."""
    monkeypatch.setenv("DESK_REQUIRE_WORKER", "1")
    beat = store.DATA / "worker.alive"
    checks = [server.get("/healthz").status_code]
    beat.touch()
    checks.append(server.get("/healthz").status_code)
    os.utime(beat, (0, 0))
    checks.append(server.get("/healthz").status_code)
    record("Absent, active, stale worker", [503, 200, 503], checks)
    assert checks == [503, 200, 503]


def test_throttle(server, monkeypatch, record):
    """Apply the configured per-process auth budget without an unbounded key store."""
    monkeypatch.setattr(web, "AUTH_LIMIT", 1)
    signup(server, "one@example.test")
    server.get("/login")
    r = server.post(
        "/auth",
        headers={"x-csrf": server.cookies["entry"]},
        json=dict(email="two@example.test", password=store.uid()),
    )
    record("Second auth attempt at a one per minute limit", 429, r.status_code)
    assert r.status_code == 429 and r.headers["retry-after"] == "60"


def test_generated_checkout(server, record):
    """Generate a PDF, deduplicate it, process it and check tenant-scoped evidence."""
    signup(server, "owner@public.test")
    cid = server.post("/api/clients", json={"name": "Sample Mill"}).json()["id"]
    path = "/api/c/" + cid
    pdf = pymupdf.open()
    page = pdf.new_page()
    for i, line in enumerate(
        [
            "Invoice KB-13",
            "Vendor: Bay Supply",
            "Currency: USD",
            "Subtotal: 14.00",
            "Tax: 1.40",
            "Amount due: 15.40",
        ]
    ):
        page.insert_text((30, 40 + i * 25), line)
    body = pdf.tobytes()
    result = server.post(path + "/upload", files={"file": ("note.pdf", body)}).json()
    assert result["state"] == "Queued"
    duplicate = server.post(path + "/upload", files={"file": ("copy.pdf", body)}).json()
    assert duplicate["duplicate"] and result["id"] == duplicate["id"]
    query = dict(query="What is the invoice total including tax?")
    before = server.post(path + "/ask", json=query).json()
    assert not before["parts"]
    worker.process(worker.claim())
    response = server.post(path + "/ask", json=query).json()
    again = server.post(path + "/ask", json=query).json()
    cited = response["parts"][0]
    record(
        "Generated invoice, duplicate, question before and after publication",
        ["Bay Supply", "USD 15.40", "MISS", "MISS", "HIT"],
        [cited["answer"], before["cache"], response["cache"], again["cache"]],
    )
    assert "Bay Supply" in cited["answer"] and "USD 15.40" in cited["answer"]
    assert [before["cache"], response["cache"], again["cache"]] == ["MISS", "MISS", "HIT"]
    assert all(q["source"]["document"] == result["id"] for q in cited["evidence"])
    assert server.get(path + "/d/" + result["id"] + "/page/1").status_code == 200
    signup(server, "other@public.test")
    assert server.get(path + "/history").status_code == 404
    assert server.post(path + "/ask", json=query).status_code == 404
