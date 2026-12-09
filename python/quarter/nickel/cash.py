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

Periods: every fiscal year the months touch, then the trailing 12 months ending --to. A period whose 12 months are all
covered by the bank files gets the four measures; any other gets one `all measures` row, not proved, "N of 12 months".
The tax return's lines are compared per fully covered fiscal year (return minus Quarter's figure).

Bank lines are Quarter Ingest records (as books-bank reads them); books lines are Ingest's raw items. Amounts stay in
integer minor units. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from quarter import money
from quarter.nickel import recurring

FORMAT = "quarter-proofs-cash/1"
COLUMNS = ("period", "measure", "first", "second", "difference", "note", "state")
LINE_COLUMNS = ("file", "line", "date", "amount_minor", "month", "class_or_kind")

KINDS = ("bank", "revenue", "expense", "other")
DEPOSIT_CLASSES = ("revenue", "transfer", "loan", "owner", "refund_received", "other_in")
WITHDRAWAL_CLASSES = ("expense", "transfer", "loan_payment", "owner_draw", "asset", "tax_payment", "other_out")
TAX_LINES = ("gross_receipts", "total_deductions", "returns_allowances", "cost_of_goods_sold")
MAX_MONTHS = 36

REVENUE_TYPES = ("income", "other income")
EXPENSE_TYPES = ("cost of goods sold", "expense", "expenses", "other expense")
NOT_COVERED = "month not covered by the bank files"


class CashError(ValueError):
    """Bad input; the message names the thing refused."""


# ----- money -----------------------------------------------------------------------------------------------------------


def format_amount(minor: int) -> str:
    """Minor units as the answer keys write them: 1234.56, -1125.00, no thousands separator."""
    sign = "-" if minor < 0 else ""
    whole, cents = divmod(abs(int(minor)), 100)
    return f"{sign}{whole}.{cents:02d}"


def parse_amount(text: str, what: str = "amount") -> int:
    """'1,234.56' or '-12.5' to minor units; more than two decimals is refused, never rounded."""
    raw = str(text).strip().replace(",", "").replace("$", "")
    try:
        value = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise CashError(f"{what} {str(text)!r}: not an amount") from None
    if not value.is_finite() or value != value.quantize(Decimal("0.01")):
        raise CashError(f"{what} {str(text)!r}: give an amount with at most two decimals")
    return int(value.scaleb(2))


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
_KV = re.compile(r'^(match|class)\s*=\s*"((?:[^"\\]|\\["\\])*)"\s*(#.*)?$')


def read_classify(text: str) -> list:
    """--classify: [[rule]] tables with `match` and `class` strings, to [(match, class)] in file order.

    A strict reader of exactly that shape (no tomllib on the 3.9 floor): anything else is refused with its line."""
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
        if not kv or cur is None:
            raise CashError(f'--classify line {n}: {s!r} is not [[rule]], match = "TEXT" or class = "CLASS"')
        key, value = kv.group(1), re.sub(r"\\(.)", r"\1", kv.group(2))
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
        cov = s.get("coverage") if isinstance(s, dict) else None
        if isinstance(closing, bool) or not isinstance(closing, int) or not isinstance(cov, dict):
            continue
        try:
            start, through = date.fromisoformat(str(cov["from"])[:10]), date.fromisoformat(str(cov["through"])[:10])
        except (KeyError, ValueError):
            continue
        following = _first_of_next_month(start)
        last_day = date.fromordinal(following.toordinal() - 1)
        if start.day != 1 or through not in (last_day, following):
            continue
        idx = month_index(start.year, start.month)
        if idx in found and found[idx] != closing:
            clash.add(idx)
        found[idx] = closing
    return {m: v for m, v in found.items() if m not in clash}


