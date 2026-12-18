"""Integration checks over real uploads, extraction, publication and HTTP authorization."""

import io
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from desk import search, store, worker
from desk.demo import FIXTURES, seed
from desk.web import app


def login(creds):
    http = TestClient(app)
    http.get("/login")
    res = http.post("/auth", headers={"x-csrf": http.cookies["entry"]}, json=creds)
    assert res.status_code == 200
    http.headers.update({"x-csrf": re.search(r'name="csrf" content="(\w+)"', http.get("/").text)[1]})
    return http


def client(http, name):
    r = http.post("/api/clients", json={"name": name})
    assert r.status_code == 200, r.text
    return "/api/c/" + r.json()["id"]


def send(http, path, b, name="scan.pdf"):
    return http.post(path + "/upload", files={"file": (name, b)})


def ask(http, path, q, scope="", thread="main"):
    res = http.post(path + "/ask", json=dict(query=q, scope=scope, thread=thread))
    assert res.status_code == 200, res.text
    return res.json()


def prose(r):
    return " ".join(p["answer"] for p in r["parts"])


def build(lines=None):
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(
        lines or ["Invoice UL-452", "Vendor: Frost Vale", "Date: 2026-09-23", "Currency: USD"]
    ):
        top = 32 + 26 * i
        # Fail at generation if any test text falls outside the visible page.
        unused = page.insert_textbox((44, top, 551, top + 26), line, fontsize=9)
        assert unused >= 0, "Test fixture overflow"
    if not lines:
        for n, row in enumerate(
            [
                ["Item", "Unit cost", "Quantity", "Line total"],
                ["Bronze rivets", "7.25", "4", "29.00"],
                ["Free caps", "0", "2", "0.00"],
            ]
        ):
            for x, v in zip([44, 215, 340, 445], row, strict=False):
                page.insert_text((x, 170 + n * 30), v)
        page.insert_text((44, 300), "Discount: 2.00")
        page.insert_text((44, 340), "Grand total: USD 27.00")
    return doc.tobytes()


def recover_all():
    while job := worker.claim():
        worker.process(job)


@pytest.fixture(scope="module")
def demo():
    if not FIXTURES.is_dir():
        pytest.skip("Unpack the optional UBI demo fixtures under inputs/ to run fixture tests.")
    m = seed()
    with store.db() as c:
        assert not c.execute("SELECT 1 FROM jobs").fetchone()
    assert m == seed(True) == seed(True)
    users = {k: login(v) for k, v in m["accounts"].items()}
    paths = ["/api/c/" + cid for cid in m["clients"]]
    recovery = client(users["owner"], "Image checks")
    paths.append(recovery)
    for f in sorted(next(FIXTURES.glob("04*")).iterdir()):
        assert send(users["owner"], recovery, f.read_bytes(), f.name).status_code == 202
    recover_all()
    docs = []
    for n, path in enumerate(paths):
        http = users["partner" if n == 2 else "owner"]
        data = http.get(path).json()
        docs.append(
            {d["name"][:2] if d["name"][:2].isdigit() else d["format"]: d for d in data["documents"]}
        )
    assert list(map(len, docs)) == [3, 4, 3, 5]
    return users, paths, docs


def fetch(demo, num, key):
    users, paths, docs = demo
    d = docs[num][key]
    assert d["state"] == "Ready", d
    return users["partner" if num == 2 else "owner"].get(paths[num] + "/d/" + d["id"] + "/json").json()


def test_invoices(demo, record):
    """Reconcile steel and footwear, preserve timber discrepancy and scanned GSTIN."""
    data = [fetch(demo, 0, k) for k in ("01", "02", "03")]
    actual = [
        (
            v["fields"]["vendor"]["value"],
            len(v["items"]),
            v["fields"]["total"]["value"],
            v["reconciliation"]["difference"],
        )
        for v in data
    ]
    expected = [
        ("Northforge Steelworks", 30, "112406.80", "0.00"),
        ("Cedarline Timber Company", 24, "273877.48", "75.00"),
        ("Dockstep Industrial Footwear", 14, "432575.02", "0.00"),
    ]
    record("Juniper bills, all pages", expected, actual)
    assert actual == expected
    timber = data[1]
    for page in timber["pages"]:
        assert "05DEMOX0205T1ZX" in page["transcription"]
        assert "recheck" in page["transcription"].lower()
    assert timber["fields"]["total"]["source"]["page"] == 2
    assert timber["fields"]["buyer"]["value"] == "Juniper Transit"
    assert all(row["quantity"] is not None for row in timber["items"])
    assert any("75.00" in w["message"] for w in timber["warnings"])


