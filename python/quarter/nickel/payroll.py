# SPDX-License-Identifier: Apache-2.0
"""Does the payroll register tie to the ledger? Gross pay, each tax and net pay, each on its own.

  differs         the register's total for a component is not what the ledger posted to its account in the period.
  not_separable   two components are mapped to one account on one side, so the ledger cannot say which is which. They
                  are shown together and never tied: one over and the other under by the same amount would hide.
  not_mapped      the register has a component the map gives no account for. Never assumed to tie.
  not_in_ledger   the map names an account the ledger has no line for. Never read as zero.
  tied_on_side    the register's total is what the ledger posted to the component's side, and the account also has
                  lines on the other side in the period. Not a tie: wages posted and then reversed in full would
                  look the same. Both totals are shown.
  tied            the register's total is what the ledger posted, to the cent, with nothing on the other side (or
                  only payments the map says to expect, in a liability account).

Three files. The books are general ledger exports read by Quarter Ingest (kind books, type ledger_line). The register
is a CSV you keep or export from your payroll service: one row per pay run, with a `pay_date` column, optionally a
`period_end` column, and one column per component (gross, employee_taxes, employer_taxes, net, and any others). The
map is a CSV you write once: `component,account,side`, saying which ledger account each component posts to and on
which side (debit or credit). Nothing here guesses an account or a side. A liability is paid down in the normal run
of things, so the map may add `other_side` = `payments` on a credit component: debits to that account are then
expected, still shown, and no longer stop the tie. An expense (debit) component can never have that waiver.

A component ties to the lines on ITS side of its account in the period: the debits for a debit component, the credits
for a credit one. Lines on the other side (a tax payment out of a liability account, a reversal in an expense
account) are counted and shown beside it and never netted in: a total that ties only after netting is not a tie. And
a total that ties while something sits on the other side is `tied_on_side`, not `tied`. So employee withholding and
employer taxes tie as two answers, each to its own account.

Every amount in the register must be written, with no more decimals than its currency has: a blank is not a zero
(write 0), and 1000.004 is not 1000.00. Either is refused with its row and column.

A pay run belongs to the period by one date, the pay date unless you say --by period_end. Runs whose date falls
outside --from and --to are left out and counted; a run with no such date is refused. Ledger lines are placed by their
own date; a line with no full date cannot be placed in a period, so an account holding one on the component's side is
never tied and says so. Amounts stay in minor units. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

from quarter import money
from quarter.nickel import flux

FORMAT = "quarter-proofs-payroll/1"
KINDS = ("differs", "not_separable", "not_mapped", "not_in_ledger", "tied_on_side", "tied")
WAIVERS = ("payments",)
SIDES = ("debit", "credit")
BY = ("pay_date", "period_end")
COLUMNS = (
    "kind",
    "component",
    "account",
    "side",
    "currency",
    "register_minor",
    "ledger_minor",
    "difference_minor",
    "runs",
    "ledger_lines",
    "other_side_lines",
    "other_side_minor",
    "undated_lines",
    "register_rows",
    "why",
)
CITED = 25  # ledger lines cited for an answer that is not tied


def check(
    books_items: list,
    runs: list,
    mapping: list,
    start: str,
    end: str,
    by: str = "pay_date",
    register_name: str = "register.csv",
    inputs: dict | None = None,
) -> dict:
    """One answer per component (or per group of components that share an account and side).

    `runs` are {"line", "pay_date", "period_end" (or None), "amounts": {component: Decimal major units}}.
    `mapping` is {"component", "account", "side"} rows. Raises ValueError when the books hold no ledger lines, the
    register has no run in the period, a run lacks the deciding date, or the map is not usable."""
    if by not in BY:
        raise ValueError("--by must be pay_date or period_end")
    if start > end:
        raise ValueError(f"the period starts ({start}) after it ends ({end})")
    lines = flux.lines(books_items)
    if not lines:
        raise ValueError("the books have no ledger lines")
    target: dict = {}
    waived: set = set()
    for m in mapping:
        if m["side"] not in SIDES:
            raise ValueError(f"the map gives {m['component']} no side; write debit or credit")
        if m["component"] in target:
            raise ValueError(f"the map names {m['component']} twice; a component posts to one account")
        waiver = m.get("other_side") or None
        if waiver is not None and (waiver not in WAIVERS or m["side"] != "credit"):
            raise ValueError(
                f"the map's other_side for {m['component']} must be blank, or `payments` on a credit component; an "
                "expense is never waived"
            )
        target[m["component"]] = (m["account"], m["side"])
        if waiver:
            waived.add(m["component"])
    inside, outside = [], []
    for r in runs:
        day = r.get(by)
        if not day or len(day) != 10:
            raise ValueError(
                f"{register_name} line {r['line']}: no {by} for this run, so it cannot be placed in a period"
            )
        (inside if start <= day <= end else outside).append(r)
    if not inside:
        raise ValueError(f"the register has no pay run with a {by} from {start} to {end}")
    components = list(dict.fromkeys(c for r in runs for c in r["amounts"]))
    unknown = sorted(set(target) - set(components))
    if unknown:
        raise ValueError(f"the map names {unknown[0]}, which is not a column of the register")

    by_account: dict = {}
    for ln in lines:
        by_account.setdefault(ln["account"], []).append(ln)
    groups: dict = {}
    for c in components:
        groups.setdefault(target.get(c), []).append(c)

    def minor(r: dict, c: str, cur: str) -> int:
        value = r["amounts"].get(c)
        if value is None:
            raise ValueError(f"{register_name} line {r['line']}: no {c} amount; a blank is not a zero, write 0")
        places = money.exponent(cur)
        if value != round(value, places):
            raise ValueError(
                f"{register_name} line {r['line']}: the {c} amount {value} has more than {places} decimal(s), "
                f"which {cur} does not have"
            )
        return money.to_minor(value, cur)

    f = money.fmt
    answers = []
    for where, names in groups.items():
        rows = [f"{register_name}:{r['line']}" for r in inside]
        if where is None:
            for c in names:
                total = sum(minor(r, c, "USD") for r in inside)
                why = f"The map gives no account for {c}. A component with no account is never assumed to tie."
                answers.append(_answer("not_mapped", c, None, None, "USD", total, None, len(inside), rows, why))
            continue
        account, side = where
        own = by_account.get(account, [])
        currencies = sorted({ln["currency"] for ln in own})
        cur = currencies[0] if len(currencies) == 1 else "USD"
        stated = sum(minor(r, c, cur) for r in inside for c in names)
        label = " + ".join(names)
        if len(currencies) != 1:
            why = (
                f"The ledger has no line for an account named {account}. A missing account is not a zero."
                if not own
                else f"The ledger has lines in {', '.join(currencies)} for {account}; a register ties one currency."
            )
            answers.append(_answer("not_in_ledger", label, account, side, cur, stated, None, len(inside), rows, why))
            continue
        sign = 1 if side == "debit" else -1
        dated = [ln for ln in own if len(ln["day"]) == 10 and start <= ln["day"] <= end]
        mine = [ln for ln in dated if ln["minor"] * sign > 0]
        other = [ln for ln in dated if ln["minor"] * sign < 0]
        loose = [ln for ln in own if len(ln["day"]) != 10 and ln["minor"] * sign > 0]
        posted = sum(ln["minor"] for ln in mine) * sign
        difference = posted - stated
        why = (
            f"The register's {len(inside)} run(s) total {f(stated, cur)} for {label}; the ledger posted "
            f"{f(posted, cur)} to the {side} side of {account} from {start} to {end}."
        )
        if len(names) > 1:
            kind = "not_separable"
            why += " One account on one side holds them all, so the ledger cannot tie each on its own."
        elif difference or loose:
            kind = "differs"
        elif other and names[0] not in waived:
            kind = "tied_on_side"
        else:
            kind = "tied"
        if difference:
            why += f" The ledger is {f(abs(difference), cur)} {'over' if difference > 0 else 'under'} the register."
        if loose:
            why += (
                f" {len(loose)} {side} line(s) of {f(abs(sum(ln['minor'] for ln in loose)), cur)} in the account have "
                "no date and cannot be placed in a period."
            )
        if other:
            why += (
                f" {len(other)} line(s) on the other side, {f(abs(sum(ln['minor'] for ln in other)), cur)} in all, "
                "are shown apart and not netted in."
            )
            if kind == "tied_on_side":
                why += " With lines on the other side this is not a tie: a posting reversed in full looks the same."
            elif kind == "tied":
                why += " The map says payments out of this account are expected."
        a = _answer(kind, label, account, side, cur, stated, posted, len(inside), rows, why)
        cited = sorted(mine, key=lambda ln: (-abs(ln["minor"]), ln["day"], ln["file"], ln["line"] or 0))
        a.update(
            difference_minor=difference,
            ledger_lines=len(mine),
            other_side_lines=len(other),
            other_side_minor=abs(sum(ln["minor"] for ln in other)),
            undated_lines=len(loose),
            cited_lines=[] if kind == "tied" else [_cite(ln) for ln in cited[:CITED]],
        )
        answers.append(a)
    answers.sort(key=lambda a: (KINDS.index(a["kind"]), -abs(a["difference_minor"] or 0), a["component"]))
    return {
        "format": FORMAT,
        "from": start,
        "to": end,
        "by": by,
        "runs": len(inside),
        "runs_outside": [{"line": r["line"], by: r[by]} for r in outside],
        "counts": {k: sum(a["kind"] == k for a in answers) for k in KINDS},
        "answers": answers,
        "inputs": inputs or {},
    }


def _cite(ln: dict) -> str:
    return f"{ln['file']}:{ln['line']}" if ln["line"] is not None else ln["where"]


def _answer(kind, component, account, side, cur, stated, posted, runs, rows, why) -> dict:
    return {
        "kind": kind,
        "component": component,
        "account": account,
        "side": side,
        "currency": cur,
        "register_minor": stated,
        "ledger_minor": posted,
        "difference_minor": None,
        "runs": runs,
        "ledger_lines": 0,
        "other_side_lines": 0,
        "other_side_minor": 0,
        "undated_lines": 0,
        "register_rows": rows,
        "cited_lines": [],
        "why": why,
    }


def csv_row(a: dict) -> dict:
    return {k: " ".join(a[k]) if isinstance(a[k], list) else a[k] for k in COLUMNS}


def summary(result: dict) -> str:
    c = result["counts"]
    head = (
        f"Payroll register against the ledger, {result['from']} to {result['to']} by {result['by'].replace('_', ' ')}: "
        f"{result['runs']} run(s); {c['tied']} component(s) tie, {c['tied_on_side']} tie on one side only, "
        f"{c['differs']} differ, {c['not_separable']} not separable, {c['not_mapped']} not mapped, "
        f"{c['not_in_ledger']} not in the ledger."
    )
    out = [head]
    out += [f"- {a['kind'].replace('_', ' ')}: {a['component']}: {a['why']}" for a in result["answers"]]
    if result["runs_outside"]:
        out.append(
            f"- {len(result['runs_outside'])} pay run(s) with a {result['by'].replace('_', ' ')} outside the period "
            "were left out."
        )
    return "\n".join(out)
