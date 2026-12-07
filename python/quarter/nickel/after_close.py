# SPDX-License-Identifier: Apache-2.0
"""Did a closed month change after you closed it? Two trial balances at the same day: the one you closed on, and one
exported later. Every account whose balance moved between them, and by how much.

  changed   on both, at a different balance.
  new       on the later one only, at a balance other than zero.
  gone      on the closed one only, at a balance other than zero. A renamed account shows as one gone and one new.
  same      at the same balance on both (an account missing from one side counts as zero there).

The first file is the one you closed on and the second the later one; nothing in a trial balance says when it was
exported, so the order is yours. Both must stand at the same day, and two copies of one file are refused. Both
must be run on the same basis (accrual or cash) with the same report settings: an accrual trial balance against a
cash one moves nearly every account, and the trial balance lines Quarter Ingest reads do not carry the basis. Each answer
cites the line on each trial balance. Amounts stay in minor units, debits positive and credits negative, as the trial
balance gives them. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

from quarter import money
from quarter.nickel import tie_out

FORMAT = "quarter-proofs-after-close/1"
KINDS = ("changed", "new", "gone", "same")
MOVED = ("changed", "new", "gone")
SAME_BASIS = "Both trial balances must be run on the same basis (accrual or cash) and with the same report settings."
COLUMNS = (
    "kind",
    "account",
    "currency",
    "as_of",
    "closed_minor",
    "now_minor",
    "change_minor",
    "closed_line",
    "now_line",
    "why",
)


def _side(minor: int, cur: str) -> str:
    if minor == 0:
        return "zero"
    return f"{money.fmt(abs(minor), cur)} {'debit' if minor > 0 else 'credit'}"


def check(closed_items: list, now_items: list, inputs: dict | None = None) -> dict:
    """One answer per account on either trial balance. Raises ValueError when either has no lines, stands at more than
    one day, or when the two stand at different days."""
    closed, day = tie_out.balances(closed_items)
    now, now_day = tie_out.balances(now_items)
    if day != now_day:
        raise ValueError(
            f"the two trial balances stand at different days ({day} and {now_day}); "
            "export the later one at the day you closed"
        )
    answers = []
    for account, cur in sorted(set(closed) | set(now), key=lambda k: (str(k[0]), k[1])):
        before, b_line = closed.get((account, cur), (0, ""))
        after, a_line = now.get((account, cur), (0, ""))
        change = after - before
        if change == 0:
            kind = "same"
            why = f"{account} stands at {_side(after, cur)} on both."
        elif b_line and a_line:
            kind = "changed"
            why = (
                f"{account} was {_side(before, cur)} when closed and is {_side(after, cur)} now: a net change of "
                f"{money.fmt(abs(change), cur)} {'debit' if change > 0 else 'credit'} since close."
            )
        elif a_line:
            kind = "new"
            why = f"{account} is not on the closed trial balance and is {_side(after, cur)} now."
        else:
            kind = "gone"
            why = (
                f"{account} was {_side(before, cur)} when closed and is not on the later trial balance: "
                "renamed, merged, or its lines moved."
            )
        answers.append(
            {
                "kind": kind,
                "account": account,
                "currency": cur,
                "as_of": day,
                "closed_minor": before,
                "now_minor": after,
                "change_minor": change,
                "closed_line": b_line,
                "now_line": a_line,
                "why": why,
            }
        )
    answers.sort(key=lambda a: (KINDS.index(a["kind"]), -abs(a["change_minor"]), str(a["account"])))
    return {
        "format": FORMAT,
        "as_of": day,
        "counts": {k: sum(a["kind"] == k for a in answers) for k in KINDS},
        "said": tie_out._said("closed trial balance", tie_out.findings(closed_items))
        + tie_out._said("later trial balance", tie_out.findings(now_items)),
        "answers": answers,
        "inputs": inputs or {},
    }


def csv_row(a: dict) -> dict:
    return {k: a[k] for k in COLUMNS}


def summary(result: dict) -> str:
    c = result["counts"]
    n = sum(c[k] for k in MOVED)
    if not n:
        head = (
            f"After close, trial balance at {result['as_of']}: no account moved. "
            f"All {c['same']} stand as they were closed."
        )
    else:
        head = (
            f"After close, trial balance at {result['as_of']}: {n} account(s) moved ({c['changed']} changed, "
            f"{c['new']} new, {c['gone']} gone), {c['same']} the same."
        )
    out = [head, *result["said"]]
    if n:
        out.append(SAME_BASIS)
    for a in result["answers"]:
        if a["kind"] in MOVED:
            cite = "; ".join(x for x in (a["closed_line"], a["now_line"]) if x)
            out.append(f"- {a['kind']}: {a['why']} ({cite})")
    return "\n".join(out)
