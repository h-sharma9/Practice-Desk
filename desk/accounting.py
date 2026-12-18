"""Conservative label and table parsing. No values are inferred from balancing."""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation


def number(raw):
    s = re.sub(r"(?i)(?:INR|USD|EUR|GBP|CAD|AUD|[$₹€£, ])", "", raw).strip()
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    if not re.fullmatch(r"[-+]?\d{1,16}(?:\.\d{1,6})?", s):
        return None
    try:
        return str(Decimal(s))
    except InvalidOperation:
        return None


def date(raw):
    for fmt in ["%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%b %d, %Y", "%B %d, %Y"]:
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            pass
    return raw


HEADERS = {
    "description": r"description|item|product|particulars|service|goods",
    "quantity": r"qty|quantity|units? sold|count",
    "unit": r"unit$|uom$",
    "unit_price": r"rate|price|unit (?:price|cost|rate)|cost per",
    "amount": r"amount|taxable|total|line total|extended",
    "decision": r"decision|disposition",
    "comment": r"remarks|operator|comment|notes",
}


def keys(cells):
    return [next((k for k, pattern in HEADERS.items() if re.match(pattern, v, re.I)), v) for v in cells]


def structure(doc, pages):
    fields = {}
    rows = []
    charges = []
    warnings = []
    tables = []
    notes = []

    def warn(msg, src):
        warnings.append(dict(message=msg, source=src))

    def field(k, raw, src, norm=None):
        if not raw or not raw.strip():
            return
        item = dict(value=norm if norm is not None else raw.strip(), raw=raw, source=src)
        if k in fields:
            if fields[k]["value"] != item["value"] and k in (
                "vendor",
                "gstin",
                "total",
                "manufacturer",
                "invoice_number",
            ):
                warn(f"Conflicting {k.replace('_', ' ')}. Check both readings.", src)
                fields[k].setdefault("alternatives", []).append(item)
            return
        fields[k] = item

    lines = [l for p in pages for l in p["lines"]]
    first = " ".join(l["text"] for l in lines[:4]).lower()
    kind = "document"
    if re.search(r"invoice register|register of invoices", first):
        kind = "register"
    elif re.search(r"credit note|credit memo", first):
        kind = "credit"
    elif re.search(r"registrant|gst registration", first):
        kind = "registration"
    elif re.search(r"invoice|supplier|billed from|bill no", first):
        kind = "invoice"
    elif re.search(r"agreement|contract", lines[0]["text"], re.I):
        kind = "agreement"
    elif re.search(r"notice", first):
        kind = "notice"
    billing = kind in ("invoice", "credit")
    last_header = None
    incomplete = False
    for page in pages:
        table = None
        role = None
        pending = {}
        if not page["lines"]:
            warn(
                "No legible text detected.",
                dict(document=doc, page=page["number"], line=0, box=[0, 0, 1, 1], anchor=""),
            )
        for i, l in enumerate(page["lines"]):
            text = l["text"]
            cells = l["cells"]
            src = l["source"]
            if l["method"] == "ink":
                notes.append(dict(value=text, source=src))
                warn(
                    "Illegible mark. Check the original."
                    if "[illegible]" in text
                    else "Handwriting detected. Verify the reading.",
                    src,
                )
            elif l.get("confidence", 1) < 0.50:
                warn("Low OCR confidence. Verify this line.", src)
            if (billing or kind == "registration") and i < 26:
                for j, c in enumerate(cells):
                    c = c.strip()
                    if j in pending:
                        key = pending.pop(j)
                        field(key, re.sub(r"^(?:legal )?name\s*:\s*", "", c, flags=re.I), src)
                    for key, pat in [
                        ("vendor", r"supplier|seller|vendor|billed from|from"),
                        ("buyer", r"bill(?:ed)? to|buyer|customer"),
                        ("manufacturer", r"manufacturer|manufactured by|maker"),
                        ("trade_name", r"trade name"),
                        ("registrant", r"registrant"),
                    ]:
                        m = re.fullmatch(r"(?:" + pat + r")\s*(?::\s*(.+)|/.*)?", c, re.I)
                        if m:
                            if key in ["buyer", "vendor", "registrant"]:
                                role = key
                            if m[1]:
                                field(key, m[1], src)
                            elif key != "registrant":
                                pending[j] = key
                    m = re.match(r"legal name\s*:\s*(.+)", c, re.I)
                    if m:
                        field("registrant" if kind == "registration" else role or "vendor", m[1], src)
                    m = re.match(
                        r"(?i)(?:GSTIN|GST (?:no\.?|number))\s*(?:sample)?\s*:?\s*([A-Z0-9-]{6,})", c
                    )
                    if m and (role or kind == "registration"):
                        key = "buyer_gstin" if role == "buyer" else "gstin"
                        field(key, m[1], src)
                        if l["method"] == "ocr":
                            warn("Scanned tax identifier. Compare characters with the original.", src)
                    if not billing:
                        continue
                    m = re.match(
                        r"(?i)(?:tax )?(?:document no\.?|invoice(?:\s*(?:no\.?|number|id))?|bill no\.?|credit note)(?:\s*[:#]\s*|\s+)([\w/-]*\d[\w/-]*)\b",
                        c,
                    )
                    if m:
                        field("invoice_number", m[1], src)
                    m = re.search(
                        r"(?i)(?:original invoice|against invoice|invoice reference)\s*:?\s*([\w/-]+)", c
                    )
                    if m:
                        field("original_invoice" if kind == "credit" else "order_reference", m[1], src)
                    m = re.search(
                        r"\b(?:\d{1,2} [a-zA-Z]{3,9} \d{4}|\d{4}-\d\d-\d\d|\d{1,2}/\d{1,2}/\d{4}|[a-zA-Z]{3,9} \d{1,2}, \d{4})\b",
                        c,
                    )
                    if m and "due date" not in c.lower() and "date" not in fields:
                        field("date", m[0], src, date(m[0]))
                    m = re.search(r"\b(INR|USD|EUR|GBP|CAD|AUD|AED|JPY|SGD)\b|[₹€£]", c)
                    if m:
                        field("currency", m[0], src, {"₹": "INR", "€": "EUR", "£": "GBP"}.get(m[0]))
            cols = keys(cells)
            is_register = "counterparty" in text.lower() and "tax" in text.lower() and len(cells) >= 5
            if (
                is_register
                or ("description" in cols and ("amount" in cols or "decision" in cols))
                or (
                    len(cells) >= 3
                    and any(
                        re.match("(?i)seq$|code$|id$|control$|classification$|premises role$", x)
                        for x in cells[:1]
                    )
                )
            ):
                ty = (
                    "register"
                    if is_register
                    else "receiving"
                    if "decision" in cols
                    else "items"
                    if "amount" in cols
                    else "table"
                )
                table = dict(type=ty, headers=cells, source=src, rows=[])
                tables.append(table)
                last_header = table
                continue
            if billing:
                label = cells[0].lower().strip()
                m = re.search(r"(?<![\d.])(\(?-?[\d,]+(?:\.\d{1,4})?\)?)\s*$", text)
                if m and len(cells) <= 2:
                    raw = m[1]
                    val = number(raw)
                    if val is not None:
                        if re.match(
                            r"^(?:amount (?:due|payable)|total(?: amount| due| payable| including tax)?\b|grand total|printed total|balance due|invoice total|net payable)",
                            label,
                        ) and not re.match(r"total (?:tax|gst|discount|quantity)", label):
                            field("total", raw, src, val)
                            table = None
                            continue
                        if re.match(r"^(?:net taxable|sub[- ]?total)", label):
                            field("subtotal", raw, src, val)
                            table = None
                            continue
                        charge = re.match(
                            r"^(?:total )?(igst|cgst|sgst|tax|vat|gst|shipping|handling|freight|discount|credit|delivery fee|round off)\b",
                            label,
                        )
                        if charge:
                            amt = (
                                -abs(Decimal(val)) if charge[1] in ("discount", "credit") else Decimal(val)
                            )
                            charges.append(dict(label=charge[1], value=str(amt), raw=raw, source=src))
                            table = None
                            continue
            if (
                not table
                and last_header
                and billing
                and len(cells) == len(last_header["headers"])
                and number(cells[-1]) is not None
            ):
                table = last_header
            if not table:
                continue
            if len(cells) != len(table["headers"]):
                if billing and len(cells) >= 3 and any(number(c) is not None for c in cells):
                    warn("Unaligned line. Confirm missing values.", src)
                    incomplete = True
                continue
            row = dict(raw=cells, source=src)
            ty = table["type"]
            if ty in ("items", "receiving"):
                kv = dict(zip(keys(table["headers"]), cells, strict=False))
                q = re.fullmatch(r"([+-]?[\d,.]+)\s*([a-zA-Z]*)", kv.get("quantity", ""))
                row.update(
                    description=kv["description"],
                    quantity=number(q[1]) if q else None,
                    unit=kv.get("unit") or (q[2] if q else None) or None,
                    unit_price=number(kv.get("unit_price", "")),
                    amount=number(kv.get("amount", "")),
                )
                if ty == "receiving":
                    row.update(decision=kv.get("decision"), comment=kv.get("comment"))
                if ty == "items":
                    if row["amount"] is None:
                        warn("Row amount missing. Review the original.", src)
                        incomplete = True
                    elif "quantity" in kv and row["quantity"] is None:
                        warn("Quantity unclear. Check the original.", src)
                    elif (
                        row["quantity"]
                        and row["unit_price"]
                        and Decimal(row["quantity"]) * Decimal(row["unit_price"]) != Decimal(row["amount"])
                    ):
                        warn("Quantity × rate differs from the line amount.", src)
                    rows.append(row)
            elif ty == "register":
                if not cells[0].isdigit():
                    continue
                row["values"] = dict(zip(table["headers"], cells, strict=False))
            table["rows"].append(row)
    if billing:
        for k in ("vendor", "invoice_number", "date", "currency", "total"):
            fields.setdefault(k, None)
    recon = None
    if billing:
        total = fields["total"]
        ok = rows and total and not incomplete and not total.get("alternatives")
        operands = [v["source"] for v in rows + charges] + ([total["source"]] if total else [])
        recon = dict(status="incomplete", operands=operands, rows_sum=None, computed=None, difference=None)
        if any(ch["label"] in ("igst", "cgst", "sgst") for ch in charges) and any(
            ch["label"] in ("tax", "gst") for ch in charges
        ):
            # A summary plus tax components may double count. Surface all operands.
            ok = False
        if rows and not incomplete:
            base = sum(Decimal(v["amount"]) for v in rows)
            recon["rows_sum"] = str(base)
            if fields.get("subtotal") and Decimal(fields["subtotal"]["value"]) != base:
                warn("Rows differ from the reported subtotal.", fields["subtotal"]["source"])
        if ok:
            calculated = base + sum(Decimal(v["value"]) for v in charges)
            diff = Decimal(total["value"]) - calculated
            recon.update(
                status="mismatch" if diff else "balanced", computed=str(calculated), difference=str(diff)
            )
            if diff:
                warn(f"Printed total minus rows and charges is {diff}.", total["source"])
        else:
            warn(
                "Incomplete reconciliation. Check the rows and final total.", (total or lines[0])["source"]
            )
    return dict(
        kind=kind,
        fields=fields,
        items=rows,
        tables=tables,
        charges=charges,
        reconciliation=recon,
        notes=notes,
        warnings=warnings,
    )
