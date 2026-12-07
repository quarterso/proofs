# SPDX-License-Identifier: Apache-2.0
"""What would a reviewer ask about before the month closes? The trial balance read for the balances that should be
empty by close.

  suspense             money in an account meant to be emptied: uncategorized income or expense, Ask My Accountant,
                       Suspense. Every amount there is a transaction nobody has classified yet.
  undeposited          money received and not yet deposited (Undeposited Funds, Payments to deposit). A balance left
                       here is a customer payment the bank may never have seen, or one deposited and never matched.
  opening_balance      the account the software opens to balance a new company (Opening Balance Equity, Historical
                       Adjustment). It should be moved to the owners' equity accounts once setup is done; a balance
                       left here means setup was never finished.
  clear                every account above that is on the trial balance and at zero.

An account is one of these only by its exact name, compared without case, either as a whole or as the last part of a
sub-account (`Expenses:Uncategorized Expense`). The names are the ones QuickBooks Online and Xero give these accounts
in a new company; if yours are renamed, name them with --suspense, --undeposited or --opening NAME (each may repeat). Nothing is guessed from what an account
holds. A trial balance that has none of these accounts says so: it is not read as clear.

Amounts stay in minor units, on the side the trial balance gives. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

from quarter import money
from quarter.nickel import tie_out

FORMAT = "quarter-proofs-review/1"
KINDS = ("suspense", "undeposited", "opening_balance", "clear")
LOOK = ("suspense", "undeposited", "opening_balance")
# Default account names, as QuickBooks Online and Xero name them in a new company.
NAMES = {
    "suspense": (
        "uncategorized expense",
        "uncategorized income",
        "uncategorized asset",
        "ask my accountant",
        "suspense",
    ),
    "undeposited": ("undeposited funds", "payments to deposit"),
    "opening_balance": ("opening balance equity", "historical adjustment"),
}
WHY = {
    "suspense": "transactions nobody has classified yet; classify each and this goes to zero",
    "undeposited": "money received and not deposited, or deposited and never matched; match each to its deposit",
    "opening_balance": "setup left a balance here; move it to the owners' equity accounts",
}
COLUMNS = ("kind", "account", "currency", "as_of", "balance_minor", "side", "line", "why")


def _kind(account: str, names: dict) -> str | None:
    whole = str(account).casefold().strip()
    last = whole.rsplit(":", 1)[-1].strip()
    for kind, wanted in names.items():
        if whole in wanted or last in wanted:
            return kind
    return None


def check(tb_items: list, extra: dict | None = None, inputs: dict | None = None) -> dict:
    """One answer per account that should be empty by close. `extra` maps a kind to more account names to treat as it.
    Raises ValueError when the trial balance has no lines or stands at more than one day."""
    names = {k: tuple(v) + tuple(n.casefold().strip() for n in (extra or {}).get(k, ())) for k, v in NAMES.items()}
    lines, as_of = tie_out.balances(tb_items)
    f = money.fmt
    answers = []
    for (account, cur), (minor, where) in sorted(lines.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])):
        kind = _kind(account, names)
        if kind is None:
            continue
        side = "debit" if minor > 0 else "credit" if minor < 0 else "zero"
        if minor == 0:
            answers.append(_answer("clear", account, cur, as_of, 0, side, where, f"{account} is at zero on {as_of}."))
            continue
        why = f"{account} holds {f(abs(minor), cur)} {side} on {as_of}: {WHY[kind]}."
        answers.append(_answer(kind, account, cur, as_of, minor, side, where, why))
    answers.sort(key=lambda a: (KINDS.index(a["kind"]), -abs(a["balance_minor"]), str(a["account"])))
    return {
        "format": FORMAT,
        "as_of": as_of,
        "counts": {k: sum(a["kind"] == k for a in answers) for k in KINDS},
        "accounts_found": len(answers),
        "names": {k: list(v) for k, v in names.items()},
        "answers": answers,
        "inputs": inputs or {},
    }


def _answer(kind, account, cur, as_of, minor, side, where, why) -> dict:
    return {
        "kind": kind,
        "account": account,
        "currency": cur,
        "as_of": as_of,
        "balance_minor": minor,
        "side": side,
        "line": where,
        "why": why,
    }


def csv_row(a: dict) -> dict:
    return {k: a[k] for k in COLUMNS}


def summary(result: dict) -> str:
    c = result["counts"]
    if not result["accounts_found"]:
        listed = "; ".join(f"{k.replace('_', ' ')}: {', '.join(v)}" for k, v in result["names"].items())
        return (
            f"Review of the trial balance at {result['as_of']}: no suspense, undeposited or opening-balance account "
            f"found by the default names ({listed}). Not read as clear: if yours are renamed, name them with "
            "--suspense, --undeposited or --opening."
        )
    look = sum(c[k] for k in LOOK)
    head = (
        f"Review of the trial balance at {result['as_of']}: {look} account(s) to look at "
        f"({c['suspense']} suspense, {c['undeposited']} undeposited, {c['opening_balance']} opening balance), "
        f"{c['clear']} clear."
    )
    out = [head]
    out += [
        f"- {a['kind'].replace('_', ' ')}: {a['why']} ({a['line']})" for a in result["answers"] if a["kind"] in LOOK
    ]
    return "\n".join(out)
