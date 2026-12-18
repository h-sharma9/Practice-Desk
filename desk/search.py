"""Small, extractive answers over a scoped FTS index. No prompt execution."""

import json
import re
import time
from collections import OrderedDict
from threading import Lock

from .totals import invoice_measure, invoice_totals

EMPTY = "Not found in the indexed documents"
CONFIG = "extractive-5"
_cache = OrderedDict()
_lock = Lock()
STOP = set(
    """a an and or with show me list what when where which is are was were our us my who by of did do does
            can you it tell about please to the in this that on as have has any from for how much many all
            give sells source sourced got provider providers their its name names them there these document documents find provide they also s i we get
            appear appears listed belong belongs stated state different supply supplies supplied supplying sell sold
            delivers delivered make makes made manufactured manufacturer manufacturers maker seller vendor supplier
            vendors suppliers distributor buyer purchased purchase billed customer bill invoice invoices registration
            registrant trade gstin gst number tax id identifier cite separately stock bought buy product products
            says say regarding according reference belongs""".split()
)
GROUPS = [
    {"shoe", "shoes", "footwear", "boots"},
    {"wood", "lumber", "timber"},
    {"deadline", "days", "interval", "timeframe", "window"},
    {"claim", "claims", "remedy", "remedies"},
    {"shipment", "shipments", "freight", "delivery"},
    {"late", "delay", "delays", "delayed"},
    {"controlled", "refrigerated", "chilled", "temperature", "cold", "chain"},
    {"payment", "payable", "due"},
    {"total", "amount"},
    {"quantity", "qty", "count"},
    {"dispute", "disputes", "disputed"},
    {"amend", "amended", "amendment", "amendments", "amends"},
]


def words(text):
    return re.findall(r"[^\W_]+", text.casefold())


def variants(word):
    return next(
        (g for g in GROUPS if word in g),
        {word, word[:-1] if len(word) > 4 and word.endswith("s") else word + "s"},
    )


def match(term, text):
    return bool(variants(term).intersection(words(text)))


def evidence(row):
    return dict(
        source=json.loads(row["source"]),
        quote=row["body"],
        context=row["context"],
        heading=row["heading"],
        name=row["name"],
    )


class Index:
    def __init__(self, c, firm, cid, scope):
        self.c = c
        self.args = (firm, cid, scope, scope)
        self.where = "j.firm=? AND j.client=? AND (?='' OR j.id=?) AND j.state='Ready'"
        self.docs = {
            r["id"]: json.loads(r["facts"])
            for r in c.execute(
                "SELECT j.id,j.facts FROM jobs j WHERE " + self.where + " ORDER BY j.created,j.id",
                self.args,
            )
        }
        self.parts = []
        self.missing = []
        self.notes = []

    def query(self, terms):
        tokens = sorted({v for w in terms for v in variants(w) if v})
        if not tokens:
            return []
        # Restrict the inverted-index scan too, independent of relational authorization.
        fid, cid, doc, _ = self.args
        expr = f'tenant:"{fid}" AND workspace:"{cid}" AND '
        if doc:
            expr += f'document:"{doc}" AND '
        expr += "{body heading}:(" + " OR ".join('"' + w + '"' for w in tokens[:90]) + ")"
        sql = (
            """SELECT p.*,j.name FROM passages p JOIN jobs j ON j.id=p.document
             WHERE passages MATCH ? AND """
            + self.where
            + " ORDER BY bm25(passages,0,0,0,1,0.35) LIMIT 160"
        )
        return list(self.c.execute(sql, (expr, *self.args)))

    def cite(self, field):
        src = field["source"]
        row = self.c.execute(
            """SELECT p.*,j.name FROM passages p JOIN jobs j ON j.id=p.document
            WHERE passages MATCH ? AND p.document=? AND p.source=? AND """
            + self.where,
            (f'document:"{src["document"]}"', src["document"], json.dumps(src), *self.args),
        ).fetchone()
        if row and field["raw"] in row["body"] and row["body"].startswith(src["anchor"]):
            return row

    def charges(self, doc):
        row = self.c.execute(
            "SELECT json_extract(result,'$.charges') FROM jobs j WHERE j.id=? AND " + self.where,
            (doc, *self.args),
        ).fetchone()
        return json.loads(row[0]) if row and row[0] else []

    def invoice_hits(self, group):
        """One qualifying invoice per document, with its matching row when filtered."""
        hits = self.query(group) if group else []
        targets = {}
        for doc, meta in self.docs.items():
            f = meta["fields"]
            if meta["kind"] != "invoice":
                continue
            if not group:
                targets[doc] = None
                continue
            for r in sorted(
                hits,
                key=lambda row: (
                    "quantity" not in row["heading"].lower() and "qty" not in row["heading"].lower()
                ),
            ):
                if doc != r["document"] or not all(match(t, r["body"]) for t in group):
                    continue
                # Products come from item rows. Match legal names and invoice IDs independently.
                named = any(
                    v and all(match(w, v["raw"]) for w in group)
                    for k, v in f.items()
                    if k in ("vendor", "manufacturer", "invoice_number", "buyer", "gstin", "buyer_gstin")
                )
                if not named and not re.search(r"(?i)qty|quantity|item|description|product", r["heading"]):
                    continue
                # A material used in a product is not necessarily the goods requested.
                if len(group) == 1 and re.search(r"\b" + re.escape(group[0]) + r"-\w+", r["body"], re.I):
                    continue
                targets[doc] = r
                break
        return targets

    def matching_docs(self, filters):
        if not filters:
            return self.docs.keys()
        return {r["document"] for r in self.query(filters) if all(match(w, r["body"]) for w in filters)}

    def add(self, answer, *rows, first=False):
        if not rows or not all(r is not None for r in rows):
            return
        quotes = [evidence(r) for r in {r["source"]: r for r in rows}.values()]
        if not all(q["quote"].startswith(q["source"]["anchor"]) for q in quotes):
            return
        self.parts.insert(0 if first else len(self.parts), dict(answer=answer, evidence=quotes))

    def field(self, fields, k, title, extra=None):
        f = fields.get(k)
        if not f:
            self.missing.append(title)
            return
        for reading in [f] + f.get("alternatives", []):
            prefix = "Conflicting readings · " if f.get("alternatives") else ""
            self.add(
                prefix + title + " — " + reading["raw"],
                self.cite(reading),
                *([extra] if extra is not None else []),
            )

    def result(self):
        return dict(
            parts=self.parts,
            missing=list(dict.fromkeys(self.missing)),
            notes=self.notes,
            fallback=EMPTY if not self.parts or self.missing else "",
        )