def test_supplier_invoice_totals(demo, record):
    """Use final printed amounts once, cite each operand and preserve the scanned discrepancy."""
    users, paths, docs = demo
    http, path = users["owner"], paths[0]
    question = (
        "What is the total invoice amount including GST for each of the three suppliers? "
        "Calculate the combined grand total of all three invoices. "
        "Show the individual amounts, calculation and supporting page references."
    )
    first = ask(http, path, question)
    repeat = ask(http, path, question)
    expected = [
        ("01", "Northforge Steelworks", "112,406.80", 2),
        ("02", "Cedarline Timber Company", "273,877.48", 2),
        ("03", "Dockstep Industrial Footwear", "432,575.02", 1),
    ]
    record(
        question,
        [expected, "818,859.30", "75.00 discrepancy", "MISS, HIT"],
        [prose(first), first["missing"], first["cache"], repeat["cache"]],
    )
    assert first["cache"] == "MISS" and repeat == dict(first, cache="HIT")
    assert not first["fallback"] and len(first["parts"]) == 4
    combined = first["parts"][0]
    assert "112,406.80 + 273,877.48 + 432,575.02 = 818,859.30" in combined["answer"]
    assert {(e["source"]["document"], e["source"]["page"]) for e in combined["evidence"]} == {
        (docs[0][key]["id"], page) for key, _, _, page in expected
    }
    for key, name, amount, page in expected:
        part = next(p for p in first["parts"][1:] if name in p["answer"])
        assert amount in part["answer"]
        assert all(e["source"]["document"] == docs[0][key]["id"] for e in part["evidence"])
        for claim in (combined, part):
            assert any(e["source"]["page"] == page and amount in e["quote"] for e in claim["evidence"])
        assert any(name in e["quote"] for e in part["evidence"])
        assert any("IGST" in e["quote"] for e in part["evidence"])
    assert "273,802.48" in prose(first) and "75.00 higher" in prose(first)
    assert "55,613" not in prose(first)
    single = ask(http, path, question, docs[0]["02"]["id"])
    assert single["cache"] == "MISS" and any("found 1" in n for n in single["notes"])
    assert "273,877.48" in prose(single) and "818,859.30" not in prose(single)
    assert {e["source"]["document"] for p in single["parts"] for e in p["evidence"]} == {
        docs[0]["02"]["id"]
    }
    assert not ask(http, path, "What is the total invoice amount for the titanium supplier?")["parts"]
    steel = ask(http, path, "What is the invoice total for the steel supplier?")
    assert "112,406.80" in prose(steel) and "Dockstep" not in prose(steel)
    other = ask(http, paths[1], question)
    assert "102,288.30" in prose(other) and "818,859.30" not in prose(other)
    assert all(
        e["source"]["document"] == docs[1]["01"]["id"] for p in other["parts"] for e in p["evidence"]
    )


def test_tax_and_printed_amounts(demo, record):
    """Do not return a full bill as the tax or the taxable base."""
    users, paths, _ = demo
    http, path = users["staff"], paths[0]
    questions = [
        "Give the combined total of all 3 invoices including GST with a breakdown by supplier and page numbers.",
        "What is the combined total GST on all invoices?",
        "What is the combined total before GST for all invoices?",
        "What is the total GST for invoice CT-205?",
    ]
    expected = ["818,859.30", "124,899.30", "693,885.00", "41,766.48"]
    answers = [ask(http, path, q) for q in questions]
    actual = [r["parts"][0]["answer"] for r in answers]
    record(questions, expected, actual)
    assert all(value in answer for value, answer in zip(expected, actual, strict=True))
    assert "273,877.48" not in prose(answers[3])
    assert all("IGST" in e["quote"] for e in answers[1]["parts"][0]["evidence"])
    assert all("taxable" in e["quote"] for e in answers[2]["parts"][0]["evidence"])


