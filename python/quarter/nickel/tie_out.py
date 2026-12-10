# SPDX-License-Identifier: Apache-2.0
"""Does the ledger tie to the trial balance? Each account's ledger total against its trial balance line.

  tied       the ledger total equals the trial balance.
  explained  they differ, and every cent of the difference is one of the reasons below, each citing its lines.
  differs    they differ and some of the difference has no reason: the unexplained amount is shown, never rounded
             and never netted against another account.
  not_proved  the account is touched by a one-sided transaction (a Xero ledger line whose other side is not in the
             file: the line's own account and every account its Related account names). Its figures are shown, and it
             is never tied, whatever they say.
  periods_differ  the ledger covers a shorter period than the trial balance, and the account has no opening balance
             in the ledger: an income or expense account, whose trial balance amount is the year to date while the
             ledger holds only its own months. Never tied, even when the amounts match; both amounts are shown.

Reasons a difference is explained:

  dated_after_trial_balance  ledger lines dated after the day the trial balance stands at.
  duplicated_entry           an entry posted twice (same account, day and amount, the second copy of one entry), when
                             the extra copies add up to exactly what is left of the difference. Two alike lines of
                             one entry (an invoice with two revenue lines of one amount) are one entry read whole,
                             never a copy. Xero entry ids (pair-A-B, txn-A, row-A) carry no copy number, so two
                             Xero entries with the same day, type, accounts and amounts are only a possible
                             duplicate: a note on the account's answer ("possible duplicate for review: two entries
                             with the same accounts, amounts and day: rows ..."), never an explanation, since two
                             separate identical invoices look the same. It changes no state, count or exit code.

The ledger total is every ledger line of the account, a line with no date included and counted as such, plus its
opening balance (then only lines dated after that opening day count). The opening balance is the account's line in
the opening trial balance when one is given (--opening). Without one, it is the ledger's own opening balance lines
(opening_balance_line, as Xero's Account Transactions report states them) when the ledger has them, and the result
says which (`opening_from`). A ledger that opens after the first day of the trial balance's year covers less than a
year-to-date trial balance: an account with an opening balance (a balance sheet account) compares as opening plus
lines, and an account without one is `periods_differ`. The trial balance's year is taken as the calendar year of its
day, so a ledger that opens on any later day is never read as covering the whole year. The difference is ledger minus trial balance, debits
positive. Two accounts whose unexplained amounts are equal and opposite are named to each other, as one missing or
misposted entry between them would show; that is a pointer, not an explanation, and both stay `differs`. Each
answer cites the trial balance row and the ledger rows it rests on. What the trial balance says about itself is
reported plainly beside the answers: its debits less its credits when they differ (`out_of_balance_minor`, a finding
about the books, not a broken file) and any note on how it was read, such as "no total row; totals checked by sum".
Amounts stay in minor units. Standard library
only, Python 3.9 or later.
"""

from __future__ import annotations

import re

from quarter import money
from quarter.nickel import flux, ledger_head

FORMAT = "quarter-proofs-tie-out/1"
KINDS = ("differs", "periods_differ", "explained", "tied")
NOT_PROVED = "not_proved"  # listed after "differs"; counted only when there is one
ORDER = (KINDS[0], NOT_PROVED, *KINDS[1:])
COLUMNS = (
    "kind",
    "account",
    "currency",
    "ledger_minor",
    "trial_balance_minor",
    "difference_minor",
    "explained_minor",
    "unexplained_minor",
    "trial_balance_line",
    "reasons",
    "lines",
    "offset_by",
    "why",
)
_COPY = re.compile(r"^(.*)-(\d+)$")
_XERO_ID = re.compile(r"^(pair-\d+-\d+|txn-\d+|row-\d+)$")
NO_OPENING = "the ledger states no opening for this account; a year-to-date trial balance includes it"