def named_registration(index, group):
    """Search the legal and trading names themselves, never nearby free text."""
    matches = []
    for meta in index.docs.values():
        if meta["kind"] != "registration":
            continue
        fields = meta["fields"]
        if any(
            all(match(w, fields.get(k, {}).get("raw", "")) for w in group)
            for k in ("registrant", "trade_name", "gstin")
        ):
            matches.append(fields)
    for f in matches:
        for key, label in [
            ("registrant", "Registrant"),
            ("trade_name", "Trade name"),
            ("gstin", "Registration GSTIN"),
        ]:
            if f.get(key) or key == "gstin":
                index.field(f, key, label)
    return bool(matches)


def parties(index, q, terms):
    make = bool(re.search(r"\b(manufactur\w*|ma[dk]e[rs]?|produced)\b", q))
    tax = bool(re.search(r"gstin|gst (?:no|number|id)|tax (?:number|id)", q))
    sell = bool(
        re.search(
            r"\b(?:suppl\w*|sell\w*|sold|vendor|distribut\w*|bought|buy|purchas\w*|sourced|provider)\b", q
        )
    )
    buyer = bool(re.search(r"buyer|bill(?:ed)? to|customer", q))
    chunks = [x for x in re.split(r",|\band\b|\?|\bwhat\b|\bwho\b", q) if x.strip()]
    tax_words = [w for x in chunks if "gst" in x for w in words(x) if w not in STOP]
    groups = [tuple(w for w in words(x) if w not in STOP) for x in chunks]
    groups = list(dict.fromkeys(g for g in groups if g)) or [()]
    for group in groups[:8]:
        if (tax or "trade" in q or "registrant" in q) and not (sell or make or buyer):
            if named_registration(index, group) and group:
                continue
        targets = index.invoice_hits(group)
        title = " ".join(group).capitalize()
        if not targets:
            index.missing.append(title or "Supplier or manufacturer")
            continue
        for doc, hit in list(targets.items())[:12]:
            f = index.docs[doc]["fields"]

            def names(k, group=group, f=f):
                return bool(group and f.get(k) and all(match(w, f[k]["raw"]) for w in group))

            named_maker = names("manufacturer") and not names("vendor")
            named_buyer = names("buyer") or names("buyer_gstin")
            want_maker = make or (tax and named_maker)
            want_buyer = buyer or (tax and named_buyer)
            if sell or (not want_maker and not want_buyer):
                index.field(f, "vendor", (title + " · " if title else "") + "Supplier", hit)
            if want_buyer:
                index.field(f, "buyer", "Bill to", hit)
            need_tax = tax and (not tax_words or set(tax_words).issubset(group))
            if want_maker:
                index.field(f, "manufacturer", "Manufacturer", hit)
                manufacturer = (f.get("manufacturer") or {}).get("value", "")
                if need_tax or "trade" in q:
                    linked = [
                        m["fields"]
                        for m in index.docs.values()
                        if m["kind"] == "registration"
                        and manufacturer
                        and m["fields"].get("registrant", {}).get("value", "").casefold()
                        == manufacturer.casefold()
                    ]
                    if linked:
                        for reg in linked:
                            index.field(reg, "gstin", "Manufacturer GSTIN", index.cite(reg["registrant"]))
                            if reg.get("trade_name"):
                                index.field(reg, "trade_name", "Registered trade name")
                    elif manufacturer and manufacturer == (f.get("vendor") or {}).get("value"):
                        index.field(f, "gstin", "Manufacturer and supplier GSTIN")
                    else:
                        index.missing.append("Manufacturer GSTIN")
            elif need_tax:
                index.field(
                    f,
                    "buyer_gstin" if want_buyer else "gstin",
                    (title + " · " if title else "") + ("Buyer GSTIN" if want_buyer else "Supplier GSTIN"),
                )


