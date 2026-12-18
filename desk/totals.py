"""Evidence-backed sums of printed invoice totals within the current search scope."""

import re
from collections import defaultdict
from decimal import Decimal

# Keep product, party and invoice identifiers as retrieval filters. Instructions
# about presentation and arithmetic are not words that must occur on a bill.
REQUEST_WORDS = set(
    """
    total amount amounts due payable balance final reported printed including inclusive
    included incl after plus igst cgst sgst each every per individual individually
    grand overall combined combine across together sum add up calculate calculated compute
    calculation calculations breakdown break down math working out with supporting
    page pages references citations sources quotes links evidence numbers bills sellers
    separately separate respective then please before excluding without pre taxable subtotal only
""".split()
)
COUNTS = dict(zip("one two three four five six seven eight nine ten".split(), range(1, 11), strict=True))
COUNTS["both"] = 2
COUNT_RE = re.compile(r"(?<![-./])\b(" + "|".join(COUNTS) + r"|\d+) (invoice|bill|supplier|vendor)s?\b")


def invoice_measure(q):
    """Separate invoices including tax from tax-only and pre-tax questions."""
    if re.search(r"\b(credit|date|gstin|original invoice|invoice number)\b", q):
        return
    if not re.search(r"\b(total|amounts?|due|payable|sum|add up|subtotal)\b", q):
        return
    if re.search(r"\b(taxable|(?:before|excluding|without|pre)[ -](?:tax|gst))\b", q):
        return "subtotal"
    if re.search(
        r"\b(total (?:[ics]?gst|tax)(?![ -]inclusive)|(?:[ics]?gst|tax)[ -](?:only|total|amount)|amount of (?:[ics]?gst|tax))\b",
        q,
    ):
        return "tax"
    if "subtotal" in q and not re.search(r"\btotal\b", q):
        return "subtotal"
    if "subtotal" not in q and re.search(
        r"\b(invoices?|bills?|suppliers?|vendors?|combined|grand|including (?:gst|tax))\b", q
    ):
        return "total"


def money(amount):
    return f"{amount:,.{max(2, -amount.as_tuple().exponent)}f}"


TAX_LABELS = {"gst", "tax", "igst", "cgst", "sgst", "vat"}


def ambiguous_tax(charges):
    labels = [c["label"] for c in charges if c["label"] in TAX_LABELS]
    # Repeated lines or a summary alongside components could double-count tax.
    return (
        not labels
        or len(labels) != len(set(labels))
        or (len(labels) > 1 and not set(labels) <= {"cgst", "sgst"})
    )


def calculation(index, fields, charges, printed):
    """Only reconcile a cited summary, never infer tax from the difference."""
    base = fields.get("subtotal")
    if not base or ambiguous_tax(charges):
        return "", []
    rows = [index.cite(f) for f in [base, *charges]]
    if not all(rows):
        return "", []
    computed = Decimal(base["value"])
    text = money(computed)
    for charge in charges:
        value = Decimal(charge["value"])
        computed += value
        sign = "−" if value < 0 else "+"
        label = charge["label"]
        text += f" {sign} {money(abs(value))} {label.upper() if label in TAX_LABELS else label}"
    text += " = " + money(computed)
    diff = printed - computed
    if diff:
        direction = "higher" if diff > 0 else "lower"
        text += (
            f"\nReview needed. The printed total is {money(abs(diff))} {direction} than this calculation."
        )
    return "\n" + text, rows


