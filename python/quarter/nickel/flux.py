# SPDX-License-Identifier: Apache-2.0
"""What changed in the books this month? Each account's net activity in one month against another (flux analysis).

  up        the account moved more this month than in the month it is compared with, past both thresholds.
  down      the account moved less, past both thresholds.
  new       activity this month and none in the other month, past the amount threshold.
  stopped   activity in the other month and none this month, past the amount threshold.
  flipped   the activity changed sign (a debit balance became a credit, or the other way), past the amount threshold,
            whatever the percent: +5,000 then -5,000 is the same size but a change of 10,000.
  steady    within the thresholds; listed so every account is accounted for.

The books are general ledger exports read by Quarter Ingest (kind books, type ledger_line). An account's activity in a
month is the sum of its signed lines dated in that month. Up and down compare the size of that activity, so more revenue
and more expense are both up. A change is flagged only when it is at least --min (in the currency's major units) and at
least --pct percent of the other month's size; a new, stopped or flipped account needs only --min. Every flagged account cites
the ledger entries behind it, largest first. Several exports can be given (one per month, say); a line in two of them
counts once. The month defaults to the latest in the ledger and the comparison to the calendar month before; a month
with no lines at all is refused, never read as zero. Amounts stay in minor units. Standard library only, Python 3.9 or
later.
"""

from __future__ import annotations

from decimal import Decimal

from quarter import money

FORMAT = "quarter-proofs-flux/1"
KINDS = ("flipped", "up", "down", "new", "stopped", "steady")
LOOK = ("flipped", "up", "down", "new", "stopped")
COLUMNS = (
    "kind",
    "account",
    "currency",
    "month",
    "amount_minor",
    "against",
    "prior_amount_minor",
    "change_minor",
    "change_pct",
    "count",
    "prior_count",
    "lines",
    "why",
)
CITED = 10  # entries cited per flagged account, largest first
MOVER_COLUMNS = (
    "rank",
    "account",
    "currency",
    "kind",
    "amount_minor",
    "prior_amount_minor",
    "change_minor",
    "share_bp",
    "lines",
    "prior_lines",
)
DRIVERS = 3  # entries cited per mover and month, largest first


def lines(items: list) -> list:
    """Every ledger line once. A line in two exports (same account, entry, day, amount and currency) counts once; a
    repeat inside one export stays, as many times as the export holding the most of it."""
    seen: dict = {}
    per_file: dict = {}
    out = []
    for n, i in enumerate(items):
        rec = i.get("record") or {}
        if rec.get("type") != "ledger_line":
            continue
        cur = (rec.get("currency") or "USD").upper()
        day = str(rec.get("day") or "")[:10]
        key = (rec.get("account"), rec.get("entry"), day, int(rec["amount_minor"]), cur)
        fkey = (i.get("file"), key)
        per_file[fkey] = per_file.get(fkey, 0) + 1
        if per_file[fkey] <= seen.get(key, 0):
            continue
        seen[key] = per_file[fkey]
        # Quarter Ingest marks a line "single" when it could not pair it (Xero Account Transactions): a real line of
        # its account, but not a complete entry. Its citation says so.
        single = rec.get("entry_basis") == "single"
        out.append(
            {
                "account": rec.get("account"),
                "currency": cur,
                "day": day,
                "month": day[:7],
                "minor": int(rec["amount_minor"]),
                "where": f"{i.get('file') or 'books'} entry {rec.get('entry') or n}"
                + (" (partner unknown)" if single else ""),
                "single": single,
                # Quarter Ingest's transaction type (Xero: "Receivable Payment"), or None.
                "type": rec.get("transaction_type"),
                "file": i.get("file") or "books",
                "line": i.get("line"),
                "entry": str(rec.get("entry") or n),
                # Who the line was with (Quarter Ingest 0.3.6 or later), or None.
                "party": rec.get("party"),
            }
        )
    return out


def months(items: list) -> list:
    return sorted({ln["month"] for ln in lines(items) if len(ln["month"]) == 7})


def prior_month(month: str) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    return f"{year - 1}-12" if mon == 1 else f"{year}-{mon - 1:02d}"