def deadlines(index, q, terms):
    hits = index.query(terms + ["deadline", "within", "overrides", "received", "standard"])
    qualifiers = [
        t
        for t in terms
        if t
        not in set(
            "filing file applies apply rule rules service notice agreement long submit request requests must after before schedule days date need period required time limit applicable standard specific general may governs governs deadline under controls contract".split()
        )
    ]
    cold = any(w in variants("cold") for w in terms)
    focused = []
    general = []
    notices = []
    for r in hits:
        text = r["body"]
        kind = index.docs[r["document"]]["kind"]
        if kind == "notice" and re.search(
            r"(?:does not|defined in|verified separately).*(?:deadline|agreement)|interval is defined",
            text,
            re.I,
        ):
            notices.append(r)
            continue
        if not re.search(
            r"\b\d+[- ]+(?:(?:calendar|business|working)[- ])?(?:day|hour|month|week)s?\b", text, re.I
        ):
            continue
        combined = r["heading"] + " " + text
        if re.search(r"\bstandard\b", text, re.I) and "overrid" not in text.lower():
            general.append(r)
        if cold and not match("cold", combined):
            continue
        if any(w in variants("shipment") for w in terms) and not match("shipment", combined):
            continue
        if "standard" in terms and not cold and "standard" not in combined.lower():
            continue
        if not cold and "standard" in terms and "overrid" in text.lower():
            continue
        if not qualifiers and not any(
            re.search(r"(?i)within|deadline|no later|before|must|shall", s) for s in (text, r["heading"])
        ):
            continue
        if any(
            not match(w, combined)
            for w in qualifiers
            if w
            not in variants("deadline")
            | variants("claim")
            | variants("shipment")
            | variants("delay")
            | variants("cold")
        ):
            continue
        if any(w in variants("claim") for w in terms) and not match("claim", text):
            continue
        if any(w in variants("delay") for w in terms) and not match("delay", combined):
            continue
        score = (
            sum(match(w, text) for w in terms)
            + 3 * ("overrid" in text.lower())
            + 2 * ("within" in text.lower())
        )
        focused.append((score, r))
    if focused and notices:
        refs = {ref for _, r in focused for ref in index.docs[r["document"]].get("refs", [])}
        if refs:
            notices = [r for r in notices if refs.intersection(index.docs[r["document"]].get("refs", []))]
    shown = set()

    def show(r, label):
        if r["body"] in shown:
            return
        shown.add(r["body"])
        sentences = re.split(r"(?<=[.!?])\s+", r["body"])
        heading = r["heading"].split(" / ")[0] if label == "Notice" else r["heading"]
        relevant = [
            line
            for line in sentences
            if re.search(r"(?i)overrid|deadline|within|interval|days?|hours?|months?|amend", line)
        ]
        index.add(label + " · " + heading + "\n" + " ".join((relevant or sentences)[:3]), r)

    for _, r in sorted(focused, key=lambda x: -x[0])[:3]:
        if re.search(r"(?i)amendment|supersedes|replaces", r["body"] + " " + r["heading"]):
            show(r, "Amended term · compare the earlier wording")
        elif "overrid" in r["body"].lower():
            show(r, "Specific rule")
        else:
            show(r, "Time limit")
        if "overrid" in r["body"].lower():
            others = [o for o in general if o["document"] == r["document"]]
            if others:
                show(
                    max(others, key=lambda o: "within" in o["body"].lower()),
                    "General rule overridden for this case",
                )
    if not focused:
        index.missing.append("Applicable deadline")
    if notices and (
        not qualifiers
        or all(
            any(match(w, r["body"] + " " + r["heading"]) for r in notices)
            for w in qualifiers
            if w not in variants("deadline") | variants("claim")
        )
    ):
        show(max(notices, key=lambda r: "deadline" in r["body"]), "Notice")
    elif "notice" in q:
        index.missing.append("Service notice")


