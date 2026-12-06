# SPDX-License-Identifier: Apache-2.0
"""Did the bank feed drop out, or post the same entries twice? The bank account in your books against the bank.

  gap         a stretch of at least --gap business days in which the books hold no line of the account while the bank
              shows lines nobody booked: the feed was disconnected. One answer per stretch, citing every bank line in
              it, with the money in and the money out kept apart.
  duplicate   two books lines of the same amount within --days business days where the bank shows the amount fewer
              times: an entry posted again when the feed was reconnected. One answer per pair, citing both entries.
  books_only  in the books and not at the bank, and no duplicate explains it.
  bank_only   at the bank and not in the books, and no gap explains it.

The pairing is books-bank's own (equal amounts, one to one, within --days business days), so the two jobs never
disagree about a line. Nothing is netted or dropped: every line books-bank leaves unmatched is in exactly one answer
here. A gap is measured in the books' own dates, over the bank files' period only. Amounts stay in minor units.
Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

from datetime import date, timedelta

from quarter import bizdays, money
from quarter.nickel import books_bank

FORMAT = "quarter-proofs-feed/1"
KINDS = ("gap", "duplicate", "books_only", "bank_only")
COLUMNS = ("kind", "day", "to", "amount_minor", "in_minor", "out_minor", "currency", "lines", "books", "bank", "why")


def _gaps(booked: set, start: date, end: date, least: int) -> list:
    """Each stretch of the period with no books line and at least `least` business days, as (first, last)."""
    out, first, day = [], None, start
    while day <= end + timedelta(days=1):
        empty = day <= end and day not in booked
        if empty and first is None:
            first = day
        elif not empty and first is not None:
            last = day - timedelta(days=1)
            if sum(bizdays.is_business_day(first + timedelta(days=n)) for n in range((last - first).days + 1)) >= least:
                out.append((first, last))
            first = None
        day += timedelta(days=1)
    return out


def check(
    books_items: list, bank_records: list, account: str, days: int = 3, gap: int = 3, inputs: dict | None = None
) -> dict:
    """Feed gaps and duplicate entries for one account, from books-bank's own pairing."""
    base = books_bank.check(books_items, bank_records, account, days=days)
    matched = [a for a in base["answers"] if a["kind"] == "matched"]
    books_left = [a for a in base["answers"] if a["kind"] == "books_only"]
    bank_left = [a for a in base["answers"] if a["kind"] == "bank_only"]
    answers: list = []

    # A books line left over, beside another books line of its amount: the entry is in the books twice.
    used: set = set()
    twins = [(a, True) for a in matched] + [(a, False) for a in books_left]
    for n, extra in enumerate(books_left):
        if ("left", n) in used:
            continue
        day = date.fromisoformat(extra["day"])
        best = None
        for m, (other, is_match) in enumerate(twins):
            key = ("match", m) if is_match else ("left", m - len(matched))
            if key in used or key == ("left", n) or other["currency"] != extra["currency"]:
                continue
            if other["amount_minor"] != extra["amount_minor"]:
                continue
            apart = books_bank._gap(day, date.fromisoformat(other["day"]))
            if apart <= days and (best is None or (apart, not is_match, m) < best[0]):
                best = ((apart, not is_match, m), key, other)
        if best is None:
            continue
        _, key, other = best
        used.update({key, ("left", n)})
        first, second = sorted([other, extra], key=lambda a: (a["day"], a["books"]))
        amount = money.fmt(abs(extra["amount_minor"]), extra["currency"])
        direction = "out" if extra["amount_minor"] < 0 else "in"
        at_bank = "the bank shows it once" if other["bank"] else "the bank shows it not at all"
        answers.append(
            {
                "kind": "duplicate",
                "day": first["day"],
                "to": second["day"],
                "amount_minor": extra["amount_minor"],
                "in_minor": None,
                "out_minor": None,
                "currency": extra["currency"],
                "lines": 2,
                "books": [first["books"], second["books"]],
                "bank": [other["bank"]] if other["bank"] else [],
                "why": f"{amount} {direction} is in the books twice ({first['day']} and {second['day']}); {at_bank}",
            }
        )
    for n, a in enumerate(books_left):
        if ("left", n) not in used:
            answers.append(_left(a))

    # A line with no full date marks no day as booked: it is counted as not checked, never placed by guess.
    booked = {b["day"] for b in books_bank._books_lines(books_items, account) if b["day"] is not None}
    stretches = _gaps(booked, *map(date.fromisoformat, base["period"]), gap) if base["period"] else []
    in_gap: set = set()
    for first, last in stretches:
        for currency in sorted({a["currency"] for a in bank_left}):
            inside = [
                (n, a)
                for n, a in enumerate(bank_left)
                if a["currency"] == currency and first <= date.fromisoformat(a["day"]) <= last
            ]
            if not inside:
                continue
            in_gap.update(n for n, _ in inside)
            came = sum(a["amount_minor"] for _, a in inside if a["amount_minor"] > 0)
            went = -sum(a["amount_minor"] for _, a in inside if a["amount_minor"] < 0)
            answers.append(
                {
                    "kind": "gap",
                    "day": str(first),
                    "to": str(last),
                    "amount_minor": came - went,
                    "in_minor": came,
                    "out_minor": went,
                    "currency": currency,
                    "lines": len(inside),
                    "books": [],
                    "bank": [a["bank"] for _, a in sorted(inside, key=lambda x: (x[1]["day"], x[1]["bank"]))],
                    "why": (
                        f"no books line from {first} to {last} while the bank shows {len(inside)} line(s) nobody "
                        f"booked: {money.fmt(came, currency)} in and {money.fmt(went, currency)} out"
                    ),
                }
            )
    for n, a in enumerate(bank_left):
        if n not in in_gap:
            answers.append(_left(a))

    order = {kind: n for n, kind in enumerate(KINDS)}
    answers.sort(key=lambda a: (order[a["kind"]], a["day"], a["amount_minor"], a["books"], a["bank"]))
    return {
        "format": FORMAT,
        "account": account,
        "days": days,
        "gap_days": gap,
        "period": base["period"],
        "counts": {kind: sum(1 for a in answers if a["kind"] == kind) for kind in KINDS},
        "matched": len(matched) - sum(1 for a in answers if a["kind"] == "duplicate" and a["bank"]),
        "books_outside_period": base["books_outside_period"],
        "outside": base["outside"],
        "books_undated": base["books_undated"],
        "undated": base["undated"],
        "reversed_sign": base["reversed_sign"],
        "merged": base["merged"],
        "answers": answers,
        "inputs": inputs or {},
    }


