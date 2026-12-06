# SPDX-License-Identifier: Apache-2.0
"""Does a schedule you keep tie to the ledger? Prepaids, accruals, fixed assets, deferred revenue: each account on the
schedule against that account's ledger balance on one day.

  differs         the schedule's total for the account is not the ledger balance; the difference is shown whole.
  not_in_ledger   the schedule names an account the ledger has no line for. Never read as a zero balance.
  tied            the schedule's total is the ledger balance, to the cent.

The schedule is a CSV you keep: one row per item, with an `account` column and an `amount` (or `balance`) column, and
any other columns you like. An account's rows are added up. The books are general ledger exports read by Quarter
Ingest (kind books, type ledger_line). The ledger balance of an account on --as-of is every line dated on or before
that day, plus its line in the opening trial balance when one is given; a ledger that does not begin at zero needs
that opening balance, or every balance sheet account differs by what came before.

A schedule is written in positive numbers, and a liability or deferred revenue account carries a credit balance. So a
positive schedule total ties to a credit balance of the same size, and the answer says which side the ledger is on. A
negative schedule total ties only to a ledger balance of the same sign.

A ledger line with no full date is still money: it stays in the balance and is counted. Lines dated after --as-of are
left out and counted, since they are the usual reason a schedule rolled forward last month no longer ties to
today's ledger. Nothing is netted or guessed: an account either ties or shows its difference. Amounts stay in minor
units. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

from quarter import money
from quarter.nickel import flux, tie_out

FORMAT = "quarter-proofs-schedule/1"
KINDS = ("differs", "not_in_ledger", "tied")
COLUMNS = (
    "kind",
    "account",
    "currency",
    "as_of",
    "schedule_minor",
    "ledger_minor",
    "side",
    "difference_minor",
    "items",
    "ledger_lines",
    "later_lines",
    "later_minor",
    "schedule_rows",
    "why",
)


def check(
    books_items: list,
    rows: list,
    as_of: str,
    opening_items: list | None = None,
    schedule_name: str = "schedule.csv",
    inputs: dict | None = None,
) -> dict:
    """One answer per account on the schedule. `rows` are {"account", "amount" (Decimal, major units), "line"}.
    Raises ValueError when the books hold no ledger lines, the schedule has no rows, or the opening trial balance
    is not before the day."""
    if not rows:
        raise ValueError("the schedule has no rows")
    opening, opened = tie_out.balances(opening_items) if opening_items else ({}, None)
    if opened is not None and opened >= as_of:
        raise ValueError(f"the opening trial balance ({opened}) is not before {as_of}")
    lines = flux.lines(books_items)
    if not lines:
        raise ValueError("the books have no ledger lines")

    def dated(ln: dict) -> bool:
        return len(ln["day"]) == 10

    lines = [ln for ln in lines if opened is None or not dated(ln) or ln["day"] > opened]
    by: dict = {}
    for ln in lines:
        by.setdefault(ln["account"], []).append(ln)
    for account, _currency in opening:
        by.setdefault(account, [])
    folded: dict = {}
    for account in by:
        folded.setdefault(str(account).casefold().strip(), []).append(account)

    wanted: dict = {}
    for r in rows:
        wanted.setdefault(r["account"], []).append(r)

    f = money.fmt
    answers = []
    undated = 0
    for name, items in wanted.items():
        same = folded.get(name.casefold().strip(), [])
        account = name if name in by else same[0] if len(same) == 1 else None
        own = by.get(account, []) if account is not None else []
        currencies = sorted({ln["currency"] for ln in own} | {c for a, c in opening if a == account})
        cur = currencies[0] if len(currencies) == 1 else "USD"
        stated = sum(money.to_minor(r["amount"], cur) for r in items)
        cited = [f"{schedule_name}:{r['line']}" for r in items]
        base = {
            "account": account if account is not None else name,
            "currency": cur,
            "as_of": as_of,
            "schedule_minor": stated,
            "items": len(items),
            "schedule_rows": cited,
        }
        if account is None or len(currencies) > 1:
            why = (
                f"The ledger has lines in {', '.join(currencies)} for this account; a schedule ties one currency."
                if len(currencies) > 1
                else f"The ledger has no line for an account named {name}. A missing account is not a zero balance."
            )
            answers.append(
                {
                    **base,
                    "kind": "not_in_ledger",
                    "ledger_minor": None,
                    "side": None,
                    "difference_minor": None,
                    "ledger_lines": 0,
                    "later_lines": 0,
                    "later_minor": 0,
                    "why": why,
                }
            )
            continue
        counted = [ln for ln in own if not dated(ln) or ln["day"] <= as_of]
        later = [ln for ln in own if dated(ln) and ln["day"] > as_of]
        undated += sum(1 for ln in counted if not dated(ln))
        ledger = opening.get((account, cur), (0, None))[0] + sum(ln["minor"] for ln in counted)
        side = "debit" if ledger > 0 else "credit" if ledger < 0 else "zero"
        compared = -ledger if stated > 0 and ledger < 0 else ledger
        difference = compared - stated
        shown = f"{f(abs(ledger), cur)} {side}" if ledger else f(0, cur)
        if difference == 0:
            why = (
                f"The schedule's {len(items)} item(s) total {f(stated, cur)}; the ledger balance at {as_of} is {shown}."
            )
        else:
            why = (
                f"The schedule's {len(items)} item(s) total {f(stated, cur)}; the ledger balance at {as_of} is "
                f"{shown}. The ledger is {f(abs(difference), cur)} {'over' if difference > 0 else 'under'} the schedule."
            )
        if later:
            why += (
                f" {len(later)} ledger line(s) dated after {as_of}, {f(sum(ln['minor'] for ln in later), cur, sign=True)}"
                " in all, are left out."
            )
        answers.append(
            {
                **base,
                "kind": "tied" if difference == 0 else "differs",
                "ledger_minor": ledger,
                "side": side,
                "difference_minor": difference,
                "ledger_lines": len(counted),
                "later_lines": len(later),
                "later_minor": sum(ln["minor"] for ln in later),
                "why": why,
            }
        )
    answers.sort(key=lambda a: (KINDS.index(a["kind"]), -abs(a["difference_minor"] or 0), str(a["account"])))
    return {
        "format": FORMAT,
        "as_of": as_of,
        "opening": opened,
        "counts": {k: sum(a["kind"] == k for a in answers) for k in KINDS},
        "undated_lines": undated,
        "answers": answers,
        "inputs": inputs or {},
    }


def csv_row(a: dict) -> dict:
    return {k: " ".join(a[k]) if isinstance(a[k], list) else a[k] for k in COLUMNS}


def summary(result: dict) -> str:
    c = result["counts"]
    head = (
        f"Schedule against the ledger at {result['as_of']}: {c['tied']} account(s) tie, {c['differs']} differ, "
        f"{c['not_in_ledger']} not in the ledger."
    )
    out = [head]
    out += [f"- {a['kind'].replace('_', ' ')}: {a['account']}: {a['why']}" for a in result["answers"]]
    if result["undated_lines"]:
        out.append(f"- {result['undated_lines']} ledger line(s) with no date are counted in the balances.")
    if result["opening"] is None:
        out.append("- No opening trial balance was given: the balances are the ledger's own lines from its first day.")
    return "\n".join(out)
