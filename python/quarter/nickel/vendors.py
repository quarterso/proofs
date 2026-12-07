# SPDX-License-Identifier: Apache-2.0
"""Which vendors were paid at or over a threshold in one calendar year, and which of them have no W-9 on your list?

  no_w9      paid at or over the threshold and not on the W-9 list you gave. Listed first.
  over       paid at or over the threshold (and on the W-9 list, when one was given).
  mixed_currency  paid in more than one currency. The threshold is in US dollars and nothing here converts, so 400.00
             USD and 300.00 in another currency is never read as under; each currency's total is shown. A US dollar
             total at or over the threshold on its own is still over.
  undated    under the threshold on its dated payments, with payments that have no date and could bring it over.
             Never read as under: a payment with no date cannot be placed in a year, so the vendor is not proved under.
  under      paid less than the threshold, counting every payment to the vendor that has no date as well.
  unproved   under the threshold on its counted payments, with lines of a paying type whose partner is unknown left
             out. Never read as under: those lines may be payments, so the vendor is not proved under. Their amount
             and rows are shown (partner unknown).
  card_only  every payment to the vendor went by card or through a payment processor, so none is counted.

The books are general ledger exports read by Quarter Ingest 0.3.6 or later (kind books, type ledger_line), where each
line names who it was with (`party`) and its transaction type. A payment is an entry of a paying type (PAYING) with a
name on it, dated in the year; its amount is the entry's debit total. Bills, invoices and journal entries are not
payments: a bill counts when it is paid. This is the cash view the forms use.

Card and processor payments are left out of the total and listed beside it, each with its row. The IRS Instructions
for Forms 1099-MISC and 1099-NEC say payments made by credit card, debit card or through a third-party network are
reported by the payment settlement entity on Form 1099-K, not by the payer. An entry is a card payment when its type
says so (Credit Card Expense) or when it credits an account you name with --card-account or one named like a credit
card. A debit card payment out of a bank account looks like any other bank payment in a ledger, so it is counted
unless you name its account.

A line Quarter Ingest marks "single" (its partner is unknown, as in Xero Account Transactions) is half an entry at most,
so its debits are not a payment: one of a paying type is never counted, and each is listed with its row
(`single_lines`). A vendor such lines name is never `under` while they are left out: it is `unproved`, unless its
counted payments are already at or over the threshold.

A payment that names no one cannot be added to any vendor's total. It is never dropped: each one dated in the year (or
with no date) is listed with its row and amount, and the command asks for a look until the books name the payee.

The threshold is yours to give, in major units: it changed by law and is not baked in here. This check prepares the
list; it does not decide what is reportable. The ledger does not say whether a vendor is a corporation or whether a
payment was for services, rent or goods, and vendor refunds are not netted. Amounts stay in minor units. Standard
library only, Python 3.9 or later.
"""

from __future__ import annotations

import re
from decimal import Decimal

from quarter import money
from quarter.nickel import flux

FORMAT = "quarter-proofs-1099/1"
KINDS = ("no_w9", "over", "mixed_currency", "undated", "unproved", "under", "card_only")
COLUMNS = (
    "kind",
    "vendor",
    "currency",
    "year",
    "paid_minor",
    "payments",
    "threshold_minor",
    "excluded_minor",
    "excluded_payments",
    "w9",
    "lines",
    "excluded_lines",
    "undated_payments",
    "undated_minor",
    "undated_lines",
    "single_minor",
    "single_lines",
    "why",
)
# Transaction types that pay a vendor, as QuickBooks and Xero write them, compared without case.
PAYING = frozenset(
    {
        "expense",
        "check",
        "cash expense",
        "bill payment (check)",
        "bill payment (credit card)",
        "credit card expense",
        "spend money",
        "payable payment",
        "payable overpayment",
        "payable prepayment",
    }
)
BASIS = (
    "IRS Instructions for Forms 1099-MISC and 1099-NEC: payments made by credit card, debit card or through a "
    "third-party network are reported on Form 1099-K by the payment settlement entity, not by the payer."
)


def key(name: str) -> str:
    """A vendor name for matching: letters and digits only, lower case, so 'Acme, Inc.' is 'acme inc'."""
    return " ".join(re.findall(r"[a-z0-9]+", name.casefold()))


def _is_card(text: str | None) -> bool:
    return "credit card" in (text or "").casefold()


