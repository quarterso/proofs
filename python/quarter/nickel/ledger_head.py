# SPDX-License-Identifier: Apache-2.0
"""What the head line of a Quarter Ingest read says about a Xero general ledger: its one-sided transactions.

quarter/files.py is vendored and pinned (vendor.lock), so it is not edited: its `run` returns the head line beside the
records, and this module reads the head. Quarter Ingest's Xero General Ledger Detail reader lists in the head
(`one_sided`) every line whose other side is not in the file: `{account, rows, source, date, related, note}`. `account`
is the line's own account, `rows` the sheet rows of its lines, and `related` the Related account cells of those lines
(each cell as Xero writes it, "120 - Accounts Receivable", joined by "; "). A head with no `one_sided` entry (any other
format) has none. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations


def norm(name) -> str:
    """An account name as it is compared: Xero's Related account cell may differ in case or spacing from the heading
    of the account's own section, and the same account must never be two."""
    return " ".join(str(name).split()).casefold()


def _name(part: str) -> str:
    """One account as Xero names it in a Related account cell: "120 - Accounts Receivable" is Accounts Receivable. A
    code is a first word with no space in it; a name that starts otherwise is kept whole."""
    code, sep, rest = part.partition(" - ")
    if sep and code.strip() and " " not in code.strip() and rest.strip():
        return rest.strip()
    return part.strip()


def accounts_named(text: str) -> list:
    """The accounts a Related account cell names. A comma splits two accounts only before a code ("400 - Sales, 220 -
    Sales Tax"); "Sales, Gifts" is one account whose name has a comma, as Quarter Ingest reads it."""
    out: list = []
    for part in text.split(", "):
        code, sep, _rest = part.partition(" - ")
        coded = bool(sep) and bool(code.strip()) and " " not in code.strip()
        if out and not coded:
            out[-1] += ", " + part
        else:
            out.append(part)
    return [n for n in (_name(p) for p in out) if n]


def one_sided(head: dict, file: str = "") -> list:
    """The one-sided transactions of a read, as {file, account, rows, source, date, touches}. `touches` is every
    account the transaction touches: the line's own account and every account its Related account cells name."""
    out = []
    for entry in head.get("one_sided") or []:
        if not isinstance(entry, dict) or not entry.get("account"):
            continue
        touches = [str(entry["account"])]
        for cell in str(entry.get("related") or "").split("; "):
            for name in accounts_named(cell):
                if name not in touches:
                    touches.append(name)
        out.append(
            {
                "file": file,
                "account": str(entry["account"]),
                "rows": [int(r) for r in entry.get("rows") or []],
                "source": entry.get("source"),
                "date": entry.get("date"),
                "touches": touches,
            }
        )
    return out


def merged(head: dict, file: str = "") -> list:
    """The entries Ingest could not split, as {file, rows, source, date, accounts, note}: lines that sit together in
    the file with nothing to show which belong together. `merged` is a top-level array of the head; Quarter Ingest
    writes each entry as `{rows, source, date, note}` (FORMATS.md). An `account` (one name) or `accounts` (a list) is
    read when present and is otherwise empty; only `rows` is needed. A head without one (any other format, or an
    Ingest that does not list them) has none."""
    out = []
    for entry in head.get("merged") or []:
        if not isinstance(entry, dict) or not entry.get("rows"):
            continue
        names = entry.get("accounts") if isinstance(entry.get("accounts"), list) else [entry.get("account")]
        out.append(
            {
                "file": file,
                "rows": [int(r) for r in entry["rows"]],
                "source": entry.get("source"),
                "date": entry.get("date"),
                "accounts": [str(n) for n in names if n],
                "note": entry.get("note") or "",
            }
        )
    return out


def merged_note(entries: list) -> str:
    """The note that says duplicates cannot be told apart in these rows, or "" when nothing is merged."""
    by_file: dict = {}
    for e in entries:
        by_file.setdefault(e["file"], set()).update(e["rows"])
    if not any(by_file.values()):
        return ""
    several = len(by_file) > 1
    cited = "; ".join(
        (f"{f} " if several else "") + "rows " + ", ".join(str(n) for n in sorted(rows))
        for f, rows in sorted(by_file.items())
        if rows
    )
    return f"cannot tell duplicates apart in {cited}: the file does not show which lines belong together"


def opening_not_stated(head: dict, items: list) -> list:
    """The accounts the head lists whose opening balance the ledger does not state: the head says "opening not stated"
    for them, or the read holds no opening_balance_line for them. Other formats list no accounts: none."""
    stated = {
        norm((i.get("record") or {}).get("account"))
        for i in items
        if (i.get("record") or {}).get("type") == "opening_balance_line"
    }
    out = []
    for entry in head.get("accounts") or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("account"), str):
            continue
        says = entry.get("says") or []
        if "opening not stated" in says or norm(entry["account"]) not in stated:
            out.append(entry["account"])
    return out


def cite(rows: list, many_files: bool) -> str:
    """ "row 8", "row 8, row 9" or, when more than one ledger file has one-sided transactions, "gl.xlsx row 8"."""
    return ", ".join(f"{r['file']} row {n}" if many_files else f"row {n}" for r, n in rows)


def rows_by_account(entries: list) -> dict:
    """{account: [(entry, row)]} for every account a one-sided transaction touches, rows in file and row order. The
    key is the account's name as `norm` makes it, so a lower-case Related cell finds its account."""
    out: dict = {}
    for e in entries:
        for account in e["touches"]:
            for n in e["rows"]:
                if (e, n) not in out.setdefault(norm(account), []):
                    out[norm(account)].append((e, n))
    for rows in out.values():
        rows.sort(key=lambda p: (p[0]["file"], p[1]))
    return out


def spelled(entries: list) -> dict:
    """{norm(name): the name as first written} for every account a one-sided transaction touches."""
    out: dict = {}
    for e in entries:
        for account in e["touches"]:
            out.setdefault(norm(account), account)
    return out


def several_files(entries: list) -> bool:
    return len({e["file"] for e in entries}) > 1