def _left(a: dict) -> dict:
    return {
        "kind": a["kind"],
        "day": a["day"],
        "to": a["day"],
        "amount_minor": a["amount_minor"],
        "in_minor": None,
        "out_minor": None,
        "currency": a["currency"],
        "lines": 1,
        "books": [a["books"]] if a["books"] else [],
        "bank": [a["bank"]] if a["bank"] else [],
        "why": a["why"],
    }


def csv_row(a: dict) -> dict:
    return {**a, "books": "; ".join(a["books"]), "bank": "; ".join(a["bank"])}


def summary(result: dict) -> str:
    c = result["counts"]
    if not result["period"]:
        return f"No bank lines to compare {result['account']} against."
    head = (
        f"{result['account']} against the bank ({result['period'][0]} to {result['period'][1]}): "
        f"{c['gap']} feed gap(s), {c['duplicate']} duplicate(s), {c['books_only']} other line(s) only in the books, "
        f"{c['bank_only']} other line(s) only at the bank."
    )
    if not result["answers"]:
        head += " The feed has no gap and no duplicate."
    if result["books_outside_period"]:
        head += f" {result['books_outside_period']} books line(s) outside the bank files' dates were not checked."
    if result.get("books_undated"):
        head += f" {result['books_undated']} books line(s) have no date and were not checked."
    if result["merged"]:
        head += f" {result['merged']} overlapping bank line(s) merged."
    if result.get("reversed_sign"):
        head += (
            f" {result['reversed_sign']} books line(s) would match only with the sign reversed: this compares bank"
            " accounts; a credit card or other liability account is signed the other way in some ledgers."
        )
    lines = [head]
    for a in result["answers"]:
        cited = "; ".join(a["books"] + a["bank"])
        lines.append(f"- {a['kind']}: {a['why']} ({cited})")
    return "\n".join(lines)