def check(
    items: list,
    year: str,
    threshold_major: Decimal,
    w9: list | None = None,
    card_accounts: list | None = None,
    inputs: dict | None = None,
) -> dict:
    """One answer per vendor and currency. `w9` is the names with a W-9 on file, or None when no list was given.
    Raises ValueError when the books hold no ledger lines, or none that name who they were with."""
    lines = flux.lines(items)
    if not lines:
        raise ValueError("the books have no ledger lines")
    who: dict = {}
    for i in items:
        rec = i.get("record") or {}
        if rec.get("type") == "ledger_line" and rec.get("entry") is not None:
            who.setdefault(
                (i.get("file") or "books", str(rec["entry"])), (rec.get("party"), rec.get("transaction_type"))
            )
    if not any(kind for _, kind in who.values()):
        raise ValueError(
            "no ledger line names its transaction type; read the books with Quarter Ingest 0.3.6 or newer, "
            "from a general ledger export that has a transaction type column"
        )
    cards = {a.casefold() for a in card_accounts or []}
    on_file = None if w9 is None else {key(n) for n in w9 if key(n)}

    entries: dict = {}
    for ln in lines:
        entries.setdefault((ln["file"], ln["entry"]), []).append(ln)

    vendors: dict = {}
    not_counted: dict = {}
    unnamed: list = []
    halves: list = []
    undated = 0
    for (file, entry), group in sorted(entries.items()):
        party, kind = who.get((file, entry), (None, None))
        if any(ln.get("single") for ln in group) and (kind or "").casefold() in PAYING:
            # Half an entry at most: its debits are not a payment, so it is listed and never counted. The vendor it
            # names is not proved under while it is left out.
            cited = [f"{file}:{ln['line']}" if ln["line"] is not None else ln["where"] for ln in group]
            halves += cited
            day = group[0]["day"]
            if party and key(party) and (len(day) != 10 or day[:4] == year):
                v = vendors.setdefault(
                    (key(party), group[0]["currency"]), {"names": set(), "paid": [], "excluded": [], "undated": []}
                )
                v["names"].add(party)
                v.setdefault("single", []).append(
                    (group[0]["day"], " ".join(cited), sum(ln["minor"] for ln in group if ln["minor"] > 0))
                )
            continue
        if (kind or "").casefold() not in PAYING:
            if party and kind:
                not_counted[kind] = not_counted.get(kind, 0) + 1
            continue
        day = group[0]["day"]
        dated = len(day) == 10
        if dated and day[:4] != year:
            continue
        cur = group[0]["currency"]
        paid = sum(ln["minor"] for ln in group if ln["minor"] > 0)
        if paid == 0:
            continue
        credited = [ln for ln in group if ln["minor"] < 0]
        card = _is_card(kind) or any(
            _is_card(ln["account"]) or str(ln["account"]).casefold() in cards for ln in credited
        )
        cited = min(group, key=lambda ln: (ln["line"] is None, ln["line"] or 0))
        where = f"{file}:{cited['line']}" if cited["line"] is not None else f"{file} entry {entry}"
        if not party or not key(party):
            # Money paid to no one the books name: no vendor's total can hold it, so it is listed, never dropped.
            if not card:
                unnamed.append({"day": day if dated else None, "where": where, "currency": cur, "minor": paid})
            continue
        v = vendors.setdefault((key(party), cur), {"names": set(), "paid": [], "excluded": [], "undated": []})
        v["names"].add(party)
        if not dated:
            undated += 1
            if not card:
                v["undated"].append((day, where, paid))
            continue
        v["excluded" if card else "paid"].append((day, where, paid))

    # The currencies each vendor was paid in (dated or not), card payments aside.
    paid_in: dict = {}
    for (vkey, cur), v in vendors.items():
        if v["paid"] or v["undated"]:
            paid_in.setdefault(vkey, {})[cur] = sum(m for _, _, m in v["paid"] + v["undated"])
    answers = []
    for (vkey, cur), v in vendors.items():
        limit = money.to_minor(threshold_major, cur)
        paid = sum(m for _, _, m in v["paid"])
        excluded = sum(m for _, _, m in v["excluded"])
        loose = sum(m for _, _, m in v["undated"])
        over = bool(v["paid"]) and paid >= limit
        state = "not_checked" if on_file is None else "on_file" if vkey in on_file else "missing"
        single = v.get("single", [])
        single_minor = sum(m for _, _, m in single)
        if not v["paid"] and not v["undated"] and not single:
            kind = "card_only"
        elif over and state == "missing":
            kind = "no_w9"
        elif over:
            kind = "over"
        elif v["undated"] and paid + loose >= limit:
            kind = "undated"
        elif single:
            kind = "unproved"
        else:
            kind = "under"
        f = money.fmt
        why = f"Paid {f(paid, cur)} in {year} in {len(v['paid'])} payment(s), " + (
            f"at or over {f(limit, cur)}." if over else f"under {f(limit, cur)}."
        )
        if kind == "card_only":
            why = f"Every payment in {year} went by card or through a processor, so none is counted."
        if v["undated"]:
            why += f" {len(v['undated'])} payment(s) of {f(loose, cur)} have no date and are not in the total" + (
                ", and could bring it to the threshold." if kind == "undated" else "."
            )
        if v["excluded"]:
            why += f" {len(v['excluded'])} card or processor payment(s) of {f(excluded, cur)} left out."
        if single:
            why += (
                f" {len(single)} line(s) of a paying type, {f(single_minor, cur)} in all, are left out (partner "
                "unknown)" + (", so this vendor is not proved under." if kind == "unproved" else ".")
            )
        others = {c: m for c, m in paid_in.get(vkey, {}).items() if c != cur}
        if others and kind != "card_only" and not (cur == "USD" and kind in ("over", "no_w9")):
            kind = "mixed_currency"
            why += (
                f" Also paid {', '.join(f(m, c) for c, m in sorted(others.items()))} in {year}. The threshold is in US "
                "dollars and amounts in other currencies are not converted, so this vendor is not proved under."
            )
        if kind == "no_w9":
            why += " No W-9 on the list."
        answers.append(
            {
                "kind": kind,
                "vendor": min(v["names"]),
                "currency": cur,
                "year": year,
                "paid_minor": paid,
                "payments": len(v["paid"]),
                "threshold_minor": limit,
                "excluded_minor": excluded,
                "excluded_payments": len(v["excluded"]),
                "w9": state,
                "lines": [w for _, w, _ in sorted(v["paid"])],
                "excluded_lines": [w for _, w, _ in sorted(v["excluded"])],
                "undated_payments": len(v["undated"]),
                "undated_minor": loose,
                "undated_lines": [w for _, w, _ in sorted(v["undated"])],
                "single_minor": single_minor,
                "single_lines": [w for _, w, _ in sorted(single)],
                "why": why,
            }
        )
    answers.sort(key=lambda a: (KINDS.index(a["kind"]), -a["paid_minor"], a["vendor"], a["currency"]))
    return {
        "format": FORMAT,
        "year": year,
        "threshold": str(threshold_major),
        "w9_list": on_file is not None,
        "counts": {k: sum(a["kind"] == k for a in answers) for k in KINDS},
        "undated_payments": undated,
        "unnamed_payments": sorted(unnamed, key=lambda u: (u["day"] or "", u["where"])),
        "types_not_counted": dict(sorted(not_counted.items())),
        "single_lines": sorted(halves),
        "basis": BASIS,
        "answers": answers,
        "inputs": inputs or {},
    }