def test_safe_invoice_sums(demo, record):
    """Group same-vendor bills, skip credits and withhold unsound sums."""
    users, _, _ = demo
    http = users["owner"]
    path = client(http, "New invoice series")
    query = "Show each supplier's invoice totals and the combined grand total."

    def upload(number, vendor, currency, *lines):
        contents = build([number, f"Vendor: {vendor}", f"Currency: {currency}", *lines])
        assert send(http, path, contents, "renamed.pdf").status_code == 202

    upload("Invoice A-01", "Tern Forge", "USD", "Grand total: 0.10")
    upload("Invoice A-02", "Tern Forge", "USD", "Grand total: 0.20")
    upload("Invoice B-01", "Hearth", "USD", "Grand total: 10.01")
    upload("Credit note X-19", "Hearth", "USD", "Grand total: -2.00")
    recover_all()
    first = ask(http, path, query)
    assert "USD 10.31" in prose(first) and "Supplier total — USD 0.30" in prose(first)
    assert "X-19" not in prose(first)
    assert ask(http, path, query)["cache"] == "HIT"
    upload("Invoice C-01", "Mist", "EUR", "Grand total: 12.50")
    recover_all()
    mixed = ask(http, path, query)
    assert mixed["cache"] == "MISS" and "Combined" not in prose(mixed)
    assert "EUR 12.50" in prose(mixed) and any("currencies" in n for n in mixed["notes"])
    path = client(http, "Possible duplicate bills")
    upload("Invoice A-01", "Tern Forge", "USD", "Grand total: 50.00")
    upload("Invoice A-01", "Tern Forge", "USD", "Grand total: 51.00")
    recover_all()
    duplicate = ask(http, path, query)
    assert "Combined" not in prose(duplicate) and any("duplicate" in n for n in duplicate["notes"])
    path = client(http, "Incomplete invoice series")
    upload("Invoice A-01", "Tern Forge", "USD", "Subtotal: 127.40")
    upload("Invoice B-01", "Hearth", "USD", "Grand total: 10.00")
    upload("Invoice C-01", "Mist", "USD", "Grand total: 20.00")
    recover_all()
    partial = ask(http, path, query)
    assert partial["missing"] and "Combined" not in prose(partial) and "127.40" not in prose(partial)
    record(
        query,
        ["USD 10.31", "USD 0.30", "No mixed or incomplete sums"],
        [prose(first), mixed["notes"], partial["notes"]],
    )


def test_parties(demo, record):
    """Identify suppliers separately and tie the manufacturer to a distinct registration."""
    u, p, docs = demo
    a = ask(
        u["staff"],
        p[0],
        "Who supplied our steel stock, timber and safety shoes? What GSTIN is listed for the timber supplier?",
    )
    q = "Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer? Cite the supplier’s bill and the manufacturer’s registration separately."
    b = ask(u["staff"], p[1], q)
    bill = ask(u["staff"], p[1], q, docs[1]["01"]["id"])
    expected = [
        "Northforge Steelworks",
        "Cedarline Timber Company",
        "Dockstep Industrial Footwear",
        "05DEMOX0205T1ZX",
        "Rivetlane Metals Distribution",
        "Arcbeam Rolling Works",
        "05DEMOX0105A1ZX",
        "Arcbeam Industrial Steel",
    ]
    record(
        "Three products and manufacturer GSTIN, plus bill only",
        expected,
        [prose(a), prose(b), bill["missing"]],
    )
    assert all(t in prose(a) for t in expected[:4])
    assert all(t in prose(b) for t in expected[4:])
    assert "05DEMOX0071R1ZX" not in prose(b)
    assert "05DEMOX0105A1ZX" not in prose(bill) and bill["fallback"] == search.EMPTY
    assert {e["source"]["document"] for part in b["parts"] for e in part["evidence"]} == {
        docs[1][k]["id"] for k in ["01", "03"]
    }
    for r in (a, b, bill):
        for part in r["parts"]:
            for e in part["evidence"]:
                assert e["quote"].startswith(e["source"]["anchor"])


def test_credit_register(demo, record):
    """Keep repeated invoices, signed credits and amendments."""
    credit = fetch(demo, 1, "02")
    data = fetch(demo, 1, "04")
    rows = [r for t in data["tables"] for r in t["rows"]]
    expected = ["RM-071", 173, 7, 21, 20]
    actual = [
        credit["fields"]["original_invoice"]["value"],
        len(rows),
        len(data["pages"]),
        sum(r["raw"][1] == "CREDIT" and r["raw"][-1].startswith("-") for r in rows),
        sum(r["raw"][1] == "AMEND" for r in rows),
    ]
    record("Meridian credit p1 and register pp1–7", expected, actual)
    assert expected == actual
    assert [int(r["raw"][0]) for r in rows] == list(range(1, 174))
    assert rows[0]["raw"][6] == rows[1]["raw"][6] and rows[0]["raw"][-1] != rows[1]["raw"][-1]
    assert credit["fields"]["total"]["value"] == "-2102.76"
    assert credit["fields"]["invoice_number"]["value"] != "RM-071"


