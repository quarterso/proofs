# SPDX-License-Identifier: Apache-2.0
"""Does the receivables aging summary tie to the A/R control account? The aging's total against the account's ledger
balance on the aging's own day, then each customer against the ledger lines that name it.

One total answer per currency, listed first:

  total_no_ledger   the ledger has no line for the account on or before the aging's day (and no opening balance).
                    Never read as a zero balance.
  total_wrong_side  the ledger balance is on the other side from the aging: a credit balance against an aging that
                    is owed money, or the reverse. Never tied, whatever the amounts.
  total_differs     the aging total is not the ledger balance; the difference is shown whole.
  total_offset      the totals are equal, but not every customer ties or some ledger lines name no customer: the
                    totals meet only because differences cancel. Never a tie. It says how much moves each way:
                    over_minor, what the ledger holds above the aging summed over the answers below, and under_minor,
                    what it holds below, both positive. The summary line begins "Does not tie:".
  total_tied        the totals are equal to the cent, every customer ties and every ledger line names one.

Then one answer per customer:

  differs        the customer is in both, and the amounts are not equal.
  aging_only     the aging lists the customer, and no ledger line on the account names it.
  ledger_only    the ledger lines naming the customer leave a balance, and the aging does not list it.
  unassigned     the account's ledger lines that name no customer, and the opening balance, which names none. One
                 answer per currency. While any exist, no customer is called tied: those lines may be any customer's.
  unproved       the customer's amounts are equal, but unassigned lines exist, so the match is not proved.
  tied           the customer's amounts are equal to the cent and every ledger line names its customer.

The rule of sides: A/R is a debit account. The aging is written in positive numbers for money owed, so 1,200.00 owed
is a 1,200.00 debit balance, and a customer's credit (an overpayment, a credit note) is negative in both. A balance ties
only when the ledger holds the aging's amount on that side.

The aging is a receivables aging summary read by Quarter Ingest 0.3.7 or later (type aging_line): its day is its
own as_of, never today and never the ledger's last day. The books are general ledger exports read by Quarter Ingest
0.3.6 or later (type ledger_line), whose lines name who they were with (`party`). The account's balance is every line
dated on or before the aging's day, plus its line in the opening trial balance when one is given. Lines dated later
are left out and counted. A customer is matched by its name exactly as the aging writes it: a ledger party that
differs only by case, spacing or punctuation is another name, and comes out as aging_only beside ledger_only, never
tied. A sub-customer is matched by its parent and its own name joined by a colon, as QuickBooks names it. A name map
is planned. A customer the ledger names at a zero balance on the aging's day, and the aging leaves out, is counted
and named in cleared_names, not an answer. Nothing is netted: one customer's credit is never set
against another's balance, and a customer who differs is reported even when the totals are equal. Each currency is
its own answer. Amounts stay in integer minor units. Standard library only, Python 3.9 or later.

The same check reads a payables aging summary (Quarter Ingest 0.3.8 or later, type payable_aging_line) against the
A/P control account, with the words and the side changed: one answer per vendor, and A/P is a credit account. The
aging is written in positive numbers for money owed to a vendor, so 1,200.00 owed is a 1,200.00 credit balance. A
vendor's debit balance (a credit the vendor owes back) is negative in the aging and a debit in the ledger, and stays
on its own row: it is never set against another vendor's balance. Answers name `vendor` where receivables name
`customer`, and the format is quarter-proofs-ap-aging/1.
"""

from __future__ import annotations

from quarter import money
from quarter.nickel import flux, tie_out