def csv_row(a: dict) -> dict:
    return {k: " ".join(a[k]) if isinstance(a[k], list) else a[k] for k in COLUMNS}


def summary(result: dict) -> str:
    c = result["counts"]
    head = (
        f"Vendors paid in {result['year']}, threshold {result['threshold']}: {c['over'] + c['no_w9']} at or over"
        + (f" ({c['no_w9']} with no W-9 on the list)" if result["w9_list"] else " (no W-9 list given)")
        + (f", {c['mixed_currency']} paid in more than one currency" if c["mixed_currency"] else "")
        + (f", {c['undated']} not proved under (payments with no date)" if c["undated"] else "")
        + (f", {c['unproved']} not proved under (lines whose partner is unknown)" if c["unproved"] else "")
        + f", {c['under']} under, {c['card_only']} paid only by card or processor."
    )
    out = [head]
    out += [
        f"- {a['kind'].replace('_', ' ')}: {a['vendor']}: {a['why']}" for a in result["answers"] if a["kind"] != "under"
    ]
    if result["undated_payments"]:
        out.append(f"- {result['undated_payments']} payment(s) with no date were not counted in any year.")
    unnamed = result["unnamed_payments"]
    if unnamed:
        totals: dict = {}
        for u in unnamed:
            totals[u["currency"]] = totals.get(u["currency"], 0) + u["minor"]
        shown = ", ".join(money.fmt(m, c) for c, m in sorted(totals.items()))
        cited = " ".join(u["where"] for u in unnamed[:25]) + (" and more" if len(unnamed) > 25 else "")
        out.append(
            f"- {len(unnamed)} payment(s) of {shown} name no one, so no vendor's total holds them: {cited}. "
            "Name the payee in the books and run this again."
        )
    halves = result.get("single_lines") or []
    if halves:
        cited = " ".join(halves[:25]) + (" and more" if len(halves) > 25 else "")
        out.append(
            f"- {len(halves)} line(s) have no known partner (entry_basis single), so none is read as a payment: {cited}."
        )
    if result["types_not_counted"]:
        shown = ", ".join(f"{k} ({n})" for k, n in result["types_not_counted"].items())
        out.append(f"- Not payments, so not counted: {shown}.")
    out.append(f"- {result['basis']}")
    out.append("- This prepares the list. It does not decide what is reportable.")
    return "\n".join(out)
