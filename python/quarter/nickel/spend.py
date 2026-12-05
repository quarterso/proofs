# SPDX-License-Identifier: Apache-2.0
"""Where did the money go this month? Spend by category, from bank and card statements and a rules file you own.

  category   money out in one month whose line matches a [[rule]] in your rules file, totalled, with every line it
             rests on, the share of the month's money out, and the same category in the month before.
  unmatched  money out that matches no rule. Listed line by line and never guessed: add a rule and run it again.
  money_in   money in (pay, refunds), totalled apart, so categories are spending only.

The rules file uses the same small format as fees.toml: [[rule]] tables with a `name` (the category) and `contains`
phrases, matched case-insensitively against the line's raw description and its normalised payee. The first rule that
matches wins, so put specific rules first. There is no model and no default list of categories: a category exists
only because a rule names it. Overlapping statements are counted once (recurring.dedupe). Amounts stay in minor
units; each currency is totalled apart. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

from quarter import money
from quarter.nickel import recurring

FORMAT = "quarter-proofs-spend/1"
KINDS = ("category", "unmatched", "money_in")
COLUMNS = (
    "kind",
    "category",
    "month",
    "currency",
    "amount_minor",
    "count",
    "share",
    "prior_amount_minor",
    "change_minor",
    "lines",
    "why",
)


def _month(day) -> str:
    return day.strftime("%Y-%m")


def _prior(month: str) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    return f"{year - 1}-12" if mon == 1 else f"{year}-{mon - 1:02d}"


def _rule(txn, rules: list):
    hay = f"{txn.raw} {txn.payee}".lower()
    for rule in rules:
        if any(phrase in hay for phrase in rule["contains"]):
            return rule["name"]
    return None


def check(records: list, rules: str | None = None, month: str | None = None, inputs: dict | None = None) -> dict:
    """Spend by category for one month (default: the latest month in the files), against the month before."""
    rule_list = recurring.load_fees(rules) if rules else []
    txns, merged = recurring.dedupe(records)
    txns.sort(key=lambda t: (t.day, t.where))
    months = sorted({_month(t.day) for t in txns})
    month = month or (months[-1] if months else None)
    prior = _prior(month) if month else None

    # (kind, category, currency) -> {month: [txns]}
    groups: dict = {}
    for t in txns:
        m = _month(t.day)
        if m not in (month, prior):
            continue
        if t.minor > 0:
            key = ("money_in", "money in", t.currency)
        else:
            name = _rule(t, rule_list)
            key = ("category", name, t.currency) if name else ("unmatched", "unmatched", t.currency)
        groups.setdefault(key, {}).setdefault(m, []).append(t)

    out_total: dict = {}
    for (kind, _, currency), by_month in groups.items():
        if kind != "money_in":
            out_total[currency] = out_total.get(currency, 0) + sum(-t.minor for t in by_month.get(month, []))

    answers: list = []
    for (kind, category, currency), by_month in groups.items():
        now = by_month.get(month, [])
        if not now:
            continue
        amount = sum(abs(t.minor) for t in now)
        before = sum(abs(t.minor) for t in by_month.get(prior, []))
        share = round(amount / out_total[currency], 4) if kind != "money_in" and out_total.get(currency) else None
        if kind == "unmatched":
            why = (
                f"{len(now)} line(s) of money out match no rule, {money.fmt(amount, currency)} in all; "
                "add a rule naming them and run it again"
            )
        elif kind == "money_in":
            why = f"{money.fmt(amount, currency)} came in, in {len(now)} line(s); kept apart from spending"
        else:
            why = f"{category}: {money.fmt(amount, currency)} in {len(now)} line(s)"
            if prior and by_month.get(prior):
                why += f", against {money.fmt(before, currency)} in {prior}"
        answers.append(
            {
                "kind": kind,
                "category": category,
                "month": month,
                "currency": currency,
                "amount_minor": amount,
                "count": len(now),
                "share": share,
                "prior_amount_minor": before if by_month.get(prior) else None,
                "change_minor": amount - before if by_month.get(prior) else None,
                "lines": [t.where for t in now],
                "why": why,
            }
        )
    order = {k: i for i, k in enumerate(KINDS)}
    answers.sort(key=lambda a: (order[a["kind"]], a["currency"], -a["amount_minor"], a["category"]))
    return {
        "format": FORMAT,
        "month": month,
        "prior_month": prior,
        "rules": [r["name"] for r in rule_list],
        "merged": len(merged),
        "merged_lines": sorted(merged),
        "answers": answers,
        "out_total": out_total,
        "unmatched_lines": sum(a["count"] for a in answers if a["kind"] == "unmatched"),
        "inputs": inputs or {},
    }


def csv_row(a: dict) -> dict:
    return {**a, "lines": "; ".join(a["lines"])}


def summary(result: dict) -> str:
    if not result["month"]:
        return "No transactions in these files."
    totals = ", ".join(f"{money.fmt(v, c)}" for c, v in sorted(result["out_total"].items())) or "nothing"
    cats = sum(1 for a in result["answers"] if a["kind"] == "category")
    head = f"Spending in {result['month']}: {totals} out, in {cats} categor{'y' if cats == 1 else 'ies'}."
    if not result["rules"]:
        head += " No rules file was given, so nothing is grouped: pass --rules FILE."
    if result["unmatched_lines"]:
        head += f" {result['unmatched_lines']} line(s) match no rule and are listed, not guessed."
    if result["merged"]:
        head += f" {result['merged']} overlapping line(s) merged."
    lines = [head]
    for a in result["answers"]:
        lines.append(f"- {a['kind']}: {a['why']}")
    return "\n".join(lines)
