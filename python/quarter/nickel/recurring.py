# SPDX-License-Identifier: Apache-2.0
"""What recurs on a bank or card statement? Read one or more files once (through quarter.files, the quarter-ingest
reader), then group transactions by payee and answer, one row each:

  recurring      the same payee at a regular gap (weekly, monthly, quarterly or yearly), with a typical amount, when
                 it was last seen and when the next one is expected. 3 or more hits, or 2 for a yearly gap.
  price_rise     a recurring payee whose amount only ever rose; the first amount, the amount now and the whole change
                 are named, with every step between (10.00 to 12.00 to 15.00 is a 5.00 rise in two steps).
  variable       a recurring payee whose amount moves up and down by more than 20% (a utility, say); never a rise.
  new_recurring  a recurring, steady-amount payee first seen in the last cycle of the period, not at its start.
  refund         opposite-sign lines for a payee whose charges recur, totalled, each named with its amount and day;
                 never read as a price change or a new payee.
  duplicate      the same payee and amount, same direction, within 3 days; both lines are listed.
  fee            a line matching a fee rule (see fees.toml); the rule and the line are named.

Every answer says which way the money went: direction is "in" for a positive signed amount (pay, a refund) and "out"
for anything else (a charge, a fee), the sign spend uses for money in. amount_minor stays the size, never signed.

Every answer cites the file and line of every transaction it rests on. Overlapping statements are counted once: the
dedupe key is (date, signed amount, raw description with internal whitespace runs collapsed to one space), so two
downloads of the same line that differ only by whitespace still merge, and how many were merged is reported. The
dedupe is a multiset across files: each key keeps as many lines as the file holding the most of them, so real repeats
inside one statement (two same-day coffees, a genuine double charge) stay. No payload text is invented: a payee is the reader's counterparty name or description, run through a documented, model-free normaliser.
Standard library only; nothing leaves the machine.

PAYEE NORMALISATION (deterministic, in order, on the upper-cased counterparty name or description):
  1. fold to upper case;
  2. drop ISO dates (2026-11-01) and slash dates (11/02, 11/02/26);
  3. drop month-name dates (NOV 02, 02 NOV);
  4. drop card suffixes: masked PANs (XXXX1234, ****1234), ENDING 1234, CARD 1234;
  5. drop store numbers (#0421, STORE 0421);
  6. drop reference tokens (REF 1234, REF#1234, ID: 1234) and any bare run of 3+ digits;
  7. drop every remaining non-alphanumeric character;
  8. collapse runs of spaces and trim.
"""

from __future__ import annotations

import pkgutil
import re
from datetime import timedelta
from pathlib import Path
from statistics import median

from quarter import money

FORMAT = "quarter-proofs-recurring/1"
KINDS = ("recurring", "price_rise", "variable", "new_recurring", "refund", "duplicate", "fee")
DEFAULT_FEES = Path(__file__).resolve().parent / "fees.toml"

# A gap (in days) belongs to one cadence when it falls inside that band. A series is regular when every consecutive
# gap lands in the same band. Bands are deliberately wide enough for calendar drift (28-31 day months, leap years).
CADENCES = (
    ("weekly", 5, 9),
    ("biweekly", 12, 16),
    ("monthly", 26, 35),
    ("quarterly", 83, 99),
    ("yearly", 350, 380),
)
MIN_HITS = {"weekly": 3, "biweekly": 3, "monthly": 3, "quarterly": 3, "yearly": 2}
DUPLICATE_DAYS = 3
VARIABLE_FRACTION = 0.20  # amount swing, relative to the typical amount, above which a non-rising series is variable