def general(index, q, terms):
    ids = re.findall(r"\b[a-z0-9]+(?:[-./][a-z0-9]+)+\b", q)
    ids = [v for v in ids if any(ch.isdigit() for ch in v)]
    simple = [
        w
        for w in terms
        if w not in ("clause", "section", "details", "line", "row", "items", "amounts", "please")
    ]
    unique = set()
    for r in index.query(simple or words(q)):
        body = r["body"]
        text = body + " " + r["heading"]
        if any(not re.search(r"(?<![\w-])" + re.escape(v) + r"(?![\w-])", text, re.I) for v in ids):
            continue
        if not simple or not all(match(w, text) for w in simple):
            continue
        if body in unique or (ids and body in r["heading"] and len(body.split()) <= 5):
            continue
        if not ids and not any(match(w, body) for w in simple):
            continue
        unique.add(body)
        index.add(body, r)
        if len(unique) >= 6:
            break


def answer(c, u, client, scope, query):
    q = " ".join(query.casefold().split())
    q = re.sub(r"\b(gstin|total)s\b", r"\1", q)
    key = (CONFIG, u["firm"], u["id"], u["role"], u["epoch"], client["id"], client["version"], scope, q)
    with _lock:
        if key in _cache:
            until, result = _cache.pop(key)
            if until > time.monotonic():
                _cache[key] = (until, result)
                return dict(result, cache="HIT")
    idx = Index(c, u["firm"], client["id"], scope)
    terms = [w for w in words(q) if w not in STOP]
    if re.search(
        r"deadline|how (?:many days|long)|time limit|filing (?:window|period)|\bwhen\b.*(?:claim|remedy)", q
    ):
        deadlines(idx, q, terms)
    elif "credit note" in q and re.search(r"original|invoice|refer|against", q):
        filters = [
            w
            for w in terms
            if w
            not in "credit note original reference references referenced linked relate relates against".split()
        ]
        for meta in idx.docs.values():
            if meta["kind"] != "credit":
                continue
            f = meta["fields"]
            if not all(any(v and match(w, v["raw"]) for v in f.values()) for w in filters):
                continue
            idx.field(f, "original_invoice", "Referenced original invoice")
            if "total" in q:
                idx.field(f, "total", "Credit amount")
    elif measure := invoice_measure(q):
        invoice_totals(idx, q, terms, measure)
    elif re.search(
        r"\b(?:suppl\w*|vendor\w*|seller|sold|sells|sourced|provider|distributor|manufactur\w*|made|maker|gstin|gst number|trade name|registrant|buyer|bill(?:ed)? to|purchased|bought)\b",
        q,
    ):
        parties(idx, q, terms)
    elif re.search(r"\b(?:total|due|subtotal|date|invoice number|currency|original invoice)\b", q):
        selected = [
            (k, title)
            for k, title, pat in [
                ("total", "Reported total", r"\btotal\b|\bdue\b"),
                ("date", "Invoice date", r"\bdate\b"),
                ("currency", "Currency", r"currency"),
                ("subtotal", "Subtotal", "subtotal"),
                ("original_invoice", "Original invoice", "original invoice"),
                ("invoice_number", "Document number", "invoice number"),
            ]
            if re.search(pat, q)
        ]
        filters = [
            w
            for w in terms
            if w
            not in "total due amount printed reported final date currency subtotal original credit note balance grand payable".split()
        ]
        matches = idx.matching_docs(filters)
        for doc, meta in idx.docs.items():
            if meta["kind"] not in ("credit", "invoice") or ("credit" in q and meta["kind"] != "credit"):
                continue
            if doc not in matches:
                continue
            for k, title in selected:
                idx.field(meta["fields"], k, title)
    else:
        general(idx, q, terms)
    result = idx.result()
    with _lock:
        _cache[key] = (time.monotonic() + 300, result)
        while len(_cache) > 128:
            _cache.popitem(last=False)
    return dict(result, cache="MISS")
