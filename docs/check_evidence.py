"""Check the isolated integration database created by a full Practice Desk pytest run.

Run from the repository root. Uses only the standard library. Never point this at
a live database. This check reads the test results and prints aggregate counts.
"""

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path


def check(condition, error):
    if not condition:
        raise ValueError(error)


def audit(db, fixtures):
    counts = Counter()
    clients = ["Juniper Transit", "Meridian Venue Works", "Cedar Fulfilment", "Image checks"]
    for i, client in enumerate(clients, start=1):
        folder = next(fixtures.glob(f"{i:02}_*"))
        files = [f for f in folder.iterdir() if f.suffix.lower() in {".pdf", ".png", ".jpg", ".jpeg"}]
        check(len(files) == (3, 4, 3, 5)[i - 1], "Restore the four original fixture folders")
        for f in sorted(files):
            digest = hashlib.sha256(f.read_bytes()).hexdigest()
            matches = db.execute(
                "SELECT j.* FROM jobs j JOIN clients c ON (c.id,c.firm)=(j.client,j.firm) "
                "WHERE c.name=? AND j.sha=?",
                (client, digest),
            ).fetchall()
            check(len(matches) == 1, "Expected one job per original in its test workspace")
            job = matches[0]
            counts["inputs"] += 1
            entries = db.execute("SELECT * FROM passages WHERE document=?", (job["id"],)).fetchall()
            if f.name.startswith("corrupted_"):
                check(
                    job["state"] == "Failed"
                    and job["stage"] == "extraction"
                    and not entries
                    and job["result"] is None,
                    "Bad file published data",
                )
                counts["expected failures"] += 1
                continue
            check(job["state"] == "Ready", "Expected a Ready fixture")
            counts["ready"] += 1
            data = json.loads(job["result"])
            pages = data["pages"]
            check(job["pages"] == len(pages), "Page count mismatch")
            check(data["document"] == job["id"], "Document mismatch")
            expected = Counter()
            for page_no, page in enumerate(pages, 1):
                check(page["number"] == page_no, "Page order mismatch")
                counts["pages"] += 1
                for line_no, line in enumerate(page["lines"], 1):
                    s = line["source"]
                    x, y, r, b = s["box"]
                    check(0 <= x < r <= 1 and 0 <= y < b <= 1, "Invalid box")
                    check(
                        (s["document"], s["page"], s["line"]) == (job["id"], page_no, line_no),
                        "Line address mismatch",
                    )
                    check(line["text"].startswith(s["anchor"]), "Incorrect anchor")
                    expected[json.dumps(s, sort_keys=True), line["text"]] += 1
                    counts["lines"] += 1
            check(
                all((p["tenant"], p["workspace"]) == (job["firm"], job["client"]) for p in entries),
                "Passage outside job scope",
            )
            actual = Counter(
                (json.dumps(json.loads(p["source"]), sort_keys=True), p["body"]) for p in entries
            )
            check(expected == actual, "Passages differ from extraction")
            groups = {
                "fields": [v for v in data["fields"].values() if v is not None],
                "table rows": [row for t in data["tables"] for row in t["rows"]],
                "warnings": data["warnings"],
            }
            for label, values in groups.items():
                for item in values:
                    s = item["source"]
                    check(
                        s["document"] == job["id"] and 1 <= s["page"] <= len(pages),
                        "Invalid source address",
                    )
                    if s["line"] == 0:
                        check(label == "warnings" and s["box"] == [0, 0, 1, 1], "Bad page flag")
                    else:
                        check(
                            s == pages[s["page"] - 1]["lines"][s["line"] - 1]["source"],
                            "Field, row or warning source mismatch",
                        )
                    counts[label] += 1
    for m in db.execute("SELECT * FROM messages"):
        for part in json.loads(m["answer"])["parts"]:
            check(part["evidence"], "Uncited answer part")
            for q in part["evidence"]:
                s = q["source"]
                matches = db.execute(
                    "SELECT result FROM jobs WHERE id=? AND firm=? AND client=? AND state='Ready'",
                    (s["document"], m["firm"], m["client"]),
                ).fetchall()
                check(len(matches) == 1 and m["scope"] in ("", s["document"]), "Invalid citation scope")
                line = json.loads(matches[0][0])["pages"][s["page"] - 1]["lines"][s["line"] - 1]
                check(line["text"] == q["quote"] and s == line["source"], "Quote mismatch")
                counts["quotes"] += 1
    check(counts["quotes"] > 0, "No chat evidence available")
    print(json.dumps(dict(counts), indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, nargs="?")
    args = parser.parse_args()
    path = args.database or max(
        Path("work").glob("checks-*/desk.sqlite"), key=lambda p: p.stat().st_mtime, default=None
    )
    if not path or not path.is_file():
        parser.error("Run the full pytest suite with fixtures first.")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        audit(con, Path("inputs/UBI_SDE_Dense_Demo_Fixtures"))