def test_deadline(demo, record):
    """The specific rule, overridden standard and notice need different citations."""
    u, p, docs = demo
    q = "What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?"
    a, b, c = [ask(u["partner"], p[2], q, k) for k in ["", docs[2]["01"]["id"], docs[2]["02"]["id"]]]
    record(
        q, "14 days p13 overrides 30 days p1, notice p1 supplies no deadline", [prose(r) for r in (a, b, c)]
    )
    for r in a, c:
        assert (
            "13.2" in prose(r)
            and "14 calendar days after the scheduled delivery date" in prose(r)
            and "overrides" in prose(r)
        )
        assert "30 calendar days" in prose(r) and "1.2" in prose(r)
        assert r["parts"][0]["evidence"][0]["source"]["page"] == 13
        assert r["parts"][1]["evidence"][0]["source"]["page"] == 1
    assert "does not change or state" in prose(a)
    assert "14 calendar" not in prose(b) and "30 calendar" not in prose(b) and b["fallback"] == search.EMPTY
    assert len({e["source"]["document"] for part in c["parts"] for e in part["evidence"]}) == 1
    assert "14 calendar days" in prose(
        ask(u["partner"], p[2], "What is the remedy deadline for cold-chain delays?")
    )
    assert not ask(u["partner"], p[2], "Who is the mayor of Lima?")["parts"]
    assert not ask(u["partner"], p[2], "What is the deadline for aircraft engine insurance?")["parts"]
    assert len(fetch(demo, 2, "02")["pages"]) == 24


def test_mixed(demo, record):
    """Mixed PDF routes native cover and scanned register independently."""
    packet = fetch(demo, 2, "03")
    rows = next(t["rows"] for t in packet["tables"] if t["type"] == "receiving")
    counts = [r["quantity"] for r in rows]
    expected = "16 12 47 29 8 4 21 32 9 18 13 48 17 22".split()
    record("Mixed packet, p2 handwritten quantities in row order", expected, counts)
    assert counts == expected
    assert not packet["pages"][0]["ocr"] and packet["pages"][1]["ocr"]
    assert [r["decision"].replace(" ", "") for r in rows] == [
        "review" if i in (6, 9, 14) else "countcheck" if i == 4 else "accepted" for i in range(1, 15)
    ]
    assert "not invoice" in rows[8]["comment"].lower()
    assert all(r["source"]["page"] == 2 for r in rows)
    assert any("Illegible" in w["message"] for w in packet["warnings"])


def test_ocr(demo, record):
    """Printed totals must survive discrepancies. Ink and unreadable marks require anchored review."""
    pdf = fetch(demo, 3, "01")
    png = fetch(demo, 3, "03")
    expected = [
        "JT-2026-014",
        3,
        "11590.00",
        "300.00",
        "11890.00",
        "QP-2026-031",
        "3240.00",
        "3250.00",
        "10.00",
    ]
    actual = [
        pdf["fields"]["invoice_number"]["value"],
        len(pdf["items"]),
        pdf["reconciliation"]["rows_sum"],
        pdf["charges"][0]["value"],
        pdf["fields"]["total"]["value"],
        png["fields"]["invoice_number"]["value"],
        png["reconciliation"]["rows_sum"],
        png["fields"]["total"]["value"],
        png["reconciliation"]["difference"],
    ]
    record("Recovery invoice and PNG, page 1", expected, actual)
    assert expected == actual and pdf["reconciliation"]["status"] == "balanced"
    assert "Recheck freight" in png["pages"][0]["transcription"]
    assert any("Illegible" in w["message"] for w in png["warnings"])
    for w in png["warnings"]:
        assert (
            w["source"]["page"] == 1
            and w["source"]["document"] == png["document"]
            and w["source"]["anchor"]
        )


def test_rotation(demo, record):
    """Alternate bytes have separate jobs and rotated OCR maps back to the original image."""
    im = fetch(demo, 3, "png")
    jpg = fetch(demo, 3, "jpeg")
    src = jpg["fields"]["gstin"]["source"]
    record(
        "Timber PNG and sideways JPEG",
        "two IDs, 16 rows each, 90 degree turn, GSTIN in original top-left band",
        [
            im["document"] != jpg["document"],
            len(im["items"]),
            len(jpg["items"]),
            jpg["pages"][0]["ocr"],
            src["box"],
        ],
    )
    assert im["document"] != jpg["document"] and len(im["items"]) == len(jpg["items"]) == 16
    assert jpg["pages"][0]["ocr"][0]["clockwise"] == 90
    assert im["fields"]["gstin"]["value"] == jpg["fields"]["gstin"]["value"] == "05DEMOX0205T1ZX"
    assert im["fields"]["total"] is None and im["reconciliation"]["status"] == "incomplete"
    assert 0.12 < src["box"][0] < 0.2 and src["box"][1] > 0.2
    u, p, _ = demo
    img = u["owner"].get(p[3] + "/d/" + jpg["document"] + "/page/1?crop=" + str(src["line"]))
    assert img.status_code == 200
    w, h = Image.open(io.BytesIO(img.content)).size
    assert h > w