def balances(items: list) -> tuple:
    """A trial balance's lines as ({(account, currency): (minor, where)}, the day it stands at)."""
    out: dict = {}
    days: set = set()
    for i in items:
        rec = i.get("record") or {}
        if rec.get("type") != "trial_balance_line":
            continue
        key = (rec.get("account"), (rec.get("currency") or "USD").upper())
        if key in out:
            raise ValueError(f"the trial balance names {key[0]} twice")
        where = f"{i.get('file') or 'trial balance'} line {i.get('line')}"
        out[key] = (int(rec["balance_minor"]), where)
        days.add(str(rec.get("as_of"))[:10])
    if not out:
        raise ValueError("the trial balance has no lines")
    if len(days) != 1:
        raise ValueError("the trial balance stands at more than one day")
    return out, days.pop()


def findings(items: list) -> dict:
    """What the trial balance says about itself, as Quarter Ingest 0.3.8 reads it onto every line: its debits less its
    credits (`out_of_balance_minor`, 0 when they agree) and any note on how it was read ("no total row; totals
    checked by sum"). Nothing here is guessed: a trial balance whose lines carry neither says nothing."""
    out, notes, cur = 0, [], "USD"
    for i in items:
        rec = i.get("record") or {}
        if rec.get("type") != "trial_balance_line":
            continue
        cur = (rec.get("currency") or "USD").upper()
        out = int(rec.get("out_of_balance_minor") or 0) or out
        notes += [n for n in rec.get("notes") or [] if n not in notes]
    return {"out_of_balance_minor": out, "currency": cur, "notes": notes}


def _said(name: str, found: dict) -> list:
    """The trial balance's own findings, in plain words."""
    out = []
    gap = found["out_of_balance_minor"]
    if gap:
        more, less = ("debits", "credits") if gap > 0 else ("credits", "debits")
        out.append(f"The {name}'s {more} exceed its {less} by {money.fmt(abs(gap), found['currency'])}.")
    out += [f"The {name}: {n}." for n in found["notes"]]
    return out


def ledger_openings(items: list) -> tuple:
    """The ledger's own opening balances (opening_balance_line) as ({(account, currency): (minor, where)}, the day
    they stand at), or ({}, None) when the ledger states none."""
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


def _cite(ln: dict) -> str:
    return f"{ln['file']} line {ln['line']}" if ln.get("line") is not None else ln["where"]


def _contents(lines: list) -> dict:
    """What each entry holds, whole: {(file, entry): its day, its types and its (account, amount) lines, sorted}."""
    out: dict = {}
    for ln in lines:
        out.setdefault((ln["file"], ln["entry"]), []).append(
            (str(ln["account"]), ln["minor"], ln["day"], str(ln["type"]))
        )
    return {k: tuple(sorted(v)) for k, v in out.items()}


def _copies(lines: list) -> list:
    """Groups of lines that are one entry posted more than once: same day and amount, ids differing by a copy number.
    A group needs lines of two different entries: alike lines inside one entry are that entry read whole."""
    ids = {ln["entry"] for ln in lines}
    groups: dict = {}
    for ln in lines:
        m = _COPY.match(ln["entry"])
        base = m.group(1) if m and m.group(1) in ids else ln["entry"]
        groups.setdefault((base, ln["day"], ln["minor"]), []).append(ln)
    return [g for _, g in sorted(groups.items()) if len({ln["entry"] for ln in g}) > 1]


def _look_alikes(lines: list, contents: dict) -> list:
    """For Xero entry ids, which carry no copy number: groups of two or more different entries of the same content
    (day, type, every account and amount), as the lines of the account in each. Two separate identical invoices look
    like this too, so a group is only a question for review: it never explains a difference."""
    same: dict = {}
    for ln in lines:
        if _XERO_ID.match(ln["entry"]):
            same.setdefault((contents[(ln["file"], ln["entry"])], ln["minor"]), []).append(ln)
    return [
        g
        for _, g in sorted(same.items(), key=lambda kv: (kv[1][0]["file"], kv[1][0]["line"] or 0))
        if len({(x["file"], x["entry"]) for x in g}) > 1
    ]


