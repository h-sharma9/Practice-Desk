"""Create isolated, expiring reviewer practices and check them through the public API."""

import argparse
import hashlib
import json
import os
import re
import secrets
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx2

CLIENTS = ["Juniper Transit", "Meridian Venue Works", "Cedar Fulfilment"]
PRACTICES = [
    (
        "owner",
        "Alder Accounting",
        [0, 1],
        [("staff", "accountant", [0, 1]), ("juniper", "client", [0]), ("unassigned", "accountant", [])],
    ),
    ("partner", "Birch Advisory", [2], [("cedar", "accountant", [2])]),
]


def save(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("x") as f:
        json.dump(data, f, indent=2)
    tmp.replace(path)


def request(http, method, path, **kwargs):
    r = http.request(method, path, **kwargs)
    r.raise_for_status()
    return r.json()


@contextmanager
def login(origin, entry, firm=None, days=30):
    with httpx2.Client(base_url=origin, timeout=60, trust_env=origin.startswith("https://")) as http:
        http.get("/login").raise_for_status()
        http.headers["x-csrf"] = http.cookies["entry"]
        r = http.post("/auth", json=entry)
        if r.status_code == 401 and firm:
            r = http.post("/auth", json=dict(entry, firm=firm, review_days=days))
        r.raise_for_status()
        home = http.get("/people")
        if home.status_code == 404:
            home = http.get("/")
            if home.status_code == 307:
                dest = home.headers["location"]
                assert re.fullmatch(r"/c/\w+", dest)
                home = http.get(dest)
        home.raise_for_status()
        http.headers["x-csrf"] = re.search(r'name="csrf" content="(\w+)"', home.text)[1]
        yield http


def provision(origin, path, state, days, fixtures):
    accounts = state["accounts"]
    ids = state["clients"]
    tag = state["tag"]
    for owner, firm, clients, members in PRACTICES:
        if owner not in accounts:
            accounts[owner] = dict(email=f"{owner}-{tag}@example.test", password=secrets.token_urlsafe(24))
            save(path, state)
        with login(origin, accounts[owner], firm, days) as http:
            for i in clients:
                if not ids[i]:
                    ids[i] = request(http, "POST", "/api/clients", json={"name": CLIENTS[i]})["id"]
                    save(path, state)
            for name, role, access in members:
                if name in accounts:
                    continue
                email = f"{name}-{tag}@example.test"
                body = dict(email=email, role=role, clients=[ids[i] for i in access])
                created = request(http, "POST", "/api/people", json=body)
                accounts[name] = dict(email=email, password=created["password"])
                save(path, state)
            if fixtures:
                for i in clients:
                    for f in fixtures[i]:
                        request(
                            http,
                            "POST",
                            f"/api/c/{ids[i]}/upload",
                            files={"file": (f.name, f.read_bytes())},
                        )
    print("Reviewer accounts ready. Private login file:", path, flush=True)


def check(origin, state, expected):

    with ExitStack() as stack:
        sessions = {
            name: stack.enter_context(login(origin, entry)) for name, entry in state["accounts"].items()
        }
        paths = ["/api/c/" + i for i in state["clients"]]
        end = time.monotonic() + 420
        for i, path in enumerate(paths):
            user = sessions["partner" if i == 2 else "owner"]
            while True:
                docs = request(user, "GET", path)["documents"]
                assert not any(d["state"] == "Failed" for d in docs), "A review document failed"
                if len(docs) == expected[i] and all(d["state"] == "Ready" for d in docs):
                    break
                if time.monotonic() > end:
                    raise TimeoutError("Review documents did not become Ready")
                time.sleep(2)
            print(CLIENTS[i], len(docs), "Ready", flush=True)
        for name in ("partner", "unassigned"):
            assert sessions[name].get(paths[0]).status_code == 404
        assert sessions["juniper"].get(paths[1]).status_code == 404
        if sum(expected):
            checks = [
                (
                    "staff",
                    0,
                    "Show the combined grand total of all three invoices including GST.",
                    ["818,859.30", "75.00 higher"],
                ),
                ("juniper", 0, "Who supplied steel?", ["Northforge Steelworks"]),
                (
                    "staff",
                    1,
                    "Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?",
                    ["Rivetlane Metals Distribution", "Arcbeam Rolling Works", "05DEMOX0105A1ZX"],
                ),
                (
                    "cedar",
                    2,
                    "What is the claim deadline for a delayed temperature-controlled shipment?",
                    ["13.2", "14 calendar days", "30 calendar days"],
                ),
            ]
            for name, i, query, wanted in checks:
                user = sessions[name]
                url = paths[i] + "/ask"
                body = dict(query=query, thread="review")
                result = request(user, "POST", url, json=body)
                text = " ".join(p["answer"] for p in result["parts"])
                assert all(term in text for term in wanted), "Unexpected answer for " + CLIENTS[i]
                again = request(user, "POST", url, json=body)
                assert again == dict(result, cache="HIT")
                src = result["parts"][0]["evidence"][0]["source"]
                page = f"{paths[i]}/d/{src['document']}/page/{src['page']}"
                assert user.get(page).headers["content-type"] == "image/jpeg"
                if i == 0:
                    for denied in ("partner", "unassigned"):
                        assert sessions[denied].get(page).status_code == 404
                print(CLIENTS[i], name, "answer, repeat and original page verified", flush=True)
        for http in sessions.values():
            request(http, "POST", "/logout", json={})
    print("Reviewer access checks passed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--fixtures", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    origin = args.origin.rstrip("/")
    u = urlsplit(origin)
    if (
        not u.hostname
        or u.username
        or u.password
        or u.query
        or u.fragment
        or u.path
        or not (u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")))
    ):
        parser.error("Use a trusted HTTPS origin or local loopback HTTP.")
    if not 1 <= args.days <= 90:
        parser.error("Choose a review period of 1 to 90 days.")
    os.umask(0o077)
    folder = Path("work")
    folder.mkdir(exist_ok=True)

    path = folder / ("review-credentials-" + hashlib.sha256(origin.encode()).hexdigest()[:16] + ".json")
    if path.exists():
        state = json.loads(path.read_text())
        if state["origin"] != origin:
            parser.error("Reviewer account origin mismatch")
    elif args.check_only:
        parser.error("No reviewer manifest for this origin.")
    else:
        state = dict(
            origin=origin, tag=secrets.token_hex(6), accounts={}, clients=[None] * 3, expected=[0, 0, 0]
        )
    with httpx2.Client(base_url=origin, timeout=45, trust_env=u.scheme == "https") as probe:
        if request(probe, "GET", "/healthz") != {"status": "ok"}:
            raise SystemExit("Service is not ready.")
    if not args.check_only:
        fixtures = []
        if args.fixtures:
            root = Path("inputs/UBI_SDE_Dense_Demo_Fixtures")
            for i, client in enumerate(CLIENTS, 1):
                files = sorted((root / f"{i:02}_{client.replace(' ', '_')}").glob("*.pdf"))
                if len(files) != [3, 4, 3][i - 1] or any(f.is_symlink() or not f.is_file() for f in files):
                    parser.error("Restore the original three synthetic fixture folders before uploading.")
                fixtures.append(files)
            state["expected"] = list(map(len, fixtures))
        save(path, state)
        provision(origin, path, state, args.days, fixtures)
    check(origin, state, state["expected"])


if __name__ == "__main__":
    main()