def test_broken(demo, record):
    """A damaged PDF fails at extraction without publishing evidence and can be retried safely."""
    u, p, d = demo
    bad = d[3]["pdf"]
    url = p[3] + "/d/" + bad["id"]
    record(
        "59-byte truncated PDF",
        "Failed at extraction, no output",
        [bad["state"], bad["stage"], bad["error"]],
    )
    assert bad["state"] == "Failed" and bad["stage"] == "extraction"
    assert u["owner"].get(url + "/json").status_code == 404
    assert u["owner"].post(url + "/retry").status_code == 200
    recover_all()
    assert u["owner"].get(url).json()["state"] == "Failed"
    assert u["owner"].get(p[3]).json()["version"] == 4


def test_isolation(demo, record):
    """Simultaneous searches, direct URL and API tampering must enforce both boundaries."""
    u, p, d = demo
    question = "Who supplied steel?"
    with ThreadPoolExecutor(2) as pool:
        a, b = list(
            pool.map(lambda x: prose(ask(*x, question)), [(u["juniper"], p[0]), (u["staff"], p[1])])
        )
    did = d[0]["01"]["id"]
    target = p[0] + "/d/" + did
    seen = []
    for who in ["unassigned", "partner"]:
        session = u[who]
        for path in [
            p[0],
            p[0] + "/history",
            target,
            target + "/json",
            target + "/original",
            target + "/page/1",
            target + "/page/1?crop=3",
            target + "/thumbnail",
            "/c/" + p[0].split("/")[-1] + "/view/" + did,
        ]:
            res = session.get(path)
            assert res.status_code == 404 and "Juniper" not in res.text
            seen.append(res.status_code)
        for path in [p[0] + "/ask", target + "/retry"]:
            assert session.post(path, json=dict(query=question)).status_code == 404
    record(
        question + " concurrently and copied links", "separate suppliers and all links denied", [a, b, seen]
    )
    assert "Northforge" in a and "Rivetlane" not in a
    assert "Rivetlane" in b and "Northforge" not in b
    assert u["staff"].get(p[1] + "/d/" + did + "/json").status_code == 404
    assert u["staff"].post(p[1] + "/ask", json=dict(query=question, scope=did)).status_code == 404
    assert u["juniper"].get(target + "/page/1").status_code == 200
    assert (
        u["juniper"].get(target + "/original").status_code
        == u["juniper"].get(target + "/json").status_code
        == 404
    )
    assert u["juniper"].get(p[1]).status_code == 404
    assert u["juniper"].post("/api/clients", json={"name": "test"}).status_code == 404
    assert u["juniper"].get("/api/people").status_code == 404
    assert u["staff"].get(p[0] + "/history?thread=unrelated").json()["messages"] == []
    assert not any(m["query"] == question for m in u["staff"].get(p[0] + "/history").json()["messages"])
    assert (
        not u["staff"]
        .get(p[1] + "/history?scope=" + d[1]["01"]["id"] + "&thread=unrelated")
        .json()["messages"]
    )
    assert send(u["juniper"], p[0], next(FIXTURES.glob("01*/01*")).read_bytes(), "renamed.pdf").json()[
        "duplicate"
    ]