def _look_alike_note(groups: list) -> str:
    rows = [sorted({(x["file"], x["line"]) for x in g}) for g in groups]
    several = len({f for r in rows for f, _ in r}) > 1
    parts = ["rows " + ", ".join((f"{f} " if several else "") + str(n) for f, n in r) for r in rows]
    return "possible duplicate for review: two entries with the same accounts, amounts and day: " + "; ".join(parts)


def check(
    books_items: list,
    closing_items: list,
    opening_items: list | None = None,
    inputs: dict | None = None,
    one_sided: list | None = None,
    merged: list | None = None,
    no_opening: list | None = None,
) -> dict:
    """Every account of the ledger or the trial balance, answered once. `one_sided` is the one-sided transactions of
    the ledger's Ingest head lines (ledger_head.one_sided): every account they touch is not_proved, never tied.
    Account names are matched without regard to case. `merged` (ledger_head.merged) is what Ingest could not split:
    duplicates cannot be told apart there, and the result says so. `no_opening` is the accounts whose opening the
    ledger does not state (ledger_head.opening_not_stated): compared to a trial balance, each carries a note."""
    touched = ledger_head.rows_by_account(one_sided or [])
    spelling = ledger_head.spelled(one_sided or [])
    missing = {ledger_head.norm(n) for n in no_opening or []}
    several = ledger_head.several_files(one_sided or [])
    closing, as_of = balances(closing_items)
    opening, opened = balances(opening_items) if opening_items else ({}, None)
    source = "trial balance" if opening_items else None
    if not opening_items:
        opening, opened = ledger_openings(books_items)
        source = "ledger" if opened is not None else None
    if opened is not None and opened >= as_of:
        raise ValueError(f"the opening balances ({opened}) are not before the closing trial balance ({as_of})")
    # A ledger that opens after the trial balance's year began holds less than its year to date.
    short = source == "ledger" and opened >= f"{as_of[:4]}-01-01"
    lines = flux.lines(books_items)
    if not lines:
        raise ValueError("the books have no ledger lines")
    contents = _contents(lines)

    # A line with no full date is still money: it stays in its account's total and is counted, never dropped.
    def dated(ln: dict) -> bool:
        return len(ln["day"]) == 10

    before = [ln for ln in lines if opened is not None and dated(ln) and ln["day"] <= opened]
    lines = [ln for ln in lines if opened is None or not dated(ln) or ln["day"] > opened]
    by: dict = {}
    for ln in lines:
        by.setdefault((ln["account"], ln["currency"]), []).append(ln)

    answers = []
    for key in sorted(set(by) | set(closing) | set(opening), key=lambda k: (str(k[0]), k[1])):
        account, currency = key
        own = sorted(by.get(key, []), key=lambda ln: (ln["day"], ln["file"], ln["line"] or 0, ln["entry"]))
        start = opening.get(key, (0, None))[0]
        ledger = start + sum(ln["minor"] for ln in own)
        stated, row = closing.get(key, (0, None))
        difference = ledger - stated
        explained = []
        late = [ln for ln in own if dated(ln) and ln["day"] > as_of]
        if late:
            explained.append(
                {
                    "reason": "dated_after_trial_balance",
                    "amount_minor": sum(ln["minor"] for ln in late),
                    "lines": [_cite(ln) for ln in late],
                }
            )
        left = difference - sum(e["amount_minor"] for e in explained)
        groups = _copies([ln for ln in own if dated(ln) and ln["day"] <= as_of])
        extra = [(sum(ln["minor"] for ln in g[1:]), g) for g in groups]
        chosen = []
        if left and extra:
            if sum(v for v, _ in extra) == left:
                chosen = extra
            else:
                alone = [e for e in extra if e[0] == left]
                chosen = alone if len(alone) == 1 else []
        if chosen:
            explained.append(
                {
                    "reason": "duplicated_entry",
                    "amount_minor": sum(v for v, _ in chosen),
                    "lines": [_cite(ln) for _, g in chosen for ln in g],
                }
            )
        unexplained = difference - sum(e["amount_minor"] for e in explained)
        kind = "tied" if difference == 0 else "explained" if unexplained == 0 else "differs"
        if short and key not in opening:
            kind, explained, unexplained = "periods_differ", [], difference
        sided = touched.get(ledger_head.norm(account), [])
        if sided:
            kind = NOT_PROVED
        answers.append(
            {
                "kind": kind,
                "account": account,
                "currency": currency,
                "ledger_minor": ledger,
                "trial_balance_minor": stated,
                "difference_minor": difference,
                "explained": explained,
                "unexplained_minor": unexplained,
                "trial_balance_line": row,
                "in_ledger": bool(own) or key in opening,
                "possible_duplicates": len(groups),
                "undated_lines": sum(1 for ln in own if not dated(ln)),
                "offset_by": None,
                "why": "",
            }
        )
        if sided:
            answers[-1]["one_sided"] = ledger_head.cite(sided, several)
        # The ledger holds no opening for this account, so its lines are only the period's movement; a year-to-date trial
        # balance includes the opening. The state stays as computed; the note says why a difference may be that.
        alike = _look_alikes(own, contents)
        if alike:
            answers[-1]["notes"] = [_look_alike_note(alike)]
        if ledger_head.norm(account) in missing and key not in opening and key in closing and not opening_items:
            answers[-1].setdefault("notes", []).append(NO_OPENING)
    # An account only a one-sided transaction names (its own section is not in the file, and the trial balance does not
    # list it) has no other answer: it is still not proved.
    named = {ledger_head.norm(a["account"]) for a in answers}
    cur = next((a["currency"] for a in answers), "USD")
    for name in sorted(set(touched) - named, key=str):
        sided = touched[name]
        account = spelling[name]
        answers.append(
            {
                "kind": NOT_PROVED,
                "account": account,
                "currency": cur,
                "ledger_minor": 0,
                "trial_balance_minor": 0,
                "difference_minor": 0,
                "explained": [],
                "unexplained_minor": 0,
                "trial_balance_line": None,
                "in_ledger": False,
                "possible_duplicates": 0,
                "undated_lines": 0,
                "offset_by": None,
                "one_sided": ledger_head.cite(sided, several),
                "why": "",
            }
        )

    # One entry missing or misposted between two accounts leaves equal and opposite amounts: name each to the other.
    open_ = [a for a in answers if a["kind"] == "differs"]
    for a in open_:
        twins = [
            b
            for b in open_
            if b is not a and b["currency"] == a["currency"] and b["unexplained_minor"] == -a["unexplained_minor"]
        ]
        same = [b for b in open_ if b["currency"] == a["currency"] and b["unexplained_minor"] == a["unexplained_minor"]]
        if len(twins) == 1 and len(same) == 1:
            a["offset_by"] = twins[0]["account"]
    for a in answers:
        a["why"] = _why(a, as_of, opened)
        if a.get("notes"):
            a["why"] += "; " + _noted(a)

    order = {kind: n for n, kind in enumerate(ORDER)}
    answers.sort(key=lambda a: (order[a["kind"]], str(a["account"]), a["currency"]))
    result = {
        "format": FORMAT,
        "as_of": as_of,
        "opening": opened,
        "trial_balance": findings(closing_items),
        "opening_trial_balance": findings(opening_items) if opening_items else None,
        "opening_from": source,
        "ties": all(a["kind"] == "tied" for a in answers),
        "counts": _counts(answers),
        "lines_before_opening": len(before),
        "answers": answers,
        "inputs": inputs or {},
    }
    note = ledger_head.merged_note(merged or [])
    if note:
        result["notes"] = [note[0].upper() + note[1:]]
    return result