FORMAT = "quarter-proofs-aging/1"
TOTAL_KINDS = ("total_no_ledger", "total_wrong_side", "total_differs", "total_offset", "total_tied")
CUSTOMER_KINDS = ("differs", "aging_only", "ledger_only", "unassigned", "unproved", "tied")
KINDS = TOTAL_KINDS + CUSTOMER_KINDS
TIED = ("total_tied", "tied")
# What an aging answer says when only the ledger's own opening balance, which names no one, makes it equal.
ONLY = "ties only with the ledger's opening balance, which names no party"
# The two books an aging is read against. sign turns a ledger balance (debits positive) into the aging's own sense.
RECEIVABLES = {
    "record": "aging_line",
    "who": "customer",
    "sign": 1,
    "format": FORMAT,
    "control": "A/R",
    "is": "A/R is a debit account",
    "name": "receivables aging summary",
    "needs": "0.3.7",
}
PAYABLES = {
    "record": "payable_aging_line",
    "who": "vendor",
    "sign": -1,
    "format": "quarter-proofs-ap-aging/1",
    "control": "A/P",
    "is": "A/P is a credit account",
    "name": "payables aging summary",
    "needs": "0.3.8",
}
COLUMNS = (
    "kind",
    "customer",
    "currency",
    "as_of",
    "aging_minor",
    "ledger_minor",
    "ledger_side",
    "difference_minor",
    "over_minor",
    "under_minor",
    "aging_rows",
    "ledger_lines",
    "later_lines",
    "later_minor",
    "cites",
    "why",
)


def _key(name: str) -> str:
    """An account name folded for --account: case and spacing do not matter there."""
    return " ".join(str(name).split()).casefold()


def _side(minor: int) -> str:
    return "debit" if minor > 0 else "credit" if minor < 0 else "zero"


def _aging(aging_items: list, aging_name: str, book: dict = RECEIVABLES) -> tuple[str, list]:
    """The aging's day and its customer (or vendor) rows. Raises ValueError for anything that is not one aging on one
    day."""
    rows = []
    days = set()
    for i in aging_items:
        rec = i.get("record") or {}
        if rec.get("type") != book["record"]:
            raise ValueError(f"{aging_name}: not a {book['name']} (it needs Quarter Ingest {book['needs']} or newer)")
        total = rec.get("total_minor")
        # A blank is not zero: a row with no total is refused, never read as owing nothing.
        if type(total) is not int:
            raise ValueError(f"{aging_name} line {i.get('line')}: the row has no total")
        if not rec.get("as_of"):
            raise ValueError(f"{aging_name}: the aging does not say the day it stands at")
        if not rec.get("currency"):
            raise ValueError(f"{aging_name} line {i.get('line')}: the row has no currency")
        days.add(str(rec["as_of"])[:10])
        parent, customer = rec.get("parent"), str(rec.get(book["who"]) or "")
        name = f"{parent}:{customer}" if parent else customer
        rows.append(
            {
                "name": name,
                "currency": str(rec["currency"]).upper(),
                "minor": total,
                "where": f"{aging_name}:{i.get('line')}",
            }
        )
    if not rows:
        raise ValueError(f"{aging_name}: the aging lists no {book['who']}")
    if len(days) != 1:
        raise ValueError(f"{aging_name}: the aging stands at more than one day ({', '.join(sorted(days))})")
    return days.pop(), rows


def _ledger_openings(items: list) -> tuple:
    """The ledger's own opening balances (opening_balance_line, as Xero's Account Transactions report states them), as
    ({(account, currency): (minor, where)}, the day they stand at), or ({}, None) when the ledger states none."""
    out: dict = {}
    days: set = set()
    for i in items:
        rec = i.get("record") or {}
        if rec.get("type") != "opening_balance_line":
            continue
        key = (rec.get("account"), (rec.get("currency") or "USD").upper())
        out[key] = (int(rec["balance_minor"]), f"{i.get('file') or 'books'} line {i.get('line')}")
        days.add(str(rec.get("as_of"))[:10])
    if len(days) > 1:
        raise ValueError("the ledger's opening balances stand at more than one day")
    return out, (days.pop() if days else None)


def _from(source: str | None, opened: str | None) -> str:
    """Where the opening balance came from, as the answers say it."""
    if source == "ledger":
        return f"opening from the ledger at {opened}"
    if source == "trial balance":
        return f"opening from the opening trial balance at {opened}"
    return ""


def _cite(ln: dict) -> str:
    return f"{ln['file']} line {ln['line']}" if ln.get("line") is not None else ln["where"]


