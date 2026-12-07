# SPDX-License-Identifier: Apache-2.0
"""Did we pay a vendor twice, or pay into a new bank account? Payments you sent, from your bank's payment files.

  duplicate     the same vendor paid the same amount again within --days calendar days. Each cites both payments.
  bank_changed  a vendor paid into an account it was never paid into before, after earlier payments to another
                account. The classic sign of a vendor-email fraud: check the new account with the vendor by phone
                before the next payment. Accounts are compared by Quarter Ingest's account fingerprint, never the
                number itself.
  paid          every other payment, one answer each, so the totals add up.

Payments are the bill payments in the files (NACHA credits that Quarter Ingest types bill_payment). A vendor is the
payment's counterparty id, else its name. The same file and line read twice count once; two different files that
share a name are told apart by the path given (the command line does this), never merged. Nothing is guessed: a payment
with no account fingerprint is never called a change. Amounts stay in minor units. Standard library only, Python 3.9
or later.
"""

from __future__ import annotations

from quarter import money

FORMAT = "quarter-proofs-ap/1"
KINDS = ("bank_changed", "duplicate", "paid")
COLUMNS = ("kind", "vendor", "day", "amount_minor", "currency", "account", "lines", "why")


def _account(rec: dict):
    for ref in rec.get("refs") or []:
        if isinstance(ref, dict) and ref.get("type") == "account" and ref.get("external_id"):
            return ref["external_id"]
    return None


def payments(records: list) -> list:
    """The bill payments in the records, once each, in date then file order."""
    seen: set = set()
    out = []
    for r in records:
        if r.type != "bill_payment":
            continue
        where = f"{r.file} line {r.line}" if r.line is not None else f"{r.file} {r.source_id}"
        if where in seen:
            continue
        seen.add(where)
        party = r.record.get("counterparty") if isinstance(r.record.get("counterparty"), dict) else {}
        name = party.get("name") or "unknown vendor"
        out.append(
            {
                "vendor": party.get("external_id") or name.lower(),
                "name": name,
                "day": r.occurred_on,
                "minor": abs(int(r.amount_minor)),
                "currency": r.currency,
                "account": _account(r.record),
                "where": where,
            }
        )
    out.sort(key=lambda p: (p["day"], p["where"]))
    return out


def check(records: list, days: int = 14, inputs: dict | None = None) -> dict:
    """Every bill payment answered once: bank_changed, duplicate or paid."""
    pays = payments(records)
    answers: list = []
    accounts_seen: dict = {}  # vendor -> accounts paid before
    for n, p in enumerate(pays):
        amount = money.fmt(p["minor"], p["currency"])
        before = accounts_seen.setdefault(p["vendor"], set())
        earlier = [
            q
            for q in pays[:n]
            if q["vendor"] == p["vendor"]
            and q["minor"] == p["minor"]
            and q["currency"] == p["currency"]
            and (p["day"] - q["day"]).days <= days
        ]
        if p["account"] and before and p["account"] not in before:
            kind = "bank_changed"
            why = (
                f"{p['name']}: {amount} on {p['day']} to an account never paid before "
                f"({len(before)} other account(s) paid earlier); confirm it with the vendor by phone"
            )
            lines = [p["where"]] + [q["where"] for q in pays[:n] if q["vendor"] == p["vendor"]]
        elif earlier:
            kind = "duplicate"
            q = earlier[-1]
            why = f"{p['name']}: {amount} on {p['day']}, and the same amount on {q['day']}, {(p['day'] - q['day']).days} day(s) apart"
            lines = [p["where"], q["where"]]
        else:
            kind = "paid"
            why = f"{p['name']}: {amount} on {p['day']}"
            lines = [p["where"]]
        if p["account"]:
            before.add(p["account"])
        answers.append(
            {
                "kind": kind,
                "vendor": p["name"],
                "day": str(p["day"]),
                "amount_minor": p["minor"],
                "currency": p["currency"],
                "account": p["account"],
                "lines": lines,
                "why": why,
            }
        )
    order = {k: i for i, k in enumerate(KINDS)}
    answers.sort(key=lambda a: (order[a["kind"]], a["day"], a["vendor"]))
    counts = {k: sum(1 for a in answers if a["kind"] == k) for k in KINDS}
    totals: dict = {}
    for a in answers:
        totals[a["currency"]] = totals.get(a["currency"], 0) + a["amount_minor"]
    return {
        "format": FORMAT,
        "days": days,
        "counts": counts,
        "paid_total": totals,
        "answers": answers,
        "inputs": inputs or {},
    }


def csv_row(a: dict) -> dict:
    return {**a, "lines": "; ".join(a["lines"])}


def summary(result: dict) -> str:
    c = result["counts"]
    n = sum(c.values())
    if not n:
        return "No bill payments in these files."
    totals = ", ".join(money.fmt(v, k) for k, v in sorted(result["paid_total"].items()))
    head = f"{n} payment(s), {totals} in all: {c['bank_changed']} to a new account, {c['duplicate']} possible duplicate(s)."
    lines = [head]
    for a in result["answers"]:
        if a["kind"] != "paid":
            lines.append(f"- {a['kind']}: {a['why']} ({'; '.join(a['lines'])})")
    return "\n".join(lines)