def _counts(answers: list) -> dict:
    counts = {kind: sum(1 for a in answers if a["kind"] == kind) for kind in KINDS}
    if any(a["kind"] == NOT_PROVED for a in answers):
        counts[NOT_PROVED] = sum(1 for a in answers if a["kind"] == NOT_PROVED)
    return counts


def _why(a: dict, as_of: str, opened: str | None = None) -> str:
    cur = a["currency"]
    f = lambda v: money.fmt(v, cur, sign=True)
    head = f"ledger {f(a['ledger_minor'])}, trial balance {f(a['trial_balance_minor'])}"
    if a["trial_balance_line"] is None:
        head += " (not in the trial balance)"
    elif not a["in_ledger"]:
        head += " (no ledger line)"
    if a["undated_lines"]:
        head += f" ({a['undated_lines']} ledger line(s) with no date counted)"
    if a["kind"] == "tied":
        return head
    if a["kind"] == NOT_PROVED:
        diff = f", a difference of {f(a['difference_minor'])}" if a["difference_minor"] else ""
        return f"{head}{diff}; not proved (one-sided transaction: {a['one_sided']})"
    if a["kind"] == "periods_differ":
        return (
            f"{head}: the ledger holds only lines after {opened} and no opening balance for this account, while the "
            f"trial balance is the year to date at {as_of}, so the two cover different periods and are not compared"
        )
    parts = []
    for e in a["explained"]:
        n = len(e["lines"])
        if e["reason"] == "dated_after_trial_balance":
            parts.append(f"{f(e['amount_minor'])} in {n} line(s) dated after {as_of}")
        else:
            parts.append(f"{f(e['amount_minor'])} from an entry posted more than once ({n} lines)")
    text = f"{head}, a difference of {f(a['difference_minor'])}"
    if parts:
        text += ": " + "; ".join(parts)
    if a["unexplained_minor"]:
        text += f"; {f(a['unexplained_minor'])} unexplained"
        if a["offset_by"]:
            text += f", equal and opposite to {a['offset_by']}"
        if a["possible_duplicates"] and not any(e["reason"] == "duplicated_entry" for e in a["explained"]):
            text += f"; {a['possible_duplicates']} entry or entries look posted twice but do not add up to it"
    return text