_MONTHS = "JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC"
_STRIP = [
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),  # ISO date
    re.compile(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"),  # slash date
    re.compile(rf"\b(?:{_MONTHS})\s*\d{{1,2}}\b"),  # NOV 02
    re.compile(rf"\b\d{{1,2}}\s*(?:{_MONTHS})\b"),  # 02 NOV
    re.compile(r"\bX{2,}\d{2,}\b"),  # masked PAN XXXX1234
    re.compile(r"\*{2,}\d{2,}\b"),  # masked PAN ****1234
    re.compile(r"\bENDING\s*\d{2,}\b"),  # ENDING 1234
    re.compile(r"\bCARD\s*\d{3,}\b"),  # CARD 1234
    re.compile(r"#\s*\d+"),  # store number #0421
    re.compile(r"\bSTORE\s*\d+\b"),  # STORE 0421
    re.compile(r"\bREF[:#]?\s*\w+\b"),  # REF 1234 / REF#1234
    re.compile(r"\bID[:#]\s*\w+\b"),  # ID: 1234
    re.compile(r"\b\d{3,}\b"),  # bare reference digits
]


def normalise(text: str) -> str:
    """A payee string reduced to its stable part, by the documented rules above. Deterministic; no model."""
    s = (text or "").upper()
    for pat in _STRIP:
        s = pat.sub(" ", s)
    s = re.sub(r"[^A-Z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _payee(record) -> str:
    """The normalised payee for one reader Record: its counterparty name, else its description."""
    raw = record.record
    party = raw.get("counterparty")
    name = party.get("name") if isinstance(party, dict) else None
    return normalise(name or raw.get("description") or record.source_id)


def _raw_payee(record) -> str:
    raw = record.record
    party = raw.get("counterparty")
    name = party.get("name") if isinstance(party, dict) else None
    return str(name or raw.get("description") or record.source_id)


def _where(record) -> str:
    return f"{record.file} line {record.line}" if record.line is not None else str(record.file)


def _sign(minor: int) -> int:
    return (minor > 0) - (minor < 0)


def _direction(minor: int) -> str:
    """Which way the money went: "in" for a positive signed amount, "out" for the rest."""
    return "in" if minor > 0 else "out"


class _Txn:
    """One deduped transaction: the normalised payee, the raw payee, the day, the signed amount and its line."""

    __slots__ = ("currency", "day", "minor", "payee", "raw", "where")

    def __init__(self, record):
        self.payee = _payee(record)
        self.raw = _raw_payee(record)
        self.day = record.occurred_on
        self.minor = int(record.amount_minor)
        self.where = _where(record)
        self.currency = record.currency

    @property
    def key(self):
        # The overlap-dedupe key: day, signed amount, and the raw description with internal whitespace runs collapsed
        # to one space. Ingest trims leading and trailing whitespace but keeps internal runs, so two downloads of the
        # same line that differ only by an internal double space would otherwise not merge; collapsing matches the
        # payee normaliser and keeps the merge whitespace-insensitive.
        return (self.day, self.minor, re.sub(r"\s+", " ", self.raw).strip())


# ----- fee rules (a tiny TOML subset: [[rule]] tables with string and string-array values) ---------------------------

_RULE_HEAD = re.compile(r"^\[\[\s*rule\s*\]\]\s*$")
_KV = re.compile(r"^([A-Za-z_]+)\s*=\s*(.+)$")


def _toml_value(text: str):
    text = text.strip()
    if text.startswith("["):
        return [m.group(1) for m in re.finditer(r'"([^"]*)"', text)]
    m = re.match(r'"([^"]*)"', text)
    return m.group(1) if m else text


def load_fees(path=None) -> list:
    """The fee rules in a fees.toml, as a list of {"name", "contains": [...]}. Standard library only (no tomllib on
    the 3.9 floor). With no path, the fees.toml shipped beside this module, read through pkgutil so it also loads
    from inside a zipapp such as quarter-watch.pyz."""
    if path:
        text = Path(path).read_text(encoding="utf-8")
    else:
        data = pkgutil.get_data(__package__, "fees.toml")
        if data is None:
            raise FileNotFoundError(f"the default fees.toml is missing from {__package__}; pass a fees file")
        text = data.decode("utf-8")
    rules: list = []
    current = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _RULE_HEAD.match(stripped):
            current = {"name": "", "contains": []}
            rules.append(current)
            continue
        kv = _KV.match(stripped)
        if kv and current is not None:
            key, value = kv.group(1), _toml_value(kv.group(2))
            if key == "contains":
                current["contains"] = [str(v).lower() for v in (value if isinstance(value, list) else [value])]
            elif key == "name":
                current["name"] = str(value)
    return [r for r in rules if r["name"] and r["contains"]]


def _fee_rule(txn: _Txn, rules: list):
    hay = f"{txn.raw} {txn.payee}".lower()
    for rule in rules:
        if any(phrase in hay for phrase in rule["contains"]):
            return rule["name"]
    return None


# ----- cadence and amounts -------------------------------------------------------------------------------------------


def _cadence(days: list) -> str | None:
    """The cadence whose band holds every consecutive gap, or None when the gaps are not regular."""
    if not days:
        return None
    for name, lo, hi in CADENCES:
        if all(lo <= g <= hi for g in days):
            return name
    return None


def _answer(kind: str, **fields) -> dict:
    base = {
        "kind": kind,
        "payee": None,
        "cadence": None,
        "amount_minor": None,
        "currency": None,
        "direction": None,
        "count": None,
        "last_seen": None,
        "next_expected": None,
        "old_amount_minor": None,
        "new_amount_minor": None,
        "change_minor": None,
        "old_line": None,
        "new_line": None,
        "rule": None,
        "lines": [],
        "why": "",
    }
    base.update(fields)
    return base


def _classify(txns: list, cadence: str, period_start, period_end) -> dict:
    """One recurring group (already sorted by day) as one answer: recurring, price_rise, variable or new_recurring."""
    mags = [abs(t.minor) for t in txns]
    typical = int(median(mags))
    gap = round(median([(b.day - a.day).days for a, b in zip(txns, txns[1:])]))
    last = txns[-1]
    next_expected = (last.day + timedelta(days=gap)).isoformat()
    lines = [t.where for t in txns]
    common = {
        "payee": txns[0].payee,
        "cadence": cadence,
        "currency": txns[0].currency,
        "direction": _direction(txns[0].minor),
        "count": len(txns),
        "last_seen": last.day.isoformat(),
        "next_expected": next_expected,
        "lines": lines,
    }

    non_decreasing = all(b >= a for a, b in zip(mags, mags[1:]))
    if max(mags) > min(mags) and non_decreasing:
        # The amount only ever rose. The whole rise: the last line at the first amount, the first line at the amount
        # now, and every step between, so a rise in two steps is never told as its last step alone.
        cur = last.currency
        old_amt, new_amt = mags[0], mags[-1]
        old_idx = max(i for i, m in enumerate(mags) if m == old_amt)
        new_idx = min(i for i, m in enumerate(mags) if m == new_amt)
        steps = [i for i in range(1, len(mags)) if mags[i] > mags[i - 1]]
        why = (
            f"{txns[0].payee} rose from {money.fmt(old_amt, cur)} ({txns[old_idx].where}) to "
            f"{money.fmt(new_amt, cur)} ({txns[new_idx].where}), {money.fmt(new_amt - old_amt, cur)} in all"
        )
        if len(steps) > 1:
            why += f", in {len(steps)} steps: " + ", ".join(
                f"{money.fmt(mags[i - 1], cur)} to {money.fmt(mags[i], cur)} ({txns[i].where})" for i in steps
            )
        return _answer(
            "price_rise",
            amount_minor=new_amt,
            old_amount_minor=old_amt,
            new_amount_minor=new_amt,
            change_minor=new_amt - old_amt,
            old_line=txns[old_idx].where,
            new_line=txns[new_idx].where,
            why=why,
            **common,
        )

    swing = (max(mags) - min(mags)) / typical if typical else 0
    if max(mags) > min(mags) and swing > VARIABLE_FRACTION:
        return _answer(
            "variable",
            amount_minor=typical,
            why=(
                f"{txns[0].payee} recurs {cadence} but the amount varies by "
                f"{money.fmt(max(mags) - min(mags), last.currency)} (> {int(VARIABLE_FRACTION * 100)}%), "
                f"typically {money.fmt(typical, last.currency)}"
            ),
            **common,
        )

    # Steady (or near-steady) amount. New in the period when it began well after the statements start.
    _name, _lo, hi = next(c for c in CADENCES if c[0] == cadence)
    is_new = (txns[0].day - period_start).days > hi and (period_end - txns[0].day).days <= hi * (len(txns))
    kind = "new_recurring" if is_new else "recurring"
    why = (
        f"{txns[0].payee} recurs {cadence} at about {money.fmt(typical, last.currency)}, "
        f"last {last.day.isoformat()}, next expected {next_expected}"
    )
    if is_new:
        why = f"{txns[0].payee} is newly {cadence}: first seen {txns[0].day.isoformat()}, in the last cycle. " + why
    return _answer(kind, amount_minor=typical, why=why, **common)


def _duplicates(txns: list) -> list:
    """Duplicate answers: same payee and amount, in the same direction, within DUPLICATE_DAYS days. One row per
    adjacent pair. A charge and its refund have opposite signs, so they are never a duplicate."""
    out = []
    by_key: dict = {}
    for t in txns:
        by_key.setdefault((t.payee, t.minor, t.currency), []).append(t)
    for (payee, signed, currency), group in by_key.items():
        amount = abs(signed)
        group = sorted(group, key=lambda t: (t.day, t.where))
        for a, b in zip(group, group[1:]):
            if 0 <= (b.day - a.day).days <= DUPLICATE_DAYS:
                out.append(
                    _answer(
                        "duplicate",
                        payee=payee,
                        amount_minor=amount,
                        currency=currency,
                        direction=_direction(signed),
                        count=2,
                        last_seen=b.day.isoformat(),
                        lines=[a.where, b.where],
                        why=(
                            f"{payee} {money.fmt(amount, currency)} on {a.day.isoformat()} ({a.where}) and "
                            f"{b.day.isoformat()} ({b.where}), within {DUPLICATE_DAYS} days"
                        ),
                    )
                )
    return out


def dedupe(records: list) -> tuple:
    """Overlapping statements counted once: (transactions kept, lines merged). Shared by recurring and spend.

    A multiset across files. For each (day, amount, raw description) key, keep as many lines as the file that has the
    most of them, so two downloads that share a day collapse to one copy while two real same-day charges inside one
    statement (two coffees, or a genuine double charge) both stay. The same file and line read twice (the same file
    passed twice) is merged first.
    """
    lines_read: set = set()
    per_file: dict = {}
    kept: dict = {}
    txns: list = []
    merged_lines: list = []
    for r in records:
        t = _Txn(r)
        if r.line is not None:
            if (t.where, t.key) in lines_read:
                merged_lines.append(t.where)
                continue
            lines_read.add((t.where, t.key))
        nth = per_file[(r.file, t.key)] = per_file.get((r.file, t.key), 0) + 1
        if nth <= kept.get(t.key, 0):
            merged_lines.append(t.where)
            continue
        kept[t.key] = nth
        txns.append(t)
    return txns, merged_lines


def check(records: list, as_of: str | None = None, fees: str | None = None, inputs: dict | None = None) -> dict:
    """Every recurring, price-rise, variable, new-recurring, duplicate and fee answer, plus the overlap count."""
    rules = load_fees(fees)

    txns, merged_lines = dedupe(records)

    txns.sort(key=lambda t: (t.day, t.where))
    period_start = min((t.day for t in txns), default=None)
    period_end = max((t.day for t in txns), default=None)
    as_of = as_of or (period_end.isoformat() if period_end else None)

    answers: list = []

    # Fees: one row per matching line. A fee is never also a recurring charge or a duplicate, so it leaves the pool.
    fee_ids = set()
    for t in txns:
        rule = _fee_rule(t, rules)
        if rule is not None:
            fee_ids.add(id(t))
            answers.append(
                _answer(
                    "fee",
                    payee=t.payee or t.raw,
                    rule=rule,
                    amount_minor=abs(t.minor),
                    currency=t.currency,
                    direction=_direction(t.minor),
                    count=1,
                    last_seen=t.day.isoformat(),
                    lines=[t.where],
                    why=f"matches fee rule {rule!r}: {money.fmt(abs(t.minor), t.currency)} on {t.day.isoformat()}",
                )
            )
    rest = [t for t in txns if id(t) not in fee_ids]

    # Recurring groups: by (payee, currency, sign), so charges and refunds never mix. Track which sign recurs per
    # payee, so an opposite-sign line for a recurring payee can be named a refund rather than a new payee.
    groups: dict = {}
    for t in rest:
        groups.setdefault((t.payee, t.currency, _sign(t.minor)), []).append(t)
    recurs_sign: dict = {}
    for (payee, currency, sign), group in groups.items():
        if not payee:
            continue
        group = sorted(group, key=lambda t: (t.day, t.where))
        gaps = [(b.day - a.day).days for a, b in zip(group, group[1:])]
        cadence = _cadence(gaps)
        if cadence is None or len(group) < MIN_HITS[cadence]:
            continue
        answers.append(_classify(group, cadence, period_start, period_end))
        recurs_sign[(payee, currency)] = sign

    # Refunds: an opposite-sign line for a payee whose charges recur. Named here so it is never read as a price
    # change or as a newly recurring payee.
    for (payee, currency, sign), group in groups.items():
        recurring_sign = recurs_sign.get((payee, currency))
        if not payee or recurring_sign is None or sign == recurring_sign:
            continue
        group = sorted(group, key=lambda t: (t.day, t.where))
        total = sum(abs(t.minor) for t in group)
        each = ", ".join(f"{money.fmt(abs(t.minor), currency)} on {t.day.isoformat()}" for t in group)
        answers.append(
            _answer(
                "refund",
                payee=payee,
                currency=currency,
                amount_minor=total,
                direction=_direction(group[0].minor),
                count=len(group),
                last_seen=group[-1].day.isoformat(),
                lines=[t.where for t in group],
                why=(
                    f"{payee} {money.fmt(total, currency)} back"
                    + (f" in {len(group)} lines ({each})" if len(group) > 1 else f" on {group[0].day.isoformat()}")
                    + ", the opposite way to its recurring charge (a refund)"
                ),
            )
        )

    answers += _duplicates(rest)

    answers.sort(key=lambda a: (KINDS.index(a["kind"]), a["payee"] or "", a["last_seen"] or ""))
    return {
        "format": FORMAT,
        "as_of": as_of,
        "period_from": period_start.isoformat() if period_start else None,
        "period_to": period_end.isoformat() if period_end else None,
        "merged": len(merged_lines),
        "merged_lines": sorted(merged_lines),
        "counts": {k: sum(a["kind"] == k for a in answers) for k in KINDS},
        "answers": answers,
        "inputs": inputs or {},
    }


COLUMNS = (
    "kind",
    "payee",
    "cadence",
    "amount_minor",
    "currency",
    "direction",
    "count",
    "last_seen",
    "next_expected",
    "old_amount_minor",
    "new_amount_minor",
    "change_minor",
    "rule",
    "lines",
    "why",
)
# Price rises, duplicates and fees are what a person should look at; the rest is informational.
NEEDS_A_LOOK = ("price_rise", "duplicate", "fee")


def csv_row(a: dict) -> dict:
    row = {k: a[k] for k in COLUMNS}
    row["lines"] = "; ".join(a["lines"])
    return row


def summary(result: dict) -> str:
    counts, n = result["counts"], len(result["answers"])
    shown = [f"{counts[k]} {k.replace('_', ' ')}" for k in KINDS if counts[k]]
    head = (
        f"{n} answers from {result['period_from']} to {result['period_to']}: " + (", ".join(shown) or "nothing") + "."
    )
    if result["merged"]:
        head += f" {result['merged']} overlapping line(s) merged."
    lines = [head]
    for a in result["answers"]:
        if a["kind"] in NEEDS_A_LOOK:
            label = a["kind"].replace("_", " ")
            lines.append(f"- {a['payee']} {label}: {a['why']}.")
    return "\n".join(lines)
