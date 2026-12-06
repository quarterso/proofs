# SPDX-License-Identifier: Apache-2.0
"""Do the books agree with the bank? Each line of the bank account in your books, against the bank's own lines.

  matched     a books line and a bank line with the same signed amount and currency, posted within --days business
              days of each other. Each pair cites both sides.
  books_only  in the books, not in the bank: a deposit that never arrived, a payment that never cleared, or one booked
              at a different amount.
  bank_only   in the bank, not in the books: a fee, a charge or a deposit nobody booked.

The books file is a general ledger export read by Quarter Ingest (kind books, type ledger_line). Only the lines of the
account you name with --account are compared; the bank files are statements of that same account. A books line has no
file line number, so it cites its ledger entry id. Books lines dated more than --days business days outside the bank files'
dates are left out and counted, so a ledger longer than the statement does not show as missing. Matching is one to one: amounts must be equal
to the minor unit; among candidates, the nearest date wins, then file order. Nothing is guessed: an unmatched line is
listed with both sides' reasons left to you. Overlapping statements are counted once (recurring.dedupe). Amounts stay
in minor units. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

from datetime import date

from quarter import bizdays, money
from quarter.nickel import recurring

FORMAT = "quarter-proofs-books-bank/1"
KINDS = ("books_only", "bank_only", "matched")
COLUMNS = ("kind", "day", "amount_minor", "currency", "books", "bank", "business_days", "why")


def accounts(items: list) -> list:
    """Every account named by the ledger lines, with its line count, most lines first."""
    counts: dict = {}
    for i in items:
        rec = i.get("record") or {}
        if rec.get("type") == "ledger_line":
            counts[rec.get("account")] = counts.get(rec.get("account"), 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))


def _books_lines(items: list, account: str) -> list:
    out = []
    for n, i in enumerate(items):
        rec = i.get("record") or {}
        if rec.get("type") != "ledger_line" or rec.get("account") != account:
            continue
        try:
            day = date.fromisoformat(str(rec.get("day") or "")[:10])
        except ValueError:
            day = None  # a line with no full date: kept, counted, and never matched to a bank line by guess
        out.append(
            {
                "day": day,
                "minor": int(rec["amount_minor"]),
                "currency": rec.get("currency") or "USD",
                "where": f"{i.get('file') or 'books'} entry {rec.get('entry') or n}",
                "order": n,
            }
        )
    return out


def _gap(a: date, b: date) -> int:
    return bizdays.business_days(min(a, b), max(a, b)) if a != b else 0


def check(books_items: list, bank_records: list, account: str, days: int = 3, inputs: dict | None = None) -> dict:
    """Books against bank for one account. books_items are Ingest's raw books items; bank_records are bank Records."""
    every = _books_lines(books_items, account)
    undated = [b for b in every if b["day"] is None]
    books = [b for b in every if b["day"] is not None]
    txns, merged = recurring.dedupe(bank_records)
    bank = [
        {"day": t.day, "minor": t.minor, "currency": t.currency, "where": t.where, "order": n}
        for n, t in enumerate(sorted(txns, key=lambda t: (t.day, t.where)))
    ]
    if bank:
        start, end = min(b["day"] for b in bank), max(b["day"] for b in bank)
        # A line booked a few days before the statement starts, or after it ends, can still clear inside it.
        lo, hi = bizdays.add_business_days(start, -days), bizdays.add_business_days(end, days)
        outside = [b for b in books if not lo <= b["day"] <= hi]
        books = [b for b in books if lo <= b["day"] <= hi]
    else:
        start = end = None
        outside = []

    answers: list = []
    taken: set = set()
    for b in sorted(books, key=lambda x: (x["day"], x["order"])):
        best = None
        for k in bank:
            if k["order"] in taken or k["minor"] != b["minor"] or k["currency"] != b["currency"]:
                continue
            gap = _gap(b["day"], k["day"])
            if gap > days:
                continue
            if best is None or (gap, k["order"]) < (best[0], best[1]["order"]):
                best = (gap, k)
        amount = money.fmt(abs(b["minor"]), b["currency"])
        if best:
            gap, k = best
            taken.add(k["order"])
            answers.append(
                _answer(
                    "matched",
                    b,
                    k,
                    gap,
                    f"{amount} {'out' if b['minor'] < 0 else 'in'}, booked {b['day']}, bank {k['day']}",
                )
            )
        else:
            answers.append(
                _answer(
                    "books_only",
                    b,
                    None,
                    None,
                    f"{amount} {'out' if b['minor'] < 0 else 'in'} booked {b['day']}: no bank line of "
                    f"that amount within {days} business day(s)",
                )
            )
    for k in bank:
        if k["order"] not in taken:
            amount = money.fmt(abs(k["minor"]), k["currency"])
            answers.append(
                _answer(
                    "bank_only",
                    None,
                    k,
                    None,
                    f"{amount} {'out' if k['minor'] < 0 else 'in'} at the bank {k['day']}: no books line "
                    f"of that amount within {days} business day(s)",
                )
            )

    # A ledger signed the other way (a credit card or other liability account, which QuickBooks Online signs by balance
    # change) leaves lines that would pair only with the sign reversed. Say so; never flip it silently.
    books_left = [a for a in answers if a["kind"] == "books_only"]
    bank_left = [a for a in answers if a["kind"] == "bank_only"]
    reversed_pairs = sum(
        1
        for a in books_left
        if any(
            k["amount_minor"] == -a["amount_minor"]
            and k["currency"] == a["currency"]
            and _gap(date.fromisoformat(a["day"]), date.fromisoformat(k["day"])) <= days
            for k in bank_left
        )
    )
    order = {kind: n for n, kind in enumerate(KINDS)}
    answers.sort(key=lambda a: (order[a["kind"]], a["day"], a["amount_minor"]))
    counts = {kind: sum(1 for a in answers if a["kind"] == kind) for kind in KINDS}
    return {
        "format": FORMAT,
        "account": account,
        "days": days,
        "period": [str(start), str(end)] if start else None,
        "counts": counts,
        "books_outside_period": len(outside),
        # The books lines no bank line was looked for: outside the bank files' dates, or with no date at all. They
        # are not mismatches, and they are not checked either, so the books cannot be said to agree while any exist.
        "outside": [
            {"day": str(b["day"]), "amount_minor": b["minor"], "currency": b["currency"], "books": b["where"]}
            for b in sorted(outside, key=lambda x: (x["day"], x["order"]))
        ],
        "books_undated": len(undated),
        "undated": [{"amount_minor": b["minor"], "currency": b["currency"], "books": b["where"]} for b in undated],
        "reversed_sign": reversed_pairs,
        "merged": len(merged),
        "answers": answers,
        "inputs": inputs or {},
    }


