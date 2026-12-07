# SPDX-License-Identifier: Apache-2.0
"""Journal entries for your books, from payouts that are proved gross to net.

One entry per payout that ties (gross_to_net status `ties`): the payout's net to the bank account, and each bucket of
its itemized rows to its own account, so the entry balances by construction:

  bank         the payout, a debit (a negative payout, money taken back, is a credit)
  charges      a credit (sales)
  refunds      a debit
  disputes     a debit when money was taken, a credit when a dispute was won back
  fees         a debit (the processor's fees)
  other        a debit or a credit, by its sign (balance adjustments)

A payout that is `off` or `not_proved` gets no entry: it is listed with gross to net's reason, never forced to balance.
Rows that name a payout the payouts report does not hold, and rows that name no payout at all, get no entry either:
both are listed with their lines and make the command ask for a look, since money in the report is not in the journal.
Account names default to plain ones and are yours to rename (`--account fees="Merchant fees"`). Amounts are written in
major units with the currency's own exponent, debit and credit apart, ready to import; each entry names the payout and
the report lines it rests on. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

from quarter import money
from quarter.nickel import gross_to_net as gtn

FORMAT = "quarter-proofs-journal/1"
ACCOUNTS = {
    "bank": "Bank",
    "charges": "Sales",
    "refunds": "Refunds",
    "disputes": "Disputes",
    "fees": "Payment processor fees",
    "other": "Processor adjustments",
}
COLUMNS = ("entry", "date", "account", "debit", "credit", "currency", "memo")
ANSWER_COLUMNS = ("payout_id", "status", "date", "currency", "net_minor", "journal_lines", "report_lines", "why")


def _major(minor: int, currency: str) -> str:
    return f"{money.to_major(minor, currency):.{money.exponent(currency)}f}"


def _line(entry: str, day: str, account: str, signed: int, currency: str, memo: str) -> dict:
    """A journal line. signed > 0 is a credit, < 0 a debit (a bucket's sign as it adds to the payout)."""
    return {
        "entry": entry,
        "date": day,
        "account": account,
        "debit": _major(-signed, currency) if signed < 0 else "",
        "credit": _major(signed, currency) if signed > 0 else "",
        "currency": currency,
        "memo": memo,
    }


def build(gtn_result: dict, payout_days: dict, accounts: dict | None = None) -> dict:
    """Entries for the payouts that tie; an answer for every payout. payout_days maps a payout id to its date."""
    names = {**ACCOUNTS, **(accounts or {})}
    lines: list = []
    answers: list = []
    for a in gtn_result["answers"]:
        pid, status = a.get("payout_id"), a.get("status")
        if status not in gtn.STATUSES:
            continue  # rows that name no payout: listed by gross to net, never journaled
        day = str(payout_days.get(pid) or "")
        currency = a["currency"]
        report_lines = "; ".join(gtn_result.get("lines", {}).get(pid, []))
        if status != "ties" or not day:
            why = gtn_result.get("whys", {}).get(pid, status) if status != "ties" else "no payout date to post it on"
            answers.append(
                {
                    "payout_id": pid,
                    "status": "not_journaled",
                    "date": day,
                    "currency": currency,
                    "net_minor": a.get("payout_minor"),
                    "journal_lines": 0,
                    "report_lines": report_lines,
                    "why": why,
                }
            )
            continue
        entry = f"payout-{pid}"
        memo = f"payout {pid}"
        # The bank line is the payout itself: money in is a debit, so it carries the opposite sign of a bucket.
        entry_lines = [_line(entry, day, names["bank"], -a["payout_minor"], currency, memo)]
        for bucket in ("charges", "refunds", "disputes", "fees", "other"):
            v = a.get(f"{bucket}_minor") or 0
            if v:
                entry_lines.append(_line(entry, day, names[bucket], v, currency, memo))
        debit = sum(money.to_minor(x["debit"], currency) for x in entry_lines if x["debit"])
        credit = sum(money.to_minor(x["credit"], currency) for x in entry_lines if x["credit"])
        if debit != credit:  # cannot happen when the payout ties; refuse rather than write an unbalanced entry
            raise ValueError(f"{entry}: debits {debit} and credits {credit} do not balance")
        lines += entry_lines
        answers.append(
            {
                "payout_id": pid,
                "status": "journaled",
                "date": day,
                "currency": currency,
                "net_minor": a["payout_minor"],
                "journal_lines": len(entry_lines),
                "report_lines": report_lines,
                "why": f"{len(entry_lines)} lines, {money.fmt(debit, currency)} each side",
            }
        )
    answers.sort(key=lambda x: (x["status"] != "not_journaled", x["date"], str(x["payout_id"])))
    counts = {k: sum(1 for x in answers if x["status"] == k) for k in ("journaled", "not_journaled")}
    return {
        "format": FORMAT,
        "accounts": names,
        "counts": counts,
        "answers": answers,
        "lines": lines,
        # Money in the report that no entry holds: rows of a payout the payouts report lacks, and rows of no payout.
        "rows_without_payout": gtn_result.get("rows_without_payout", []),
        "rows_citing_no_payout": gtn_result.get("rows_citing_no_payout", {"rows": 0, "lines": []}),
    }


def summary(result: dict) -> str:
    c = result["counts"]
    head = f"{c['journaled']} payout(s) journaled, {c['not_journaled']} not journaled."
    missing = len(result.get("rows_without_payout", []))
    loose = result.get("rows_citing_no_payout", {"rows": 0, "lines": []})
    if missing or loose["rows"]:
        head = (
            head[:-1]
            + "; not in the journal either: "
            + ", ".join(
                x
                for x in (
                    f"{missing} payout(s) the payouts report does not hold" if missing else "",
                    f"{loose['rows']} row(s) that name no payout" if loose["rows"] else "",
                )
                if x
            )
            + "."
        )
    out = [head]
    for a in result["answers"]:
        if a["status"] == "not_journaled":
            out.append(f"- {a['payout_id']}: not journaled: {a['why']}")
    for w in result.get("rows_without_payout", []):
        out.append(
            f"- {w['payout_id']}: not journaled: {w['rows']} row(s) of {money.fmt(w['rows_net_minor'], w['currency'])} "
            f"name this payout, which the payouts report does not hold ({', '.join(w['lines'])})"
        )
    if loose["rows"]:
        out.append(f"- {loose['rows']} row(s) name no payout, so no entry holds them ({', '.join(loose['lines'])})")
    return "\n".join(out)