def invoice_totals(index, q, terms, measure):
    counts = COUNT_RE.findall(q)
    ignore = REQUEST_WORDS | {word for word, _ in counts}
    matches = index.invoice_hits([w for w in terms if w not in ignore])
    bills = {doc: index.docs[doc]["fields"] for doc in matches}
    if not bills:
        index.missing.append("Matching invoice totals")
        return
    combine = re.search(
        r"\b(combin\w*|sum|across|grand|overall|together|add up|total (?:of |for )?all)\b", q
    )
    by_vendor = re.search(r"\b(suppliers?|vendors?|sellers?)\b", q)
    want_tax = re.search(r"\b(?:[ics]?gst|tax)\b", q)
    tax_filter = set(re.findall(r"\b[ics]gst\b", q)) or (
        {"gst", "igst", "cgst", "sgst"} if "gst" in q else TAX_LABELS
    )
    label_type = {"total": "printed total", "subtotal": "subtotal", "tax": "tax"}[measure]
    vendors = defaultdict(list)
    vendor_names = {}
    seen = set()
    amounts = []
    currencies = set()
    warnings = []
    for doc, fields in bills.items():
        charges = index.charges(doc) if measure != "subtotal" else []
        if measure == "tax":
            components = [c for c in charges if c["label"] in tax_filter]
            if ambiguous_tax(components):
                index.missing.append("Unambiguous tax amount")
                continue
        else:
            field = fields.get(measure)
            if not field or field.get("alternatives"):
                index.field(fields, measure, "Invoice " + label_type)
                continue
            components = [field]
        operands = [index.cite(f) for f in components]
        cited = [index.cite(fields[k]) for k in ("vendor", "invoice_number", "currency") if fields.get(k)]
        if not all(operands + cited):
            index.missing.append("Verifiable invoice details")
            continue
        conflicts = [k for k in ("vendor", "invoice_number") if (fields.get(k) or {}).get("alternatives")]
        if conflicts:
            for key in conflicts:
                index.field(fields, key, key.replace("_", " ").title())
            warnings.append("Conflicting invoice details need review.")
            continue
        vendor = (fields.get("vendor") or {}).get("value", "")
        number = (fields.get("invoice_number") or {}).get("value", "")
        currency = (fields.get("currency") or {}).get("value", "")
        label = " · ".join(v for v in (vendor, number) if v) or operands[0]["name"]
        value = sum(Decimal(f["value"]) for f in components)
        amount = (currency + " " + money(value)).strip()
        text = f"{label} — {amount}"
        if measure == "total":
            extra, rows = calculation(index, fields, charges, value)
            if want_tax and (not rows or not any(c["label"] in tax_filter for c in charges)):
                index.missing.append(f"Tax breakdown for {label}")
            text += " as printed" + extra
            cited.extend(rows)
        elif measure == "tax":
            text += " " + " + ".join(c["label"].upper() for c in components)
        else:
            text += " subtotal"
        if matches[doc] is not None:
            cited.append(matches[doc])
        index.add(text, *operands, *cited)
        if by_vendor and not vendor:
            index.missing.append(f"Supplier for {label}")
        identity = (vendor.casefold(), number.casefold())
        if number and identity in seen:
            warnings.append(f"Possible duplicate invoice {label}. Check the copies before adding them.")
        seen.add(identity)
        currencies.add(currency)
        amounts.append((value, operands))
        if vendor:
            name = vendor_names.setdefault(vendor.casefold(), vendor)
            vendors[name].append((value, operands + [cited[0]]))

    if not amounts:
        index.notes.extend(dict.fromkeys(warnings))
        return
    for count, subject in counts:
        expected = COUNTS[count] if count in COUNTS else int(count)
        actual = len(bills) if subject in {"invoice", "bill"} else len(vendors)
        if actual != expected:
            warnings.append(
                f"Requested {expected} {subject}{'s' if expected != 1 else ''}, found {actual} in this selection."
            )
    if len(currencies) != 1 or "" in currencies:
        warnings.append("Different or missing currencies. Check each printed amount separately.")
    if len(amounts) != len(bills):
        warnings.append("Some invoice totals could not be verified.")
    if warnings:
        index.notes.extend(dict.fromkeys(warnings))
        return

    currency = next(iter(currencies))

    def summary(title, entries):
        values, operands = zip(*entries, strict=True)
        rows = [r for group in operands for r in group]
        formula = " + ".join(money(v) for v in values)
        result = money(sum(values))
        index.add(f"{title} — {currency} {result}\n{formula} = {result}", *rows, first=True)

    if by_vendor:
        for name, entries in vendors.items():
            if len(entries) > 1 and not (combine and len(entries) == len(amounts)):
                summary(name + " · Supplier total", entries)
    if len(amounts) > 1 and combine:
        summary("Combined " + label_type, amounts)