def _answer(kind: str, b: dict | None, k: dict | None, gap: int | None, why: str) -> dict:
    side = b or k
    return {
        "kind": kind,
        "day": str(side["day"]),
        "amount_minor": side["minor"],
        "currency": side["currency"],
        "books": b["where"] if b else None,
        "bank": k["where"] if k else None,
        "business_days": gap,
        "why": why,
    }


def csv_row(a: dict) -> dict:
    return a


def summary(result: dict) -> str:
    c = result["counts"]
    if not result["period"]:
        return f"No bank lines to compare {result['account']} against. Nothing was checked."
    head = (
        f"{result['account']} against the bank ({result['period'][0]} to {result['period'][1]}): "
        f"{c['matched']} matched, {c['books_only']} only in the books, {c['bank_only']} only at the bank."
    )
    unchecked = result["books_outside_period"] + result.get("books_undated", 0)
    if c["books_only"] == c["bank_only"] == 0 and not unchecked:
        head += " The books agree with the bank."
    if result["books_outside_period"]:
        head += (
            f" {result['books_outside_period']} books line(s) outside the bank files' dates were not checked: get a "
            "statement that covers them."
        )
    if result.get("books_undated"):
        head += f" {result['books_undated']} books line(s) have no date and were not checked."
    if result["merged"]:
        head += f" {result['merged']} overlapping bank line(s) merged."
    if result.get("reversed_sign"):
        head += (
            f" {result['reversed_sign']} books line(s) would match only with the sign reversed: books-bank compares"
            " bank accounts; a credit card or other liability account is signed the other way in some ledgers."
        )
    lines = [head]
    for a in result["answers"]:
        if a["kind"] != "matched":
            lines.append(f"- {a['kind']}: {a['why']} ({a['books'] or a['bank']})")
    return "\n".join(lines)