def test_accounts(demo, record):
    """Solo signup always creates an independent practice. Live revocation bypasses cached results."""
    u, p, d = demo
    h = TestClient(app)
    h.get("/login")
    form = {"firm": "Alder Accounting", "email": "solo@example.test", "password": store.uid()}
    assert h.post("/auth", json=form).status_code == 403
    assert h.post("/auth", headers={"x-csrf": h.cookies["entry"]}, json=form).status_code == 200
    assert h.get(p[0]).status_code == 404
    assert h.post("/api/clients", json={"name": "fail"}).status_code == 403
    assert h.get("/api/people").json()[0]["role"] == "admin"
    h.headers["x-csrf"] = re.search(r'name="csrf" content="(\w+)"', h.get("/").text)[1]
    path = client(h, "Personal ledger")
    assert u["owner"].get(path).status_code == 404
    assert h.post("/logout").status_code == 200 and h.get(path).status_code == 401
    cid = p[0].split("/")[-1]
    body = dict(clients=[cid], email="new@example.test", role="accountant")
    info = u["owner"].post("/api/people", json=body).json()
    session = login(dict(email=body["email"], password=info["password"]))
    q = "Who sells steel?"
    before = [ask(session, p[0], q)["cache"] for _ in range(2)]
    endpoint = "/api/people/" + info["id"]
    assert u["owner"].post(endpoint, json=dict(clients=[])).status_code == 200
    denied = session.post(p[0] + "/ask", json={"query": q}).status_code
    assert session.get(p[0] + "/history").status_code == 404
    assert u["owner"].post(endpoint, json=body).status_code == 200
    after = ask(session, p[0], q)["cache"]
    record("Grant, warm cache, revoke, re-grant", ["MISS", "HIT", 404, "MISS"], before + [denied, after])
    assert before + [denied, after] == ["MISS", "HIT", 404, "MISS"]
    assert u["owner"].post(endpoint, json=dict(clients=[p[2].split("/")[-1]])).status_code == 409
    assert (
        u["owner"]
        .post(
            "/api/people",
            json=dict(role="client", email="limited@example.test", clients=[cid, p[1].split("/")[-1]]),
        )
        .status_code
        == 400
    )


def test_cache_and_processing(demo, record):
    """Read Ready data during same-client and cross-firm processing, then invalidate on publication."""
    u, p, d = demo
    http = u["owner"]
    path = client(http, "New ledgers")
    raw = build()
    created = send(http, path, raw, "unfamiliar.pdf").json()
    assert created["state"] == "Queued"
    job = worker.claim()
    assert job["id"] == created["id"]
    q = "Who supplied bronze rivets?"
    first = ask(http, path, q)
    second = ask(http, path, q)
    assert not first["parts"] and not second["parts"]
    worker.process(job)
    third = ask(http, path, q)
    assert "Frost Vale" in prose(third)
    assert ask(http, path, q, job["id"])["cache"] == "MISS"
    item = http.get(path + "/d/" + job["id"] + "/json").json()
    assert item["items"][1]["amount"] == "0.00" and item["items"][1]["unit"] is None
    assert item["reconciliation"]["difference"] == "0.00"
    assert item["items"][0]["quantity"] == "4" and item["items"][0]["unit_price"] == "7.25"
    other = client(u["partner"], "New firm ledger")
    data = build(["Orchid hearing at noon."])
    new = send(http, path, data, "unfamiliar.pdf").json()
    assert new["id"] != job["id"]
    same = send(u["partner"], other, data).json()
    assert same["id"] != new["id"] and not same["duplicate"]
    jobs = [worker.claim(), worker.claim()]
    assert len({j["firm"] for j in jobs}) == 2
    assert not worker.claim()
    assert "Frost Vale" in prose(ask(http, path, q))
    assert "Northforge" in prose(ask(http, p[0], "Who supplied our steel stock?"))
    assert "14 calendar" in prose(
        ask(u["partner"], p[2], "What is the deadline for delayed chilled shipments?")
    )
    assert not ask(http, path, "Orchid")["parts"]
    for j in jobs:
        worker.process(j)
    orchid = ask(http, path, "Orchid")
    states = [first["cache"], second["cache"], third["cache"], orchid["cache"]]
    record(
        "Unfamiliar reordered layout, new Ready version, two active firms",
        "MISS HIT MISS MISS, Frost Vale and Orchid",
        [states, prose(third), prose(orchid)],
    )
    assert states == ["MISS", "HIT", "MISS", "MISS"] and "Orchid" in prose(orchid)


def test_recovery(demo, record, monkeypatch):
    """A fault after the first index insert rolls back. Retry produces one complete publication."""
    http = demo[0]["owner"]
    path = client(http, "Retry checks")
    data = build()
    r = send(http, path, data).json()
    old = worker.passages

    def flaky(job, result):
        yield next(old(job, result))
        raise OSError("injected inside test only")

    def status():
        return http.get(path + "/d/" + r["id"]).json()

    job = worker.claim()
    with monkeypatch.context() as patch:
        patch.setattr(worker, "passages", flaky)
        worker.process(job)
    waiting = status()
    assert waiting["stage"] == "indexing" and waiting["state"] == "Queued"
    assert worker.claim() is None
    with store.db(True) as c:
        partial = c.execute("SELECT count(*) FROM passages WHERE document=?", (r["id"],)).fetchone()[0]
        c.execute("UPDATE jobs SET due=0 WHERE id=?", (r["id"],))
    assert partial == 0 and http.get(path).json()["version"] == 0
    assert http.get(path + "/d/" + r["id"] + "/json").status_code == 404
    worker.process(worker.claim())
    end = status()
    with store.db() as c:
        count = c.execute(
            "SELECT count(*) FROM passages WHERE document=? AND body like '%Bronze%'", (r["id"],)
        ).fetchone()[0]
    record(
        "Exception mid-FTS write",
        ["indexing", 0, "Ready", 2, 1],
        [waiting["stage"], partial, end["state"], end["attempts"], count],
    )
    assert end["state"] == "Ready" and end["attempts"] == 2 and count == 1
    assert http.get(path).json()["version"] == 1
    assert http.post(path + "/d/" + r["id"] + "/retry").status_code == 409