def check(
    books_items: list,
    aging_items: list,
    account: str,
    opening_items: list | None = None,
    aging_name: str = "aging.csv",
    inputs: dict | None = None,
    book: dict = RECEIVABLES,
) -> dict:
    """Every currency's total and every customer, answered once. Raises ValueError when the aging is not one aging on
    one day, the books hold no ledger lines, the account is not in the books, a line on the account has no date, or
    the opening trial balance is not before the aging's day."""
    as_of, rows = _aging(aging_items, aging_name, book)
    opening, opened = tie_out.balances(opening_items) if opening_items else ({}, None)
    source = "trial balance" if opening_items else None
    if not opening_items:
        opening, opened = _ledger_openings(books_items)
        source = "ledger" if opened is not None else None
    if opened is not None and opened >= as_of:
        raise ValueError(f"the opening balances ({opened}) are not before the aging's day {as_of}")
    every = flux.lines(books_items)
    if not every:
        raise ValueError("the books have no ledger lines")
    names = {ln["account"] for ln in every} | {a for a, _c in opening}
    same = [n for n in names if _key(n) == _key(account)]
    if account in names:
        name = account
    elif len(same) == 1:
        name = same[0]
    else:
        raise ValueError(
            f"the books have no account named {account}; give the {book['control']} control account as the ledger names "
            "it. A "
            "missing account is not a zero balance."
        )
    own = [ln for ln in every if ln["account"] == name]
    undated = [ln for ln in own if len(ln["day"]) != 10]
    if undated:
        raise ValueError(
            f"{_cite(undated[0])}: a line on {name} has no date, so it cannot be placed before or after {as_of}"
        )
    own = [ln for ln in own if opened is None or ln["day"] > opened]
    counted = [ln for ln in own if ln["day"] <= as_of]
    later = [ln for ln in own if ln["day"] > as_of]
    start = {c: m for (a, c), (m, _w) in opening.items() if a == name}
    f = money.fmt
    answers: list = []
    cleared: set = set()
    currencies = sorted({r["currency"] for r in rows} | {ln["currency"] for ln in counted} | set(start))
    for cur in currencies:
        got, paid = _currency(cur, as_of, name, rows, counted, later, start, f, book, _from(source, opened))
        answers += got
        cleared |= paid
    order = {k: n for n, k in enumerate(KINDS)}
    answers.sort(
        key=lambda a: (
            a["kind"] not in TOTAL_KINDS,
            order[a["kind"]],
            -abs(a["difference_minor"] or 0),
            str(a["customer"]),
            a["currency"],
        )
    )
    if book["who"] != "customer":
        answers = [{(book["who"] if k == "customer" else k): v for k, v in a.items()} for a in answers]
    return {
        "format": book["format"],
        "book": book["who"],
        "as_of": as_of,
        "account": name,
        "opening": opened,
        "opening_from": source,
        "counts": {k: sum(a["kind"] == k for a in answers) for k in KINDS},
        "later_lines": len(later),
        f"cleared_{book['who']}s": len(cleared),
        "cleared_names": sorted(cleared),
        "answers": answers,
        "inputs": inputs or {},
    }