def _noted(a: dict) -> str:
    return "; ".join(a.get("notes") or [])


def csv_row(a: dict) -> dict:
    row = {k: a[k] for k in COLUMNS if k in a}
    row["explained_minor"] = sum(e["amount_minor"] for e in a["explained"])
    row["reasons"] = "; ".join(e["reason"] for e in a["explained"])
    row["lines"] = "; ".join(ln for e in a["explained"] for ln in e["lines"])
    return row


def summary(result: dict) -> str:
    c = result["counts"]
    span = f"at {result['as_of']}" if not result["opening"] else f"from {result['opening']} to {result['as_of']}"
    head = (
        f"Ledger against the trial balance {span}: {c['tied']} account(s) tie, {c['explained']} differ with every "
        f"cent explained, {c['differs']} differ with an amount unexplained."
    )
    if c["periods_differ"]:
        head += (
            f" {c['periods_differ']} account(s) cover different periods (the ledger holds less than the trial "
            "balance's year to date) and are not compared."
        )
    if result.get("opening_from") == "ledger":
        head += f" Opening balances are the ledger's own, at {result['opening']}."
    if c.get(NOT_PROVED):
        head += (
            f" {c[NOT_PROVED]} account(s) are not proved: a one-sided transaction touches them (its other side is not "
            "in the ledger file), so they are never read as tied."
        )
    if result["ties"]:
        head += " The ledger ties to the trial balance."
    told = _said("trial balance", result["trial_balance"])
    if result.get("opening_trial_balance"):
        told += _said("opening trial balance", result["opening_trial_balance"])
    if result["lines_before_opening"]:
        head += f" {result['lines_before_opening']} ledger line(s) on or before the opening day were left out."
    lines = [head] + [f"- {t}" for t in told] + [f"- {t}." for t in result.get("notes") or []]
    for a in result["answers"]:
        if a["kind"] != "tied" or a.get("notes"):
            cited = [a["trial_balance_line"]] if a["trial_balance_line"] else []
            cited += [ln for e in a["explained"] for ln in e["lines"]]
            lines.append(f"- {a['kind']}: {a['account']}: {a['why']} ({'; '.join(cited) or 'no line to cite'})")
    return "\n".join(lines)