def check(
    items: list,
    month: str | None = None,
    against: str | None = None,
    pct: float = 10.0,
    min_major: Decimal = Decimal(500),
    inputs: dict | None = None,
    top: int = 5,
) -> dict:
    """One answer per account and currency with activity in either month. Raises ValueError for a month with no lines."""
    all_lines = lines(items)
    present = sorted({ln["month"] for ln in all_lines})
    if not present:
        raise ValueError("the books have no ledger lines")
    month = month or present[-1]
    against = against or prior_month(month)
    for m in (month, against):
        if m not in present:
            raise ValueError(
                f"the books have no lines in {m}; export that month too (the books have {', '.join(present)})"
            )

    groups: dict = {}
    for ln in all_lines:
        if ln["month"] in (month, against):
            g = groups.setdefault((ln["account"], ln["currency"]), {month: [], against: []})
            g[ln["month"]].append(ln)

    answers = []
    drivers: dict = {}
    for (account, cur), g in groups.items():
        now_lines, before_lines = g[month], g[against]
        now = sum(x["minor"] for x in now_lines)
        before = sum(x["minor"] for x in before_lines)
        size = abs(now) - abs(before)
        change = now - before
        change_pct = round(size / abs(before) * 100, 1) if before else None
        floor = money.to_minor(min_major, cur)
        if before == 0 and now != 0:
            kind = "new" if abs(change) >= floor else "steady"
        elif now == 0 and before != 0:
            kind = "stopped" if abs(change) >= floor else "steady"
        elif (now > 0) != (before > 0):
            kind = "flipped" if abs(change) >= floor else "steady"
        elif abs(change) >= floor and change_pct is not None and abs(change_pct) >= pct and size != 0:
            kind = "up" if size > 0 else "down"
        else:
            kind = "steady"
        cited = sorted(now_lines or before_lines, key=lambda x: (-abs(x["minor"]), x["day"], x["where"]))
        drivers[(account, cur)] = (now_lines, before_lines)
        answers.append(
            {
                "kind": kind,
                "account": account,
                "currency": cur,
                "month": month,
                "amount_minor": now,
                "against": against,
                "prior_amount_minor": before,
                "change_minor": change,
                "change_pct": change_pct,
                "count": len(now_lines),
                "prior_count": len(before_lines),
                "lines": [x["where"] for x in cited[:CITED]] if kind in LOOK else [],
                "why": _why(kind, account, cur, month, against, now, before, change_pct, cited, g),
            }
        )
    answers.sort(key=lambda a: (KINDS.index(a["kind"]), -abs(a["change_minor"]), str(a["account"]), a["currency"]))
    return {
        "format": FORMAT,
        "month": month,
        "against": against,
        "pct": pct,
        "min": str(min_major),
        "months": present,
        "counts": {k: sum(a["kind"] == k for a in answers) for k in KINDS},
        "answers": answers,
        "movers": movers(answers, drivers, top),
        "inputs": inputs or {},
    }


def movers(answers: list, drivers: dict, top: int) -> list:
    """The accounts that moved most, whatever the thresholds: ranked by the size of the change, then by name. Each has
    its share of all movement in its currency, in basis points rounded down, and the largest entries of each month."""
    total: dict = {}
    for a in answers:
        total[a["currency"]] = total.get(a["currency"], 0) + abs(a["change_minor"])
    ranked = sorted(
        (a for a in answers if a["change_minor"]),
        key=lambda a: (-abs(a["change_minor"]), str(a["account"]), a["currency"]),
    )
    out = []
    for rank, a in enumerate(ranked[: max(top, 0)], 1):
        now_lines, before_lines = drivers[(a["account"], a["currency"])]

        def largest(rows: list) -> list:
            rows = sorted(rows, key=lambda x: (-abs(x["minor"]), x["day"], x["where"]))
            return [{"where": x["where"], "day": x["day"], "amount_minor": x["minor"]} for x in rows[:DRIVERS]]

        out.append(
            {
                "rank": rank,
                "account": a["account"],
                "currency": a["currency"],
                "kind": a["kind"],
                "amount_minor": a["amount_minor"],
                "prior_amount_minor": a["prior_amount_minor"],
                "change_minor": a["change_minor"],
                "share_bp": abs(a["change_minor"]) * 10000 // total[a["currency"]],
                "lines": largest(now_lines),
                "prior_lines": largest(before_lines),
            }
        )
    return out


def mover_row(m: dict) -> dict:
    row = {k: m[k] for k in MOVER_COLUMNS}
    for key in ("lines", "prior_lines"):
        row[key] = "; ".join(f"{x['where']} {x['amount_minor']} on {x['day']}" for x in m[key])
    return row


def _why(kind, account, cur, month, against, now, before, change_pct, cited, g=None) -> str:
    f = money.fmt

    def none(m: str) -> str:
        # A month whose lines cancel out is not a month with nothing in it: say how many lines net to zero.
        n = len((g or {}).get(m, []))
        return f"{f(0, cur)} net in {m} ({n} line(s) that cancel out)" if n else f"nothing in {m}"

    if kind == "new":
        head = f"{account}: {f(now, cur)} in {month}, {none(against)}"
    elif kind == "stopped":
        head = f"{account}: {none(month)}, {f(before, cur)} in {against}"
    elif kind == "flipped":
        head = (
            f"{account}: {f(now, cur, sign=True)} in {month} against {f(before, cur, sign=True)} in {against}, "
            f"the activity changed sign, a change of {f(now - before, cur, sign=True)}"
        )
    else:
        rel = f" ({change_pct:+.1f}% in size)" if change_pct is not None else ""
        head = f"{account}: {f(now, cur)} in {month} against {f(before, cur)} in {against}, a change of {f(now - before, cur, sign=True)}{rel}"
    if kind not in LOOK or not cited:
        return head
    top = "; ".join(f"{x['where']} {f(x['minor'], cur, sign=True)} on {x['day']}" for x in cited[:3])
    return f"{head}. Largest: {top}"


def csv_row(a: dict) -> dict:
    row = {k: a[k] for k in COLUMNS}
    row["lines"] = "; ".join(a["lines"])
    return row


def summary(result: dict) -> str:
    c = result["counts"]
    flagged = sum(c[k] for k in LOOK)
    head = (
        f"{result['month']} against {result['against']}: {flagged} account(s) changed past {result['pct']:g}% and "
        f"{result['min']}, {c['steady']} steady."
    )
    out = [head]
    for a in result["answers"]:
        if a["kind"] in LOOK:
            out.append(f"- {a['kind']}: {a['why']}")
    if result.get("movers"):
        out.append("Top movers:")
        for m in result["movers"]:
            out.append(
                f"{m['rank']}. {m['account']}: {money.fmt(m['change_minor'], m['currency'], sign=True)}, "
                f"{m['share_bp'] / 100:.1f}% of all movement"
            )
    return "\n".join(out)