def test_restart_and_limit(demo, record):
    """A new process can recover abandoned work. Stale attempts cannot publish and retries are bounded."""
    http = demo[0]["owner"]
    path = client(http, "Restart checks")
    r = send(http, path, build()).json()
    job = worker.claim()
    with store.db(True) as c:
        c.execute("UPDATE jobs SET due=0 WHERE id=?", (r["id"],))
    subprocess.run(
        [sys.executable, "-c", "from desk.worker import claim,process;process(claim())"], check=True
    )
    data = http.get(path + "/d/" + r["id"] + "/json").json()
    assert not worker.publish(job, data)
    assert http.get(path).json()["version"] == 1
    assert "Frost Vale" in prose(ask(http, path, "Who supplied bronze rivets?"))
    other = send(http, path, build()).json()
    for _ in range(worker.LIMIT):
        attempt = worker.claim()
        assert attempt["id"] == other["id"]
        worker.fail(attempt, "Simulated downtime")
        with store.db(True) as c:
            c.execute("UPDATE jobs SET due=0 WHERE id=?", (other["id"],))
    assert worker.claim() is None
    status = http.get(path + "/d/" + other["id"]).json()
    record(
        "Expired worker then persistent dependency outage",
        "Ready survives, second file fails after 3 attempts",
        [http.get(path).json()["version"], status["state"], status["attempts"]],
    )
    assert status["state"] == "Failed" and status["attempts"] == 3


def test_upload_boundaries(demo, record, monkeypatch, tmp_path):
    """Concurrent renames dedupe. Two competing uploads at 49 yield exactly 50, duplicates still work."""
    monkeypatch.setattr(store, "DATA", tmp_path)
    m = seed()
    http = login(m["accounts"]["owner"])
    path = "/api/c/" + m["clients"][0]
    raw = build()
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda j: send(http, path, raw, str(j) + ".pdf").json(), range(8)))
    assert len({r["id"] for r in results}) == 1
    assert sum(1 for r in results if not r["duplicate"]) == 1
    assert send(http, path, b"bad", "wrong.exe").status_code == 400
    assert send(http, path, raw, "x.jpg").status_code == 400
    assert send(http, path, raw, "../../unsafe.pdf").json()["duplicate"]
    for j in range(48):
        assert send(http, path, raw + f"\n%{j}".encode()).status_code == 202
    with ThreadPoolExecutor(2) as pool:
        statuses = sorted(
            pool.map(lambda i: send(http, path, raw + f"\n%new{i}".encode()).status_code, range(2))
        )
    count = len(http.get(path).json()["documents"])
    record(
        "8 simultaneous identical files, then two new PDFs at 49",
        [1, 50, [202, 400]],
        [len({r["id"] for r in results}), count, statuses],
    )
    assert count == 50 and statuses == [202, 400]
    assert send(http, path, raw).json()["duplicate"]
    im = io.BytesIO()
    Image.new("RGB", (30, 30)).save(im, format="PNG")
    assert send(http, path, im.getvalue(), "image.png").status_code == 202


def test_legal_name_and_reference(demo, record):
    """A named manufacturer must never inherit a supplier identifier."""
    u, paths, d = demo
    q = "What is the GSTIN for Arcbeam Rolling Works?"
    answer = ask(u["staff"], paths[1], q)
    bill = ask(u["staff"], paths[1], q, d[1]["01"]["id"])
    reference = ask(u["staff"], paths[1], "Which invoice does the credit note reference?")
    record(
        q,
        "Manufacturer registration or abstain if only the bill is in scope, credit links to RM-071",
        [prose(answer), bill["missing"], prose(reference)],
    )
    assert "05DEMOX0105A1ZX" in prose(answer) and "05DEMOX0071R1ZX" not in prose(answer)
    assert "05DEMOX0071R1ZX" not in prose(bill) and bill["fallback"] == search.EMPTY
    assert "RM-071" in prose(reference)
    assert "05DEMOX0071R1ZX" in prose(ask(u["staff"], paths[1], "What is the GSTIN of our steel supplier?"))
    assert len(ask(u["staff"], paths[1], "MVW-0514")["parts"]) == 3
    assert "14 calendar" not in prose(
        ask(u["partner"], paths[2], "What is the standard shipment deadline?")
    )