def _currency(
    cur: str,
    as_of: str,
    account: str,
    rows: list,
    counted: list,
    later: list,
    start: dict,
    f,
    book: dict = RECEIVABLES,
    said_from: str = "",
) -> tuple:
    """One currency's answers (its customers, its unassigned lines and its total), and the customers the ledger names
    at a zero balance on the day that the aging rightly leaves out. `counted` holds only lines on or before the day."""
    aging = [r for r in rows if r["currency"] == cur]
    lines = [ln for ln in counted if ln["currency"] == cur]
    after = [ln for ln in later if ln["currency"] == cur]
    by_aging: dict = {}
    for r in aging:
        by_aging.setdefault(r["name"], []).append(r)
    by_ledger: dict = {}
    loose = []
    for ln in lines:
        party = ln.get("party")
        if party is None or not str(party).strip():
            loose.append(ln)
        else:
            # Exactly as written: a name that differs by case or spacing is another customer until a name map says not.
            by_ledger.setdefault(str(party), []).append(ln)
    opening = start.get(cur)
    unassigned = bool(loose) or bool(opening)
    sign, who = book["sign"], book["who"]
    base = {"currency": cur, "as_of": as_of, "later_lines": 0, "later_minor": 0}
    out = []
    cleared: set = set()
    for key in sorted(set(by_aging) | set(by_ledger)):
        mine, theirs = by_aging.get(key, []), by_ledger.get(key, [])
        shown = key
        owed = sum(r["minor"] for r in mine) if mine else None
        held = sum(ln["minor"] for ln in theirs) if theirs else None
        a = {
            **base,
            "customer": shown,
            "aging_minor": owed,
            "ledger_minor": held,
            "ledger_side": _side(held) if held is not None else None,
            "over_minor": None,
            "under_minor": None,
            "aging_rows": [r["where"] for r in mine],
            "ledger_lines": len(theirs),
            "cites": [_cite(ln) for ln in theirs],
        }
        if not mine:
            if held == 0:
                # Invoiced and paid in full: nothing owed, and rightly not in the aging. Counted, not an answer.
                cleared.add(key)
                continue
            a["kind"], a["difference_minor"] = "ledger_only", held * sign
            a["why"] = (
                f"The ledger's {len(theirs)} line(s) naming this {who} leave {f(held * sign, cur)} at {as_of}; the "
                f"aging does not list the {who}."
            )
        elif not theirs:
            a["kind"], a["difference_minor"] = "aging_only", -owed
            a["why"] = f"The aging lists {f(owed, cur)}; no ledger line on {account} names this {who}."
        else:
            diff = held * sign - owed
            a["difference_minor"] = diff
            a["why"] = (
                f"The aging lists {f(owed, cur)}; the ledger's {len(theirs)} line(s) leave {f(held * sign, cur)}."
            )
            if diff:
                a["kind"] = "differs"
                a["why"] += f" The ledger is {f(abs(diff), cur)} {'over' if diff > 0 else 'under'} the aging."
            elif unassigned:
                a["kind"] = "unproved"
                if opening and said_from.startswith("opening from the ledger") and not loose:
                    a["why"] += f" Equal, but the account {ONLY}, so this {who} is not proved."
                else:
                    a["why"] += f" Equal, but ledger lines that name no {who} could be this {who}'s, so not proved."
            else:
                a["kind"] = "tied"
        out.append(a)
    if unassigned:
        loose_minor = sum(ln["minor"] for ln in loose)
        held = loose_minor + (opening or 0)
        why = f"{len(loose)} ledger line(s) on {account} name no {who}, {f(loose_minor, cur, sign=True)} in all."
        if opening:
            why += f" The opening balance of {f(opening, cur, sign=True)} names no {who} either"
            why += f" ({said_from})." if said_from else "."
        why += f" Until each is given its {who}, no {who} ties."
        out.append(
            {
                **base,
                "kind": "unassigned",
                "customer": None,
                "aging_minor": None,
                "ledger_minor": held,
                "ledger_side": _side(held),
                "difference_minor": held * sign,
                "over_minor": None,
                "under_minor": None,
                "aging_rows": [],
                "ledger_lines": len(loose),
                "cites": [_cite(ln) for ln in loose],
                "why": why,
            }
        )
    total = _total(cur, as_of, account, aging, lines, after, opening, out, f, book)
    if opening is not None and said_from:
        total["why"] += f" The balance includes its {said_from}."
        if opening and said_from.startswith("opening from the ledger") and total["difference_minor"] == 0:
            total["why"] += f" The total {ONLY}."
    out.append(total)
    return out, cleared


