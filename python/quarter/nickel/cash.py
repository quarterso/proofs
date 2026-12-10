# SPDX-License-Identifier: Apache-2.0
"""A month-by-month proof of cash: the bank's lines against the books and, per year, against the tax return.

Per month, four measures, each shown with both amounts and their difference (first minus second):

  bank roll-forward  opening + deposits - withdrawals = closing, against the statement's closing balance where the
                     statement carries one (ties, differs). A bank CSV carries none: with --opening the closing is
                     computed and nothing is tied (computed). An OFX statement's closing balance comes from the header
                     line of the Ingest read (statements[].closing_minor) when its coverage is one calendar month; the
                     month opens at --opening (first month) or the previous month's statement closing, never from its
                     own lines. A month without a usable statement balance is not proved, "statement balance not read".
  receipts           bank deposits less deposits whose class is not revenue, against revenue in the books.
  disbursements      bank withdrawals less withdrawals whose class is not expense, against expenses in the books.
  books cash         the bank's net change against the net change of the bank account in the books.

A month no single statement covers whole is judged by chaining the account's daily or partial statements on balances
(a later opening equals the earlier closing; see _chain_facts and docs/cash-decisions.md 14 to 32).

A month is covered only by evidence: a statement whose header coverage spans it whole (even with no lines), or, for a
bank CSV, at least one line dated in it. A month with lines from both a CSV and a statement file is refused. A CSV month
with a known opening is `computed` (its opening is the month before's closing, statement or computed, or --opening).

Periods: every fiscal year the months touch, then the trailing 12 months ending --to. A period whose 12 months are all
covered by the bank files gets the four measures; any other gets one `all measures` row, not proved, "N of 12 months".
The tax return's lines are compared per fully covered fiscal year (return minus Quarter's figure).

Bank lines are Quarter Ingest records (as books-bank reads them); books lines are Ingest's raw items. Amounts stay in
integer minor units. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

import csv
import io
import os
import re
from datetime import date

from quarter import money
from quarter.nickel import ledger_head, recurring

FORMAT = "quarter-proofs-cash/1"
COLUMNS = ("period", "measure", "first", "second", "difference", "note", "state")
LINE_COLUMNS = ("file", "line", "date", "amount_minor", "month", "class_or_kind")

KINDS = ("bank", "revenue", "expense", "other")
DEPOSIT_CLASSES = ("revenue", "transfer", "loan", "owner", "refund_received", "other_in")
WITHDRAWAL_CLASSES = ("expense", "transfer", "loan_payment", "owner_draw", "asset", "tax_payment", "other_out")
MAIN_TAX_LINES = ("gross_receipts", "total_deductions")
OPTIONAL_TAX_LINES = ("returns_allowances", "cost_of_goods_sold")
TAX_LINES = MAIN_TAX_LINES + OPTIONAL_TAX_LINES
MAX_MONTHS = 36

REVENUE_TYPES = ("income", "other income")
EXPENSE_TYPES = ("cost of goods sold", "expense", "expenses", "other expense")
OTHER_MEASURES = ("receipts", "disbursements", "books cash")
NOT_COVERED = "month not covered by the bank files"


class CashError(ValueError):
    """Bad input; the message names the thing refused."""


# ----- money -----------------------------------------------------------------------------------------------------------


def format_amount(minor: int) -> str:
    """Minor units as the answer keys write them: 1234.56, -1125.00, no thousands separator."""
    sign = "-" if minor < 0 else ""
    whole, cents = divmod(abs(int(minor)), 100)
    return f"{sign}{whole}.{cents:02d}"


_AMOUNT = re.compile(r"(-?)((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+))(?:\.([0-9]{1,2}))?", re.ASCII)
MAX_WHOLE_DIGITS = 12


def parse_amount(text: str, what: str = "amount") -> int:
    """'1234.56', '-12.5' or '1,234.56' to minor units. Only ASCII digits, an optional minus sign, optional thousands
    commas and at most two decimals are read; an exponent, a currency sign, another digit script or a value of more
    than 12 whole digits is refused by name, never rounded or guessed."""
    raw = str(text).strip(" \t")
    m = _AMOUNT.fullmatch(raw)
    if not m:
        raise CashError(f"{what} {str(text)!r}: not an amount; write digits with at most two decimals, like -1234.56")
    whole = m.group(2).replace(",", "")
    if len(whole) > MAX_WHOLE_DIGITS:
        raise CashError(f"{what} {str(text)!r}: too large; the most is {MAX_WHOLE_DIGITS} whole digits")
    minor = int(whole) * 100 + int((m.group(3) or "").ljust(2, "0") or 0)
    return -minor if m.group(1) else minor


# ----- the small input files -------------------------------------------------------------------------------------------


def _csv_rows(text: str, columns: tuple, name: str) -> list:
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    rows = [r for r in reader if any(c.strip() for c in r)]
    if not rows:
        raise CashError(f"{name}: empty file")
    head = [c.strip().lower() for c in rows[0]]
    if head != list(columns):
        raise CashError(f"{name}: the first row must be {','.join(columns)}; found {','.join(rows[0])}")
    out = []
    for n, r in enumerate(rows[1:], start=2):
        if len(r) != len(columns):
            raise CashError(f"{name} row {n}: expected {len(columns)} columns, found {len(r)}")
        out.append((n, [c.strip() for c in r]))
    return out


def read_map(text: str) -> dict:
    """--map: account,kind rows to {account: kind}. A repeated account or an unknown kind is refused by name."""
    out: dict = {}
    for n, (account, kind) in _csv_rows(text, ("account", "kind"), "--map"):
        kind = kind.lower()
        if not account:
            raise CashError(f"--map row {n}: no account name")
        if kind not in KINDS:
            raise CashError(f"--map row {n}: account {account!r} has kind {kind!r}; use one of {', '.join(KINDS)}")
        if account in out:
            raise CashError(f"--map row {n}: account {account!r} is named twice")
        out[account] = kind
    return out


def kinds_from_accounts(text: str) -> dict:
    """--accounts: the QuickBooks Online Account List (CSV text) to {account: kind}.

    Quarter Ingest 0.3.8 reads this file only as a help for the ledger and emits no records for it, so it is read here:
    a header row holding `Account Name` (or `Name`) and `Type`; title lines above it and the TOTAL line are skipped.
    Income and Other Income are revenue; Cost of Goods Sold, Expense(s) and Other Expense are expense; Bank is bank;
    everything else is other."""
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    at = None
    for n, r in enumerate(rows):
        cells = [c.strip().lower() for c in r]
        if "type" in cells and ("account name" in cells or "name" in cells):
            at = n
            name_col = cells.index("account name") if "account name" in cells else cells.index("name")
            type_col = cells.index("type")
            break
    if at is None:
        raise CashError("--accounts: no header row with Account Name and Type; give the QuickBooks Online Account List")
    out: dict = {}
    for r in rows[at + 1 :]:
        if len(r) <= max(name_col, type_col) or not r[name_col].strip():
            continue
        name, typ = r[name_col].strip(), r[type_col].strip().lower()
        if name.upper() == "TOTAL":
            continue
        out[name] = (
            "revenue"
            if typ in REVENUE_TYPES
            else "expense"
            if typ in EXPENSE_TYPES
            else "bank"
            if typ == "bank"
            else "other"
        )
    if not out:
        raise CashError("--accounts: the Account List names no accounts")
    return out


_HEAD = re.compile(r"^\[\[\s*rule\s*\]\]\s*(#.*)?$")
_KV = re.compile(r"""^([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(?:"((?:[^"\\]|\\["\\])*)"|'([^']*)')\s*(#.*)?$""")
_KEYS = ("match", "class")


def read_classify(text: str) -> list:
    """--classify: [[rule]] tables with `match` and `class` strings, to [(match, class)] in file order.

    A string is "basic" (with \\" and \\\\ escapes) or 'literal' (no escapes, no single quote inside). A strict reader of
    exactly that shape (no tomllib on the 3.9 floor): any other key or line is refused with its line number."""
    rules: list = []
    cur = None
    for n, line in enumerate(text.lstrip("\ufeff").splitlines(), start=1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if _HEAD.match(s):
            if cur is not None:
                _close(cur, rules)
            cur = {"line": n}
            continue
        kv = _KV.match(s)
        if kv and kv.group(1) not in _KEYS:
            raise CashError(
                f"--classify line {n}: key {kv.group(1)!r} is not read; a rule holds only match and class "
                "(other keys are refused, not ignored)"
            )
        if not kv or cur is None:
            raise CashError(
                f'--classify line {n}: {s!r} is not [[rule]], match = "TEXT" or class = "CLASS" '
                "(a quoted or 'single quoted' string)"
            )
        key = kv.group(1)
        value = kv.group(3) if kv.group(3) is not None else re.sub(r"\\(.)", r"\1", kv.group(2))
        if key in cur:
            raise CashError(f"--classify line {n}: {key} given twice in one rule")
        cur[key] = value
    if cur is not None:
        _close(cur, rules)
    return rules


def _close(cur: dict, rules: list) -> None:
    at = cur["line"]
    if not cur.get("match"):
        raise CashError(f"--classify rule at line {at}: no match text")
    cls = cur.get("class")
    if cls not in DEPOSIT_CLASSES and cls not in WITHDRAWAL_CLASSES:
        raise CashError(
            f"--classify rule at line {at}: class {cls!r} is not one of "
            f"{', '.join(sorted(set(DEPOSIT_CLASSES + WITHDRAWAL_CLASSES)))}"
        )
    rules.append((cur["match"], cls))


def read_tax(text: str) -> list:
    """--tax: fiscal_year,line,amount rows to [{fiscal_year, line, amount_minor}]."""
    out: list = []
    seen: set = set()
    for n, (year, line, amount) in _csv_rows(text, ("fiscal_year", "line", "amount"), "--tax"):
        if not re.fullmatch(r"\d{4}", year):
            raise CashError(f"--tax row {n}: fiscal year {year!r} is not a four digit year")
        if line not in TAX_LINES:
            raise CashError(f"--tax row {n}: line {line!r} is not one of {', '.join(TAX_LINES)}")
        if (year, line) in seen:
            raise CashError(f"--tax row {n}: {line} for {year} is given twice")
        seen.add((year, line))
        out.append(
            {"fiscal_year": int(year), "line": line, "amount_minor": parse_amount(amount, f"--tax row {n} amount")}
        )
    return out


# ----- statement balances: the one place to plug them in ---------------------------------------------------------------


def _first_of_next_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def statement_month(statement):
    """The month index a statement's header coverage spans whole, else None.

    The coverage is {from, through}: `from` is the first day of a month and `through` is that month's last day or the
    first day of the next month (the OFX DTEND). A statement that covers part of a month or several months covers no
    month here; a statement with no lines still covers its month."""
    cov = statement.get("coverage") if isinstance(statement, dict) else None
    if not isinstance(cov, dict):
        return None
    try:
        start, through = date.fromisoformat(str(cov["from"])[:10]), date.fromisoformat(str(cov["through"])[:10])
    except (KeyError, ValueError):
        return None
    following = _first_of_next_month(start)
    last_day = date.fromordinal(following.toordinal() - 1)
    if start.day != 1 or through not in (last_day, following):
        return None
    return month_index(start.year, start.month)


def statement_closings(statements) -> dict:
    """{month index: closing balance in minor units} from the statements in the header line of each Ingest read.

    A header entry is {closing_minor, coverage: {from, through}} (Ingest 0.3.8; `through` is the OFX DTEND, the first day
    after the last day covered, or the last day itself). A closing balance is used only when the statement covers one
    calendar month: `from` is its first day and `through` is its last day or the first day of the next month, so the
    balance is the month's closing. Any other entry (several months, part of a month, no balance, no dates) gives
    nothing, and so does a month two statements give different balances for."""
    found: dict = {}
    clash: set = set()
    for s in statements or []:
        closing = s.get("closing_minor") if isinstance(s, dict) else None
        idx = statement_month(s)
        if idx is None or isinstance(closing, bool) or not isinstance(closing, int):
            continue
        if idx in found and found[idx] != closing:
            clash.add(idx)
        found[idx] = closing
    return {m: v for m, v in found.items() if m not in clash}


def month_index(year: int, month: int) -> int:
    return year * 12 + month - 1


# ----- statement chains: daily and partial statements into months -------------------------------------------------------


def _is_minor(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def chain_statements(bank_files) -> list:
    """The statements that can be chained, sorted by coverage: each has a stated opening and closing (Ingest's
    `opening_minor`, BAI2 010 or camt.053 OPBD, and `closing_minor`) and a readable coverage, and is the only statement
    of its file. Each is {from, through, open, close, file} (a BankFile). One without an opening (an OFX statement, or an
    Ingest that does not report it) is left out, so a month it alone covers is judged as before."""
    out = []
    for bf in bank_files:
        if bf.kind != "statement" or len(bf.statements) != 1:
            continue
        s = bf.statements[0]
        cov = s.get("coverage")
        if not isinstance(cov, dict) or not _is_minor(s.get("opening_minor")) or not _is_minor(s.get("closing_minor")):
            continue
        try:
            start, through = date.fromisoformat(str(cov["from"])[:10]), date.fromisoformat(str(cov["through"])[:10])
        except (KeyError, ValueError):
            continue
        if through < start:
            continue
        out.append(
            {"from": start, "through": through, "open": s["opening_minor"], "close": s["closing_minor"], "file": bf}
        )
    out.sort(key=lambda s: (s["from"], s["through"], s["file"].name))
    # A label is the dates; when two statements would read the same, each carries its file name so they are told apart.
    seen: dict = {}
    for s in out:
        seen.setdefault(_dates_label(s), []).append(s)
    for label, group in seen.items():
        names = [os.path.basename(s["file"].name) for s in group]
        for s in group:
            if len(group) == 1:
                s["label"] = label
            else:
                shown = os.path.basename(s["file"].name) if len(set(names)) == len(names) else s["file"].name
                s["label"] = f"{label} ({shown})"
    return out


def _span(m: int) -> tuple:
    first_day = date(m // 12, m % 12 + 1, 1)
    return first_day, date.fromordinal(_first_of_next_month(first_day).toordinal() - 1)


def _dates_label(s: dict) -> str:
    a, b = s["from"].isoformat(), s["through"].isoformat()
    return f"statement {a}" if a == b else f"statement {a} to {b}"


def _stmt_label(s: dict) -> str:
    return s.get("label") or _dates_label(s)


def _closing_label(s: dict) -> str:
    if s["from"] == s["through"]:
        return f"the last statement's closing balance ({s['through'].isoformat()})"
    return f"{_stmt_label(s)}'s closing balance"


def _named(s: dict) -> str:
    """The label with its file name, whatever the label already says."""
    label = _stmt_label(s)
    return label if label.endswith(")") else f"{label} ({os.path.basename(s['file'].name)})"


def _opens_text(s: dict, what: str, amount: int) -> str:
    """'statement D opens 40.00 above statement E's closing': what the later statement's opening is, against `what`."""
    return f"{_stmt_label(s)} opens {format_amount(abs(amount))} {'above' if amount > 0 else 'below'} {what}"


def _chain_facts(m: int, chain: list):
    """What the chained statements show about month m, or None when none of them touches it. Keys: hit (statements touching the month), first, last, before (the statement before the
    first), end ('stated', 'confirmed', 'computed' or 'fail'), end_next, end_note, problems (mismatches and overlaps
    in this month, as note text), mismatch (True when one is a balance mismatch), gaps (days with no statement)."""
    f, l = _span(m)
    hit = [s for s in chain if s["from"] <= l and s["through"] >= f]
    if not hit:
        return None
    at = {id(s): i for i, s in enumerate(chain)}
    in_hit = {id(s) for s in hit}
    problems: list = []
    mismatch = False
    # Pairs inside the month. The first link (the statement before the first one, --opening, or the month before's
    # closing) is checked by the caller, which knows where the month's opening came from; the end link is checked here.
    for i in range(1, len(chain)):
        p, s = chain[i - 1], chain[i]
        if id(p) not in in_hit or id(s) not in in_hit or s["from"] < f:
            continue
        if s["from"] <= p["through"]:
            problems.append(f"{_named(s)} and {_named(p)} cover the same days")
            mismatch = True
        elif s["open"] != p["close"]:
            problems.append(_opens_text(s, f"{_stmt_label(p)}'s closing", s["open"] - p["close"]))
            mismatch = True
    last = hit[-1]
    nxt = chain[at[id(last)] + 1] if at[id(last)] + 1 < len(chain) else None
    end, end_note = "stated", ""
    if last["through"] > l:
        end = "computed"
    elif last["through"] < l:
        if nxt is not None and nxt["open"] == last["close"]:
            end = "confirmed"
        else:
            # The month's closing cannot be shown. When a later statement opens elsewhere than the last closing, that
            # break is named with the days no statement covers (never a roll-forward that differs by nothing).
            end = "fail"
            start_gap = date.fromordinal(last["through"].toordinal() + 1)
            end_note = f"no statement covers {start_gap.isoformat()} to {l.isoformat()} at the end of the month"
            if nxt is not None:
                end_note += "; " + _opens_text(nxt, f"{_stmt_label(last)}'s closing", nxt["open"] - last["close"])
    gaps = []
    day = f
    while day <= l:
        if not any(s["from"] <= day <= s["through"] for s in hit):
            gaps.append(day.isoformat())
        day = date.fromordinal(day.toordinal() + 1)
    before = chain[at[id(hit[0])] - 1] if at[id(hit[0])] > 0 else None
    return {
        "hit": hit,
        "first": hit[0],
        "last": last,
        "before": before,
        "end": end,
        "end_next": nxt,
        "end_note": end_note,
        "problems": problems,
        "mismatch": mismatch,
        "gaps": gaps,
    }


def _label(idx: int) -> str:
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def _parse_month(text: str, flag: str) -> int:
    m = re.fullmatch(r"(\d{4})-(\d{2})", str(text))
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise CashError(f"{flag} {text!r}: give a month as YYYY-MM")
    return month_index(int(m.group(1)), int(m.group(2)))


def _fiscal_year(idx: int, fye: int) -> int:
    year, month = idx // 12, idx % 12 + 1
    return year if fye == 12 or month <= fye else year + 1


def _fy_months(fy: int, fye: int) -> list:
    last = month_index(fy, fye)
    return list(range(last - 11, last + 1))


# ----- the computation -------------------------------------------------------------------------------------------------


def _formats(bank_files) -> list:
    """The formats of the statement files that name an account (the first word of the header's coverage source:
    BAI2, camt.053, OFX), in the order met."""
    out: list = []
    for bf in bank_files:
        for s in bf.statements:
            if isinstance(s, dict) and s.get("account"):
                source = str((s.get("coverage") or {}).get("source") or "").split()
                word = source[0] if source else os.path.splitext(bf.name)[1].lstrip(".").upper()
                if word and word not in out:
                    out.append(word)
    return out


def _one_account(bank_files) -> list:
    """One account per run: bank files whose headers name more than one account are refused, naming files and accounts.
    (Several accounts are not read in this release; no other account's lines are ever counted.) Returns the formats of
    the files that name the account."""
    seen: dict = {}
    for bf in bank_files:
        for s in bf.statements:
            account = s.get("account") if isinstance(s, dict) else None
            if account is None or str(account) == "":
                continue
            names = seen.setdefault(str(account), [])
            if bf.name not in names:
                names.append(bf.name)
    if len(seen) > 1:
        shown = "; ".join(f"account {a!r} in {', '.join(names)}" for a, names in seen.items())
        raise CashError(
            f"the bank files name more than one account ({shown}); give the files of one account per run; "
            "the same account may be written differently by two formats (Ingest masks them differently); "
            "run one format per account"
        )
    return _formats(bank_files)


def _no_balance_why(m: int, bank_files) -> str:
    """Why a month a statement covers whole has no closing balance: a balance that was read but not its opening is said
    so (the statement cannot be chained), else the balance was not read."""
    got = [s for bf in bank_files if bf.kind == "statement" for s in bf.statements if statement_month(s) == m]
    if len(got) == 1 and _is_minor(got[0].get("closing_minor")) and not _is_minor(got[0].get("opening_minor")):
        return "statement opening not read"
    return "statement balance not read"


def _books_lines(items: list, account: str, kinds: dict) -> list:
    out = []
    for n, i in enumerate(items):
        rec = i.get("record") or {}
        if rec.get("type") != "ledger_line":
            continue
        name = rec.get("account")
        if name != account and name not in kinds:
            raise CashError(f"account {name!r} in the books is named by neither --map nor --accounts")
        day = str(rec.get("day") or "")[:10]
        try:
            d = date.fromisoformat(day)
        except ValueError:
            d = None
        out.append(
            {
                "account": name,
                "day": d,
                "minor": int(rec["amount_minor"]),
                "currency": (rec.get("currency") or "USD").upper(),
                "file": str(i.get("file") or "books"),
                "line": i.get("line"),
                "order": n,
            }
        )
    return out


def _classify(desc: str, minor: int, rules, where: str) -> str:
    low = desc.casefold()
    deposit = minor >= 0
    for match, cls in rules:
        if match.casefold() in low:
            fits = DEPOSIT_CLASSES if deposit else WITHDRAWAL_CLASSES
            if cls not in fits:
                raise CashError(
                    f"--classify rule match {match!r} class {cls!r} does not fit a "
                    f"{'deposit' if deposit else 'withdrawal'} ({where}, {desc!r})"
                )
            return cls
    return "revenue" if deposit else "expense"


def _empty() -> dict:
    return {"dep": 0, "wd": 0, "nonrev": 0, "nonexp": 0, "rev": 0, "exp": 0, "bcash": 0, "bank_lines": 0}


def compute(
    books_items: list,
    bank_files: list,
    *,
    account: str,
    start: str,
    end: str,
    opening_minor=None,
    kinds: dict,
    rules=(),
    tax=None,
    fiscal_year_end: int = 12,
    one_sided: list | None = None,
) -> dict:
    """The proof of cash. bank_files are cash_read.BankFile entries (name, kind, records, statements: the `statements`
    entries of the file's Ingest header line, closing_minor and coverage); books_items are Ingest's items. `one_sided`
    is the one-sided transactions of the ledgers' Ingest head lines (ledger_head.one_sided): the cash proof measures
    the bank side, so it uses them as they stand and lists their rows in its notes."""
    first, last = _parse_month(start, "--from"), _parse_month(end, "--to")
    if first > last:
        raise CashError(f"--from {start} is after --to {end}")
    if last - first + 1 > MAX_MONTHS:
        raise CashError(f"--from {start} to --to {end} is {last - first + 1} months; the most is {MAX_MONTHS}")
    if not isinstance(fiscal_year_end, int) or not 1 <= fiscal_year_end <= 12:
        raise CashError(f"--fiscal-year-end {fiscal_year_end!r}: give a month from 1 to 12")
    fye = fiscal_year_end
    notes: list = []
    formats = _one_account(bank_files)
    if len(formats) > 1:
        notes.append(
            f"bank files of different formats ({', '.join(formats)}) are matched to one account by the last four "
            "digits only"
        )

    books = _books_lines(books_items, account, kinds)
    if not any(b["account"] == account for b in books):
        names = sorted({str(b["account"]) for b in books})
        raise CashError(f"no account {account!r} in the books; the ledger has {', '.join(names) or 'no lines'}")
    undated = [b for b in books if b["day"] is None]
    # An undated line in the bank account or in a revenue or expense account would leave money uncounted while a month
    # or year still ties: refused, naming the line. Undated lines in "other" accounts touch no measure: a note.
    for b in undated:
        if b["account"] == account or kinds.get(b["account"]) in ("revenue", "expense"):
            raise CashError(
                f"{b['file']} line {b['line']}: books line in {b['account']!r} has no readable date; "
                "a line with no date cannot be put in a month"
            )
    books = [b for b in books if b["day"] is not None]

    bank_items = [r for bf in bank_files for r in bf.records]
    txns, merged = recurring.dedupe(list(bank_items))
    by_where = {}
    for r in bank_items:
        by_where.setdefault(recurring._where(r), r)
    currencies = {b["currency"] for b in books} | {t.currency for t in txns}
    if len(currencies) > 1:
        raise CashError(f"more than one currency in the files ({', '.join(sorted(currencies))}); give one currency")
    if currencies and money.exponent(next(iter(currencies))) != 2:
        raise CashError(f"currency {next(iter(currencies))}: only two-decimal currencies are read")

    data: dict = {m: _empty() for m in range(first, last + 1)}
    lines: list = []
    bank_out = books_out = 0

    for t in sorted(txns, key=lambda t: (t.day, t.where)):
        idx = month_index(t.day.year, t.day.month)
        if idx not in data:
            bank_out += 1
            continue
        cls = _classify(t.raw, t.minor, rules, t.where)
        d = data[idx]
        d["bank_lines"] += 1
        if t.minor >= 0:
            d["dep"] += t.minor
            if cls != "revenue":
                d["nonrev"] += t.minor
        else:
            d["wd"] += -t.minor
            if cls != "expense":
                d["nonexp"] += -t.minor
        rec = by_where.get(t.where)
        lines.append(
            {
                "file": getattr(rec, "file", t.where),
                "line": getattr(rec, "line", None),
                "date": t.day.isoformat(),
                "amount_minor": t.minor,
                "month": _label(idx),
                "class_or_kind": cls,
            }
        )

    for b in sorted(books, key=lambda b: (b["day"], b["order"])):
        kind = "bank" if b["account"] == account else kinds[b["account"]]
        if kind == "bank" and b["account"] != account:
            kind = "other"
        idx = month_index(b["day"].year, b["day"].month)
        if idx not in data:
            books_out += 1
            continue
        d = data[idx]
        if b["account"] == account:
            d["bcash"] += b["minor"]
        elif kind == "revenue":
            d["rev"] += -b["minor"]
        elif kind == "expense":
            d["exp"] += b["minor"]
        else:
            continue
        lines.append(
            {
                "file": b["file"],
                "line": b["line"],
                "date": b["day"].isoformat(),
                "amount_minor": b["minor"],
                "month": _label(idx),
                "class_or_kind": kind,
            }
        )

    if bank_out or books_out:
        notes.append(
            f"{bank_out} bank line(s) and {books_out} books line(s) dated outside {start} to {end} were left out"
        )
    if undated:
        notes.append(f"{len(undated)} books line(s) in other accounts have no date and were left out")
    if merged:
        notes.append(f"{len(merged)} overlapping bank line(s) merged")
    if one_sided:
        several = ledger_head.several_files(one_sided)
        named = "; ".join(
            f"{e['account']} {ledger_head.cite([(e, n) for n in e['rows']], several)}"
            + (f" ({', '.join(str(x) for x in (e['source'], e['date']) if x)})" if e["source"] or e["date"] else "")
            for e in one_sided
        )
        notes.append(
            f"{len(one_sided)} one-sided transaction(s) in the books (the other side is not in the ledger file), used "
            f"from the side that is shown: {named}"
        )

    balances = statement_closings([s for bf in bank_files if bf.kind == "statement" for s in bf.statements])

    # Covered months, by evidence only (a month between two covered months is not covered by being between them):
    # a statement file covers the months its header coverage spans whole (a statement with no lines still covers its
    # month); a bank CSV covers the months in which it holds at least one line (it cannot show an empty month).
    # A statement's lines never cover a month by themselves: a statement that covers part of a month (and cannot be
    # chained, for want of an opening balance) leaves the month not proved on every measure.
    stmt_files: dict = {}  # month -> statement files that cover it whole, or whose chain touches it
    stmt_lines: dict = {}  # month -> statement files holding a line in it (for the CSV mix check only)
    csv_files: dict = {}  # month -> CSV files holding a line in it
    for bf in bank_files:
        if bf.kind == "statement":
            for s in bf.statements:
                idx = statement_month(s)
                if idx in data:
                    stmt_files.setdefault(idx, []).append(bf.name)
        for r in bf.records:
            idx = month_index(r.occurred_on.year, r.occurred_on.month)
            if idx in data:
                (stmt_lines if bf.kind == "statement" else csv_files).setdefault(idx, []).append(bf.name)
    # Statement chains: a month no single statement covers whole, but the statements with stated openings and closings
    # touch (daily BAI2, weekly camt.053), is judged by chaining them on balances (see _chain_facts).
    chain = chain_statements(bank_files)
    whole = {statement_month(s) for bf in bank_files if bf.kind == "statement" for s in bf.statements}
    facts: dict = {}
    for m in range(first, last + 1):
        if m in whole or not chain:
            continue
        got = _chain_facts(m, chain)
        if got is not None:
            facts[m] = got
            stmt_files.setdefault(m, []).extend(s["file"].name for s in got["hit"])
    for m in sorted((set(stmt_files) | set(stmt_lines)) & set(csv_files)):
        both = [*stmt_files.get(m, []), *stmt_lines.get(m, [])]
        raise CashError(
            f"month {_label(m)} has bank lines from a CSV ({', '.join(dict.fromkeys(csv_files[m]))}) and from a "
            f"statement file ({', '.join(dict.fromkeys(both))}); give one kind of file for each month"
        )
    covered = set(stmt_files) | set(csv_files)
    no_opening = {bf.name for bf in bank_files if any(not _is_minor(s.get("opening_minor")) for s in bf.statements)}
    lonely = sorted(m for m in stmt_lines if m not in covered and no_opening & set(stmt_lines[m]))
    if lonely:
        names = ", ".join(dict.fromkeys(n for m in lonely for n in stmt_lines[m] if n in no_opening))
        notes.append(
            f"statement opening not read in {names}: a statement that covers part of a month cannot be chained "
            f"without it, so {', '.join(_label(m) for m in lonely)} not proved"
        )

    # Month by month, the roll-forward chain. A month's opening is never derived from its own lines: --opening for the
    # first month (else the statement balance of the month before it), then the previous month's closing, which is its
    # statement balance, or for a CSV month the closing computed from its opening.
    close_at: dict = {}
    close_why: dict = {}
    close_label: dict = {}  # month -> what its closing is, to name a break at the next month's first link
    for m in range(first, last + 1):
        d = data[m]
        label = _label(m)
        d["m"] = m
        d["src"] = "statement" if m in stmt_files else "csv" if m in csv_files else None
        d["stmt"] = balances.get(m) if d["src"] == "statement" else None
        d["open"], d["open_src"], d["root"], d["open_why"] = None, None, None, ""
        d["open_label"], d["open_note"] = "", ""
        fa = facts.get(m)
        d["chain"] = fa
        if m == first:
            if opening_minor is not None:
                d["open"], d["open_src"], d["root"] = opening_minor, "given", "--opening"
                d["open_label"] = "--opening"
            elif balances.get(m - 1) is not None:
                d["open"], d["open_src"] = balances[m - 1], "statement"
                d["root"] = d["open_label"] = f"the {_label(m - 1)} statement balance"
            else:
                d["open_why"] = (
                    f"opening balance not known: no --opening was given and no statement gives the balance at "
                    f"the end of {_label(m - 1)}"
                )
        else:
            before = data[m - 1]
            if close_at[m - 1] is not None:
                d["open"] = close_at[m - 1]
                stated = before["src"] == "statement" and not before.get("close_computed")
                d["open_src"] = "statement" if stated else "computed"
                d["root"] = f"the {_label(m - 1)} statement balance" if stated else before["root"]
                d["open_note"] = f"opening computed in {_label(m - 1)}"
                d["open_label"] = close_label[m - 1]
            else:
                d["open_why"] = f"opening balance not known: {close_why[m - 1]}"
        if fa is not None:
            # The first link of the month: its first statement against where the opening came from. A statement that
            # started in an earlier month never gives its own opening as the month's: the month opens at that opening
            # plus the statement's entries dated before the month (computed, never a stated balance).
            one, prior, first_day = fa["first"], fa["before"], _span(m)[0]
            eff = one["open"]
            if one["from"] < first_day:
                eff += sum(r.amount_minor for r in one["file"].records if r.occurred_on < first_day)
            if d["open"] is None:
                if one["from"] < first_day:
                    d["open"], d["open_src"], d["open_why"] = eff, "computed", ""
                    d["root"] = _stmt_label(one)
                    d["open_note"] = (
                        f"opening computed from {_stmt_label(one)}: its opening plus its entries dated before the month"
                    )
                elif one["from"] == first_day or (prior is not None and prior["close"] == one["open"]):
                    # Starts on the first day, or the statement before it confirms its opening across the edge.
                    d["open"], d["open_src"], d["open_why"] = one["open"], "statement", ""
                    d["root"] = f"{_stmt_label(one)}'s opening"
                else:
                    a, b = first_day, date.fromordinal(one["from"].toordinal() - 1)
                    d["edge_fail"] = f"no statement covers {a.isoformat()} to {b.isoformat()} at the start of the month"
                    if prior is not None:
                        d["edge_fail"] += "; " + _opens_text(
                            one, f"{_stmt_label(prior)}'s closing", one["open"] - prior["close"]
                        )
            elif eff != d["open"]:
                what = d["open_label"] or "the month's opening"
                if one["from"] < first_day:
                    amount = format_amount(abs(eff - d["open"]))
                    text = (
                        f"{_stmt_label(one)}: its opening plus its entries dated before the month is {amount} "
                        f"{'above' if eff > d['open'] else 'below'} {what}"
                    )
                else:
                    text = _opens_text(one, what, eff - d["open"])
                fa["problems"].insert(0, text)
                fa["mismatch"] = True
        close_at[m], close_why[m] = None, ""
        if fa is not None:
            d["close_computed"] = False
            if d.get("edge_fail") is None and fa["end"] == "fail":
                d["edge_fail"] = fa["end_note"]
            lst = fa["last"]
            if d.get("edge_fail"):
                close_why[m] = d["edge_fail"]
                d["stmt_why"] = d["edge_fail"]
            elif fa["end"] == "computed":
                # The statement's opening plus its entries dated up to the month's end (those before the month too,
                # when the statement started earlier): its closing on the month's last day.
                upto = [r for r in lst["file"].records if r.occurred_on <= _span(m)[1]]
                close_at[m] = lst["open"] + sum(r.amount_minor for r in upto)
                d["close_computed"] = True
                d["close_value"] = close_at[m]
                d["root"] = _stmt_label(lst)
                d["stmt_why"] = f"closing computed from {_stmt_label(lst)}"
                close_label[m] = f"the closing computed from {_stmt_label(lst)}"
            else:
                close_at[m] = d["stmt"] = lst["close"]
                close_label[m] = f"{_stmt_label(lst)}'s closing"
        elif d["src"] is None:
            close_why[m] = f"{label} is not covered by the bank files"
        elif d["src"] == "statement":
            close_at[m] = d["stmt"]
            close_label[m] = f"the {label} statement balance"
            if d["stmt"] is None:
                close_why[m] = f"{label} has no statement balance read"
                d["stmt_why"] = _no_balance_why(m, bank_files)
        elif d["open"] is not None:
            close_at[m] = d["open"] + d["dep"] - d["wd"]
            close_label[m] = f"the closing computed in {label}"
        else:
            close_why[m] = f"{label} has no closing balance, its opening balance is not known"

    def roll(period: str, ds: list) -> dict:
        """The bank roll-forward of one month (ds has one entry) or of a whole period (the entries of its months).
        A period never ties when a month in it has a balance break: it differs, naming the months."""
        row = roll_rows(period, ds)
        broken = [_label(d["m"]) for d in ds if d.get("chain") is not None and d["chain"]["mismatch"]]
        if len(ds) > 1 and broken and row["state"] in ("ties", "computed"):
            row["state"] = "differs"
            row["note"] += f"; balance break in {', '.join(broken)}"
        return row

    def roll_rows(period: str, ds: list) -> dict:
        first_d, last_d = ds[0], ds[-1]
        dep, wd = sum(d["dep"] for d in ds), sum(d["wd"] for d in ds)
        measure = "bank roll-forward"
        if len(ds) == 1 and first_d.get("chain") is not None:
            return _chain_roll(period, first_d)
        if last_d["src"] == "statement":
            if last_d["stmt"] is None:
                return _blank(period, measure, last_d.get("stmt_why") or "statement balance not read")
            if first_d["open"] is None:
                return _blank(period, measure, first_d["open_why"])
            if first_d["open_src"] == "computed" and len(ds) > 1:
                return _blank(period, measure, "the period opens at a closing computed from CSV lines, not a statement")
            opening = first_d["open"]
            return _two(
                period,
                measure,
                opening + dep - wd,
                last_d["stmt"],
                f"opening {format_amount(opening)} deposits {format_amount(dep)} withdrawals {format_amount(wd)}; "
                "second column is the statement's ledger balance",
            )
        if first_d["open"] is None:
            return _blank(period, measure, first_d["open_why"])
        opening = first_d["open"]
        return {
            "period": period,
            "measure": measure,
            "first": opening + dep - wd,
            "second": None,
            "difference": None,
            "note": f"opening {format_amount(opening)} deposits {format_amount(dep)} withdrawals "
            f"{format_amount(wd)}; no statement balance; closing computed from {first_d['root']}",
            "state": "computed",
        }

    def measures(period: str, ds: list, ok: bool, own: bool = False) -> list:
        # A chain month whose first or last edge no statement shows is not proved in every measure, naming the edge.
        # A period (own=True) computes its own figures from its months' sums even then; period_rows judges the states.
        why = [] if own else [(d["m"], d["edge_fail"]) for d in ds if d.get("edge_fail")]
        if not ok or why:
            note = NOT_COVERED if not why else (why[0][1] if len(ds) == 1 else f"{_label(why[0][0])}: {why[0][1]}")
            note = note if not why else f"{note}; {NOT_COVERED}"
            return [_blank(period, name, note) for name in ("bank roll-forward", *OTHER_MEASURES)]
        sums = {k: sum(d[k] for d in ds) for k in ("dep", "wd", "nonrev", "nonexp", "rev", "exp", "bcash")}
        return [
            roll(period, ds),
            _two(
                period,
                "receipts",
                sums["dep"] - sums["nonrev"],
                sums["rev"],
                f"non-revenue deposits {format_amount(sums['nonrev'])}",
            ),
            _two(
                period,
                "disbursements",
                sums["wd"] - sums["nonexp"],
                sums["exp"],
                f"non-expense withdrawals {format_amount(sums['nonexp'])}",
            ),
            _two(period, "books cash", sums["dep"] - sums["wd"], sums["bcash"], ""),
        ]

    def period_rows(label: str, months: list) -> list:
        """The four measures of a fully covered period. Receipts, disbursements and books cash keep the period's own
        sums (a timing difference that reverses inside the period ties) and the note names every month inside it that
        differs. A month not proved makes the measure not proved, unless the period's own figure differs. The bank
        roll-forward is strict: a month that differs makes the period differ, offsetting months included."""
        ds = [data[m] for m in months]
        lost = [_label(m) for m in months if data[m].get("edge_fail")]
        base = measures(label, ds, True, own=True)
        out = []
        for i, name in enumerate(("bank roll-forward", *OTHER_MEASURES)):
            mrows = [(m, monthly[m][i]) for m in months]
            differ = [(m, r) for m, r in mrows if r["state"] == "differs"]
            row = dict(base[i])
            if i == 0:
                if differ and lost:
                    names = ", ".join(_label(m) for m, _r in differ)
                    row = {"period": label, "measure": name, "first": None, "second": None}
                    row["difference"] = sum(r["difference"] or 0 for _m, r in differ)
                    row["note"] = f"differs in {names}; not proved: {', '.join(lost)}"
                    row["state"] = "differs"
                elif lost:
                    row = _blank(label, name, f"not proved: {', '.join(lost)}")
                elif differ and row["state"] != "differs":
                    names = ", ".join(_label(m) for m, _r in differ)
                    row["state"] = "differs"
                    row["difference"] = sum(r["difference"] or 0 for _m, r in differ)
                    row["note"] = f"{row['note']}; differs in {names}" if row["note"] else f"differs in {names}"
            else:
                if lost and row["state"] != "differs":
                    row = _blank(label, name, f"not proved: {', '.join(lost)}")
                else:
                    said = [f"{_label(m)} {name} differs by {_printed(r['difference'])}" for m, r in differ]
                    if lost:  # the period's own figure differs and wins, but a month not proved is never hidden
                        said.append(f"not proved: {', '.join(lost)}")
                    row["note"] = "; ".join(([row["note"]] if row["note"] else []) + said)
            out.append(row)
        return out

    rows: list = []
    monthly: dict = {}
    for m in range(first, last + 1):
        got = measures(_label(m), [data[m]], m in covered)
        monthly[m] = got
        rows += got

    # Periods: every fiscal year touched, then the trailing 12 months ending --to.
    fys = sorted({_fiscal_year(m, fye) for m in range(first, last + 1)})
    periods = [(f"FY{fy}", _fy_months(fy, fye)) for fy in fys]
    periods.append((f"TTM {_label(last)}", list(range(last - 11, last + 1))))
    period_info: dict = {}
    for label, months in periods:
        have = [m for m in months if m in covered]
        full = len(have) == 12
        period_info[label] = (months, have, full)
        if full:
            rows += period_rows(label, months)
        else:
            labels = {_label(m) for m in months}
            differing = "".join(
                f"; {r['period']} {r['measure']} differs by {_printed(r['difference'])}"
                for r in rows
                if r["period"] in labels and r["state"] == "differs"
            )
            rows.append(
                {
                    "period": label,
                    "measure": "all measures",
                    "first": None,
                    "second": None,
                    "difference": None,
                    "note": f"{len(have)} of 12 months{differing}",
                    "state": "not proved",
                }
            )

    # The tax return.
    tax_rows_for: dict = {}
    extra_notes: list = []
    for t in tax or []:
        tax_rows_for.setdefault(t["fiscal_year"], {})[t["line"]] = t["amount_minor"]
    for fy in sorted(tax_rows_for):
        label = f"FY{fy}"
        months, have, full = period_info.get(label) or (_fy_months(fy, fye), [], False)
        if label not in period_info:
            have = [m for m in months if m in covered and m in data]
            full = len(have) == 12
        figures = tax_rows_for[fy]
        if full:
            ds = [data[m] for m in months]
            dep = sum(d["dep"] - d["nonrev"] for d in ds)
            rev = sum(d["rev"] for d in ds)
            exp = sum(d["exp"] for d in ds)
        # The optional lines get no row of their own: Quarter has no figure to compare them with. They are shown in the
        # note of the year's tax rows (or in the run's notes when the year has no main tax line) and never change the
        # exit code.
        also = "; ".join(
            f"return also states {line} {format_amount(figures[line])}"
            for line in OPTIONAL_TAX_LINES
            if line in figures
        )
        first_tax_row = len(rows)
        for line in MAIN_TAX_LINES:
            if line not in figures:
                continue
            ret = figures[line]
            if not full:
                rows.append(
                    {
                        "period": label,
                        "measure": f"tax {line}",
                        "first": None,
                        "second": None,
                        "difference": None,
                        "note": f"{len(have)} of 12 months",
                        "state": "not proved",
                    }
                )
            elif line == "gross_receipts":
                rows.append(
                    _two(
                        label,
                        "tax gross_receipts vs bank",
                        ret,
                        dep,
                        "first column is the return; second the year's revenue deposits",
                    )
                )
                rows.append(
                    _two(
                        label,
                        "tax gross_receipts vs books",
                        ret,
                        rev,
                        "first column is the return; second the year's books revenue",
                    )
                )
            elif line == "total_deductions":
                rows.append(
                    _two(
                        label,
                        "tax total_deductions vs books",
                        ret,
                        exp,
                        "first column is the return; second the year's books expenses",
                    )
                )
        if also:
            if len(rows) > first_tax_row:
                for r in rows[first_tax_row:]:
                    r["note"] = f"{r['note']}; {also}" if r["note"] else also
            else:
                extra_notes.append(f"{label}: {also}")

    return {
        "format": FORMAT,
        "rows": rows,
        "lines": lines,
        "notes": notes + extra_notes,
        "summary": _summary(account, start, end, first, last, monthly, periods, period_info, rows),
        "all_tie": all(r["state"] == "ties" for r in rows),
    }


def _chain_roll(period: str, d: dict) -> dict:
    """The bank roll-forward of a month judged by chaining its statements (see _chain_facts). Its closing is the last
    statement's, confirmed by the next statement's opening when no statement covers the month's last days, or computed
    from the statement that spans the month's end (its opening plus its entries dated in the month; never `ties`)."""
    measure = "bank roll-forward"
    if d["open"] is None:
        return _blank(period, measure, d["open_why"])
    fa, last = d["chain"], d["chain"]["last"]
    opening = d["open"]
    first = opening + d["dep"] - d["wd"]
    parts = [
        f"opening {format_amount(opening)} deposits {format_amount(d['dep'])} withdrawals {format_amount(d['wd'])}"
    ]
    if d["open_src"] == "computed":
        parts.append(d["open_note"])
    if fa["end"] == "computed":
        parts.append(f"closing computed from {_stmt_label(last)}: its opening plus its entries dated in the month")
        closing = d["close_value"]
    else:
        closing = last["close"]
        parts.append(f"second column is {_closing_label(last)}")
        if fa["end"] == "confirmed":
            parts.append(f"confirmed by {_stmt_label(fa['end_next'])}'s opening")
    parts += fa["problems"]
    if fa["gaps"]:
        parts.append("no statement on " + " ".join(fa["gaps"]))
    note = "; ".join(parts)
    if fa["end"] == "computed" and first == closing and not fa["mismatch"]:
        return {
            "period": period,
            "measure": measure,
            "first": first,
            "second": None,
            "difference": None,
            "note": note,
            "state": "computed",
        }
    row = _two(period, measure, first, closing, note)
    if row["state"] == "ties" and fa["mismatch"]:
        row["state"] = "differs"
    elif row["state"] == "ties" and d["open_src"] == "computed":
        row["state"] = "computed"
    return row


def _blank(period: str, measure: str, note: str) -> dict:
    return {
        "period": period,
        "measure": measure,
        "first": None,
        "second": None,
        "difference": None,
        "note": note,
        "state": "not proved",
    }


def _printed(minor) -> str:
    """A difference as its row prints it (nothing when the row has none)."""
    return "" if minor is None else format_amount(minor)


def _two(period: str, measure: str, first: int, second: int, note: str) -> dict:
    diff = first - second
    return {
        "period": period,
        "measure": measure,
        "first": first,
        "second": second,
        "difference": diff,
        "note": note,
        "state": "ties" if diff == 0 else "differs",
    }


def _summary(account, start, end, first, last, monthly, periods, period_info, rows) -> str:
    n = last - first + 1

    def count(measure):
        return sum(1 for m in monthly for r in monthly[m] if r["measure"] == measure and r["state"] == "ties")

    head = (
        f"{account}, {start} to {end}: receipts tie in {count('receipts')} of {n} months, "
        f"disbursements tie in {count('disbursements')} of {n}, books cash ties in {count('books cash')} of {n}, "
        f"bank roll-forward ties in {count('bank roll-forward')} of {n}"
    )
    parts = []
    for label, _months in periods:
        if not label.startswith("FY"):
            continue
        _, have, full = period_info[label]
        year = label[2:]
        if not full:
            parts.append(f"fiscal year {year} not proved ({len(have)} of 12 months)")
        else:
            # Ties only when every row of the year ties; a computed closing is not a difference, and is said so.
            states = [r["state"] for r in rows if r["period"] == label]
            unproved = states.count("not proved")
            if "differs" in states:
                parts.append(f"fiscal year {year} differs")
            elif unproved:
                parts.append(f"fiscal year {year} not proved ({unproved} of {len(states)} rows not proved)")
            else:
                parts.append(f"fiscal year {year} ties" + (" (closing computed)" if "computed" in states else ""))
            rolled = [r["state"] for r in rows if r["period"] == label and r["measure"] == "bank roll-forward"]
            if rolled:
                parts.append(f"fiscal year {year} bank roll-forward {rolled[0]}")
    for r in rows:
        if r["measure"].startswith("tax ") and r["state"] == "differs":
            parts.append(f"{r['period']} {r['measure']} differs by {format_amount(r['difference'])}")
    return head + ("; " + "; ".join(parts) if parts else "") + "."


def rows_for_csv(rows: list) -> list:
    """Each row as the strings answer-key.csv shows (no header row; COLUMNS names the columns)."""

    def amt(v):
        return "" if v is None else format_amount(v)

    return [
        [r["period"], r["measure"], amt(r["first"]), amt(r["second"]), amt(r["difference"]), r["note"], r["state"]]
        for r in rows
    ]
