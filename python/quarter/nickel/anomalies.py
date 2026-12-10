# SPDX-License-Identifier: Apache-2.0
"""Which ledger entries would an auditor ask about? A scan of general ledger lines for the patterns a review looks at.

  duplicate     two entries with the same amount to the same account within --days days of each other: an invoice
                paid twice, a bill booked twice. The pair is one answer, naming both entries.
  round         an entry of at least --round (default 1,000) in whole thousands, with no cents: estimates, plugs and
                made-up amounts are often round. A weak signal on its own (rent and salaries are round too), so it is
                listed last.
  weekend       an entry dated on a Saturday or Sunday.
  rare_account  with --rare N, a line to an account the ledger uses at most N times, of at least --rare-min (default
                500): money in an account nobody normally touches. Off by default: on a short ledger every account is
                rare, so give it a year of lines.
  under_limit   with --limit, an entry within 2% below that approval limit: sized to stay under it. One entry at a
                time: a payment split into two entries that each sit well under the limit is not found here.

The books are general ledger exports read by Quarter Ingest (kind books, type ledger_line), read as flux reads them: a
line in two exports counts once. Duplicates compare every line, account by account, so a repeated smaller line inside
a larger entry is found; a pair of entries is still one answer. The other checks judge an entry by its largest line, so
the two sides of one transaction are not flagged twice. Nothing here says an entry is wrong: each answer is a question to ask,
with the entries cited.

A line Quarter Ingest marks "single" (its partner is unknown: Xero Account Transactions, or a General Ledger Detail
transaction whose other side is not in the file) is a real line but not a complete entry. It is compared as a duplicate
candidate on the same keys as every entry (account, amount, currency, days apart), so a duplicate never hides because of
how pairing came out; it is counted (`single_lines`), and its citation and why say its partner is unknown. The other
checks judge it alone. Lines Ingest could not split into entries (`merged`, from the head line) cannot show duplicates:
the result says which rows. Amounts stay in minor units. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from quarter import money
from quarter.nickel import flux, ledger_head

FORMAT = "quarter-proofs-anomalies/1"
KINDS = ("duplicate", "under_limit", "rare_account", "weekend", "round")
COLUMNS = ("kind", "day", "account", "amount_minor", "currency", "entry", "other", "why")
UNDER = Decimal("0.02")  # how far below --limit counts as just under it


def _entries(lines: list) -> dict:
    """Ledger lines grouped by entry (the citation names the export and the entry id)."""
    out: dict = {}
    for ln in lines:
        out.setdefault(ln["where"], []).append(ln)
    return out


def _answer(kind, day, account, minor, cur, entry, other, why) -> dict:
    return {
        "kind": kind,
        "day": day,
        "account": account,
        "amount_minor": minor,
        "currency": cur,
        "entry": entry,
        "other": other,
        "why": why,
    }


def check(
    items: list,
    days: int = 3,
    round_major: Decimal = Decimal(1000),
    rare: int = 0,
    rare_major: Decimal = Decimal(500),
    limit_major: Decimal | None = None,
    inputs: dict | None = None,
    merged: list | None = None,
) -> dict:
    """Every entry or pair worth a question. Raises ValueError when the books hold no ledger lines."""
    lines = [ln for ln in flux.lines(items) if ln["minor"] != 0 and len(ln["day"]) == 10]
    if not lines:
        raise ValueError("the books have no ledger lines")
    f = money.fmt
    entries = _entries(lines)
    answers: list = []

    # Duplicates: the same signed amount to the same account, from different entries, within `days` days. A line whose
    # partner is unknown is compared like any other: a duplicate must never hide because of how pairing came out.
    single = [ln for ln in lines if ln.get("single")]
    by_key: dict = {}
    for ln in lines:
        by_key.setdefault((ln["account"], ln["minor"], ln["currency"]), []).append(ln)
    pairs: dict = {}
    for (account, minor, cur), group in by_key.items():
        group = sorted(group, key=lambda x: (x["day"], x["where"]))
        for a, b in zip(group, group[1:]):
            gap = (date.fromisoformat(b["day"]) - date.fromisoformat(a["day"])).days
            if a["where"] != b["where"] and gap <= days:
                pairs.setdefault((a["where"], b["where"]), (a, b, gap, []))[3].append(account)
    for (first, second), (a, b, gap, accounts) in pairs.items():
        accounts = sorted({str(x) for x in accounts})
        answers.append(
            _answer(
                "duplicate",
                b["day"],
                ", ".join(accounts),
                abs(a["minor"]),
                a["currency"],
                second,
                first,
                f"{f(abs(a['minor']), a['currency'])} to {', '.join(accounts)} in {first} on {a['day']} and again in "
                f"{second} on {b['day']}, {gap} day(s) apart",
            )
        )

    # Entry-level patterns, judged by each entry's largest line.
    for where, group in entries.items():
        top = max(group, key=lambda x: (abs(x["minor"]), str(x["account"])))
        cur, size, day = top["currency"], abs(top["minor"]), top["day"]
        accounts = ", ".join(sorted({str(x["account"]) for x in group}))
        alone = " (one line; the rest of its entry is unknown)" if any(x.get("single") for x in group) else ""
        step = money.to_minor(Decimal(1000), cur)  # whole thousands in the entry's own currency
        if limit_major is not None:
            limit = money.to_minor(limit_major, cur)
            if limit * (1 - UNDER) <= size < limit:
                answers.append(
                    _answer(
                        "under_limit",
                        day,
                        accounts,
                        size,
                        cur,
                        where,
                        "",
                        f"{f(size, cur)} on {day} ({accounts}), {f(limit - size, cur)} under the {f(limit, cur)} limit"
                        + alone,
                    )
                )
        if size >= money.to_minor(round_major, cur) and size % step == 0:
            answers.append(
                _answer(
                    "round",
                    day,
                    accounts,
                    size,
                    cur,
                    where,
                    "",
                    f"{f(size, cur)} on {day} ({accounts}), in whole thousands" + alone,
                )
            )
        if date.fromisoformat(day).weekday() >= 5:
            name = "Saturday" if date.fromisoformat(day).weekday() == 5 else "Sunday"
            answers.append(
                _answer(
                    "weekend",
                    day,
                    accounts,
                    size,
                    cur,
                    where,
                    "",
                    f"{f(size, cur)} ({accounts}) dated {day}, a {name}" + alone,
                )
            )

    # Rarely used accounts: each line of an account the ledger uses at most `rare` times, if it is large enough.
    uses: dict = {}
    for ln in lines:
        uses.setdefault(ln["account"], []).append(ln)
    for account, group in uses.items():
        if rare <= 0 or len(group) > rare:
            continue
        for ln in group:
            if abs(ln["minor"]) >= money.to_minor(rare_major, ln["currency"]):
                answers.append(
                    _answer(
                        "rare_account",
                        ln["day"],
                        account,
                        abs(ln["minor"]),
                        ln["currency"],
                        ln["where"],
                        "",
                        f"{f(ln['minor'], ln['currency'], sign=True)} to {account} on {ln['day']}; the ledger uses "
                        f"{account} {len(group)} time(s)",
                    )
                )

    answers.sort(key=lambda a: (KINDS.index(a["kind"]), a["day"], a["entry"], str(a["account"])))
    days_seen = sorted({ln["day"] for ln in lines})
    result = {
        "format": FORMAT,
        "period_from": days_seen[0],
        "period_to": days_seen[-1],
        "entries": len(entries),
        # Lines whose partner is unknown: real lines, never compared as duplicates.
        "single_lines": len(single),
        "counts": {k: sum(a["kind"] == k for a in answers) for k in KINDS},
        "answers": answers,
        "inputs": inputs or {},
    }
    note = ledger_head.merged_note(merged or [])
    if note:
        result["notes"] = [note[0].upper() + note[1:]]
    return result


def csv_row(a: dict) -> dict:
    return {k: a[k] for k in COLUMNS}


def summary(result: dict) -> str:
    c = result["counts"]
    shown = [f"{c[k]} {k.replace('_', ' ')}" for k in KINDS if c[k]]
    head = (
        f"{result['entries']} entries from {result['period_from']} to {result['period_to']}: "
        + (", ".join(shown) or "nothing to ask about")
        # A line whose partner is unknown is compared on its own account and amount; the first line says how many.
        + (
            f"; {result['single_lines']} single lines (partner unknown) compared on their own account and amount"
            if result.get("single_lines")
            else ""
        )
        + "."
    )
    out = [head] + [f"- {a['kind'].replace('_', ' ')}: {a['why']}" for a in result["answers"]]
    if result.get("single_lines"):
        out.append(
            f"- {result['single_lines']} line(s) have no known partner (entry_basis single): compared as duplicates "
            "on their own account and amount; the other checks judge each one alone."
        )
    out += [f"- {t}." for t in result.get("notes") or []]
    return "\n".join(out)