def _total(cur, as_of, account, aging, lines, after, opening, customers, f, book: dict = RECEIVABLES) -> dict:
    owed = sum(r["minor"] for r in aging) if aging else None
    later_minor = sum(ln["minor"] for ln in after)
    # What moves each way under the total: the ledger over the aging, and under it, over every answer below.
    over = sum(c["difference_minor"] for c in customers if (c["difference_minor"] or 0) > 0)
    under = -sum(c["difference_minor"] for c in customers if (c["difference_minor"] or 0) < 0)
    a = {
        "over_minor": over,
        "under_minor": under,
        "customer": None,
        "currency": cur,
        "as_of": as_of,
        "aging_minor": owed,
        "aging_rows": [r["where"] for r in aging],
        "ledger_lines": len(lines),
        "later_lines": len(after),
        "later_minor": later_minor,
        "cites": [],
    }
    later = (
        f" {len(after)} ledger line(s) dated after {as_of}, {f(later_minor, cur, sign=True)} in all, are left out."
        if after
        else ""
    )
    if not lines and opening is None:
        why = (
            f"The ledger has no line on {account} in {cur} on or before {as_of}, and no opening balance was given. "
            "No line is not a zero balance."
        )
        return {
            **a,
            "kind": "total_no_ledger",
            "ledger_minor": None,
            "ledger_side": None,
            "difference_minor": None,
            "why": why + later,
        }
    held = (opening or 0) + sum(ln["minor"] for ln in lines)
    side = _side(held)
    shown = f"{f(abs(held), cur)} {side}" if held else f(0, cur)
    a.update(ledger_minor=held, ledger_side=side)
    if owed is None:
        a.update(kind="total_differs", difference_minor=held)
        a["why"] = f"The aging lists no {book['who']} in {cur}; the ledger balance at {as_of} is {shown}." + later
        return a
    diff = held * book["sign"] - owed
    a["difference_minor"] = diff
    why = f"The aging totals {f(owed, cur)} owed; the ledger balance of {account} at {as_of} is {shown}."
    if owed and held and (owed > 0) != (held * book["sign"] > 0):
        a["kind"] = "total_wrong_side"
        why += f" {book['is']} and the aging is written in positive numbers, so the balance is on the wrong side."
    elif diff:
        a["kind"] = "total_differs"
        why += f" The ledger is {f(abs(diff), cur)} {'over' if diff > 0 else 'under'} the aging."
    else:
        open_ = [c for c in customers if c["kind"] != "tied"]
        if open_:
            a["kind"] = "total_offset"
            why += (
                f" Equal only because differences cancel: the ledger is over the aging by {f(over, cur)} and under it "
                f"by {f(under, cur)} across the {len(open_)} answer(s) below that do not tie, so the totals are not a "
                "tie."
            )
        else:
            a["kind"] = "total_tied"
    a["why"] = why + later
    return a


def columns(result: dict) -> tuple:
    """The answer table's columns: receivables name the customer, payables the vendor."""
    who = result.get("book", "customer")
    return tuple(who if k == "customer" else k for k in COLUMNS)


def csv_row(a: dict) -> dict:
    who = "vendor" if "vendor" in a else "customer"
    row = {}
    for k in COLUMNS:
        name = who if k == "customer" else k
        row[name] = " ".join(a[name]) if isinstance(a[name], list) else a[name]
    return row


def summary(result: dict) -> str:
    c = result["counts"]
    who = result.get("book", "customer")
    cleared = result[f"cleared_{who}s"]
    totals = [a for a in result["answers"] if a["kind"] in TOTAL_KINDS]
    said = {
        "total_no_ledger": "no ledger balance",
        "total_wrong_side": "on the wrong side",
        "total_differs": "differs",
        "total_offset": "equal only by offsetting differences",
        "total_tied": "ties",
    }
    head = (
        f"Aging against {result['account']} at {result['as_of']}: "
        + ", ".join(f"{a['currency']} total {said[a['kind']]}" for a in totals)
        + f". {who.capitalize()}s: {c['tied']} tie, {c['unproved']} equal but not proved, {c['differs']} differ, "
        f"{c['aging_only']} only in the aging, {c['ledger_only']} only in the ledger."
    )
    out = [head]
    for a in result["answers"]:
        named = a[who] if a[who] is not None else a["currency"]
        if a["kind"] == "total_offset":
            out.append(f"Does not tie: {a['currency']} total equal only by offsetting differences: {a['why']}")
        else:
            out.append(f"- {a['kind'].replace('_', ' ')}: {named}: {a['why']}")
    if cleared:
        out.append(
            f"- {cleared} {who}(s) the ledger names are at a zero balance on the day and not in "
            f"the aging, as expected: {', '.join(result['cleared_names'])}."
        )
    if result["opening"] is None:
        out.append("- No opening trial balance was given: the balance is the ledger's own lines from its first day.")
    elif result.get("opening_from") == "ledger":
        out.append(
            f"- The opening balance is the ledger's own, at {result['opening']}. It names no {who}, so no {who} ties "
            "until it is assigned."
        )
    return "\n".join(out)