def month_index(year: int, month: int) -> int:
    return year * 12 + month - 1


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
    bank_items: list,
    *,
    account: str,
    start: str,
    end: str,
    opening_minor=None,
    kinds: dict,
    rules=(),
    tax=None,
    fiscal_year_end: int = 12,
    statements=(),
) -> dict:
    """The proof of cash. bank_items are Quarter Ingest records of the bank files, pooled; books_items are Ingest's items.

    statements are the `statements` entries of the bank files' Ingest header lines (closing_minor and coverage)."""
    first, last = _parse_month(start, "--from"), _parse_month(end, "--to")
    if first > last:
        raise CashError(f"--from {start} is after --to {end}")
    if last - first + 1 > MAX_MONTHS:
        raise CashError(f"--from {start} to --to {end} is {last - first + 1} months; the most is {MAX_MONTHS}")
    if not isinstance(fiscal_year_end, int) or not 1 <= fiscal_year_end <= 12:
        raise CashError(f"--fiscal-year-end {fiscal_year_end!r}: give a month from 1 to 12")
    fye = fiscal_year_end
    notes: list = []

    books = _books_lines(books_items, account, kinds)
    if not any(b["account"] == account for b in books):
        names = sorted({str(b["account"]) for b in books})
        raise CashError(f"no account {account!r} in the books; the ledger has {', '.join(names) or 'no lines'}")
    undated = [b for b in books if b["day"] is None]
    books = [b for b in books if b["day"] is not None]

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
        notes.append(f"{len(undated)} books line(s) have no date and were left out")
    if merged:
        notes.append(f"{len(merged)} overlapping bank line(s) merged")

    csv_only = bool(bank_items) and all(getattr(r, "kind", None) == "csv" for r in bank_items)
    balances = statement_closings(statements)

    # Covered months: from the first to the last month holding a bank line (a quiet month between two is covered).
    present = sorted(m for m, d in data.items() if d["bank_lines"])
    covered = set(range(present[0], present[-1] + 1)) & set(data) if present else set()

    # Month by month, the roll-forward chain.
    prev_closing = None
    for m in range(first, last + 1):
        d = data[m]
        d["open"] = d["closing"] = None
        if m in covered:
            # The opening is never derived from the month's own lines: --opening for the first month, then the
            # previous month's statement closing (a CSV month chains from the closing computed from --opening).
            if csv_only:
                opening = opening_minor if m == first else prev_closing
            else:
                opening = opening_minor if m == first else balances.get(m - 1)
                if opening is None and m == first:
                    opening = balances.get(m - 1)
            d["open"] = opening
            if opening is not None:
                d["closing"] = opening + d["dep"] - d["wd"]
        prev_closing = d["closing"]
        d["stmt"] = balances.get(m)

    def roll(period: str, dep: int, wd: int, opening, stmt, covered_all: bool, csv_mode: bool) -> dict:
        if not covered_all:
            return _blank(period, "bank roll-forward", NOT_COVERED)
        if stmt is not None:
            if opening is None:
                return _blank(
                    period,
                    "bank roll-forward",
                    "opening balance not known: no --opening and no earlier statement balance",
                )
            closing = opening + dep - wd
            return _two(
                period,
                "bank roll-forward",
                closing,
                stmt,
                f"opening {format_amount(opening)} deposits {format_amount(dep)} withdrawals {format_amount(wd)}; "
                "second column is the statement's ledger balance",
            )
        if not csv_mode:
            return _blank(period, "bank roll-forward", "statement balance not read")
        if opening is None:
            return _blank(period, "bank roll-forward", "no --opening, and an earlier month is not covered")
        closing = opening + dep - wd
        return {
            "period": period,
            "measure": "bank roll-forward",
            "first": closing,
            "second": None,
            "difference": None,
            "note": f"opening {format_amount(opening)} deposits {format_amount(dep)} withdrawals "
            f"{format_amount(wd)}; no statement balance; closing computed from --opening",
            "state": "computed",
        }

    def measures(period: str, ds: list, ok: bool, opening, stmt) -> list:
        sums = {k: sum(d[k] for d in ds) for k in ("dep", "wd", "nonrev", "nonexp", "rev", "exp", "bcash")}
        rows = [roll(period, sums["dep"], sums["wd"], opening, stmt, ok, csv_only)]
        if not ok:
            rows += [_blank(period, name, NOT_COVERED) for name in ("receipts", "disbursements", "books cash")]
            return rows
        rows.append(
            _two(
                period,
                "receipts",
                sums["dep"] - sums["nonrev"],
                sums["rev"],
                f"non-revenue deposits {format_amount(sums['nonrev'])}",
            )
        )
        rows.append(
            _two(
                period,
                "disbursements",
                sums["wd"] - sums["nonexp"],
                sums["exp"],
                f"non-expense withdrawals {format_amount(sums['nonexp'])}",
            )
        )
        rows.append(_two(period, "books cash", sums["dep"] - sums["wd"], sums["bcash"], ""))
        return rows

    rows: list = []
    monthly: dict = {}
    for m in range(first, last + 1):
        ds = [data[m]]
        got = measures(_label(m), ds, m in covered, data[m]["open"], data[m]["stmt"])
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
            o = data[months[0]]["open"]
            rows += measures(label, [data[m] for m in months], True, o, balances.get(months[-1]))
        else:
            rows.append(
                {
                    "period": label,
                    "measure": "all measures",
                    "first": None,
                    "second": None,
                    "difference": None,
                    "note": f"{len(have)} of 12 months",
                    "state": "not proved",
                }
            )

    # The tax return.
    tax_rows_for: dict = {}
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
        for line in TAX_LINES:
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
            else:
                rows.append(
                    {
                        "period": label,
                        "measure": f"tax {line}",
                        "first": ret,
                        "second": None,
                        "difference": None,
                        "note": "Quarter has no figure to compare with this line",
                        "state": "not proved",
                    }
                )

    return {
        "format": FORMAT,
        "rows": rows,
        "lines": lines,
        "notes": notes,
        "summary": _summary(account, start, end, first, last, monthly, periods, period_info, rows),
        "all_tie": all(r["state"] == "ties" for r in rows),
    }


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
        f"disbursements tie in {count('disbursements')} of {n}, books cash ties in {count('books cash')} of {n}"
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
            states = [
                r["state"]
                for r in rows
                if r["period"] == label and r["measure"] in ("receipts", "disbursements", "books cash")
            ]
            parts.append(f"fiscal year {year} " + ("ties" if all(s == "ties" for s in states) else "differs"))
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