def test_bad_input_isolation(demo, record):
    """Reject encrypted, oversized and damaged files without blocking the next valid one."""
    u = demo[0]["owner"]
    path = client(u, "Input checks")
    book = pymupdf.open(stream=build(), filetype="pdf")
    encrypted = book.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=store.uid(), owner_pw=store.uid()
    )
    identifiers = [
        send(u, path, encrypted).json()["id"],
        send(u, path, b"\x89PNG\r\n\x1a\nnot a picture", "broken.png").json()["id"],
    ]
    valid = send(u, path, build(), "../../safe.pdf").json()
    assert valid["name"] == "safe.pdf"
    oversized = send(u, path, b"%PDF-" + b"x" * store.MAX_BYTES)
    assert oversized.status_code in (400, 413)
    recover_all()
    bad = [u.get(path + "/d/" + i).json() for i in identifiers]
    record(
        "Encrypted PDF, truncated PNG, oversize, renamed valid PDF",
        "two extraction failures, size rejection, valid file indexed",
        [x["error"] for x in bad] + [oversized.status_code, u.get(path).json()["version"]],
    )
    assert all(x["state"] == "Failed" and x["stage"] == "extraction" for x in bad)
    assert "encryption" in bad[0]["error"] and u.get(path).json()["version"] == 1


def test_amended_terms(demo, record):
    """Different deadlines in an unfamiliar agreement and its amendment are both cited."""
    u = demo[0]["owner"]
    path = client(u, "Contract checks")
    for text in [
        "Sail hire contract LQ-301. Cancellation requests must arrive within 9 working days.",
        "Amendment LQ-301 replaces the previous cancellation window. Cancellation requests must arrive within 6 working days.",
    ]:
        assert send(u, path, build([text])).status_code == 202
    recover_all()
    result = ask(u, path, "What is the cancellation deadline?")
    record(
        "Cancellation agreement and amendment", "9 and 6 working days, two source documents", prose(result)
    )
    assert "9 working days" in prose(result) and "6 working days" in prose(result)
    assert len({q["source"]["document"] for p in result["parts"] for q in p["evidence"]}) == 2
    assert "Amended term" in prose(result)


def test_live_ingestion(demo, record):
    """Run real OCR in the worker and query this client and a second firm before Ready."""
    import time

    users, paths, _ = demo
    u = users["owner"]
    target = client(u, "Interactive recovery")
    folder = next(FIXTURES.glob("04*"))
    assert send(u, target, next(folder.glob("01*")).read_bytes()).status_code == 202
    recover_all()
    q = "Who supplied receipt rolls?"
    before = ask(u, target, q)
    assert not before["parts"]
    scan = next(folder.glob("03*"))
    job = send(u, target, scan.read_bytes(), "unfamiliar-name.png").json()
    url = target + "/d/" + job["id"]
    supervisor = subprocess.Popen([sys.executable, "-m", "desk.worker"])
    try:

        def wait_for(*states):
            until = time.monotonic() + 75
            while time.monotonic() < until:
                status = u.get(url).json()
                if status["state"] in states:
                    return status
                assert status["state"] != "Failed", status["error"]
                time.sleep(0.05)
            pytest.fail("Worker timeout")

        wait_for("Processing")
        during = ask(u, target, q)
        old = ask(u, target, "Who supplied dock labels?")
        other = ask(users["partner"], paths[2], "What is the claim deadline for a late chilled shipment?")
        assert u.get(url).json()["state"] == "Processing"
        assert u.get(url + "/json").status_code == 404
        assert not during["parts"] and "Northbay Supplies" in prose(old)
        assert "14 calendar days" in prose(other)
        wait_for("Ready")
        after = ask(u, target, q)
        actual = [
            before["cache"],
            during["cache"],
            after["cache"],
            prose(old),
            prose(other)[:200],
            prose(after),
        ]
        record(
            "Queries during live PNG processing and after publication",
            "MISS HIT MISS, prior invoice, second firm rule, then new supplier",
            actual,
        )
        assert actual[:3] == ["MISS", "HIT", "MISS"] and "Quartz Paper Co." in prose(after)
    finally:
        supervisor.terminate()
        supervisor.wait(timeout=12)
