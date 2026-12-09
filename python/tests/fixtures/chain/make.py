"""Writes the statement-chain fixtures (s6 to s9) for `proofs cash` and their answer keys.

The answer keys are plain sums of the scenario lines defined here, with the chain rules of specs/statement-chain/SPEC.md
applied by hand: nothing here runs or imports Proofs. Run: python3 -I make.py <fixtures dir>
"""
import datetime as dt
import os
import sys
from decimal import Decimal as D

OUT = sys.argv[1]
OPENING = D("5000.00")
KIND = {"Operating Checking": "bank", "Sales": "revenue", "Rent": "expense", "Supplies": "expense"}
ACCT = "7730012345"


def days(a, b):
    d = dt.date.fromisoformat(a)
    e = dt.date.fromisoformat(b)
    while d <= e:
        yield d
        d += dt.timedelta(days=1)


def cents(x):
    return int((x * 100).to_integral_value())


def bai2_file(day, opening, entries):
    """One day's BAI2 file: 01, 02 (as-of day), 03 (010 opening, 015 closing), 16 per entry, 49, 98, 99."""
    closing = opening + sum((a for _, a in entries), D(0))
    asof = day.strftime("%y%m%d")
    made = (day + dt.timedelta(days=1)).strftime("%y%m%d")
    acc = [f"03,{ACCT},USD,010,{cents(opening)},,,015,{cents(closing)},,/"]
    control = cents(opening) + cents(closing)
    for i, (desc, a) in enumerate(entries, 1):
        code = "165" if a > 0 else "475"
        acc.append(f"16,{code},{cents(abs(a))},0,BR{asof}{i:02d},,{desc}")
        control += cents(abs(a))
    acc.append(f"49,{control},{len(acc) + 1}/")
    group = [f"02,EXAMPLECO,123456780,1,{asof},,USD,2/"] + acc
    group.append(f"98,{control},1,{len(group) + 1}/")
    lines = [f"01,EXAMPLEBANK,EXAMPLECO,{made},0800,1,80,,2/"] + group
    lines.append(f"99,{control},1,{len(lines) + 1}/")
    return "\n".join(lines) + "\n", closing


def camt_file(first, last, opening, entries):
    """One camt.053 statement covering first..last (FrToDt), OPBD and CLBD balances, booked entries."""
    closing = opening + sum((a for _, _, a in entries), D(0))
    ntry = []
    for i, (day, desc, a) in enumerate(entries, 1):
        side = "CRDT" if a > 0 else "DBIT"
        party = f"<Dbtr><Pty><Nm>{desc}</Nm></Pty></Dbtr>" if a > 0 else f"<Cdtr><Pty><Nm>{desc}</Nm></Pty></Cdtr>"
        ntry.append(f"""      <Ntry>
        <NtryRef>E{first:%m%d}{i:02d}</NtryRef>
        <Amt Ccy="USD">{abs(a):.2f}</Amt><CdtDbtInd>{side}</CdtDbtInd>
        <Sts><Cd>BOOK</Cd></Sts>
        <BookgDt><Dt>{day}</Dt></BookgDt><ValDt><Dt>{day}</Dt></ValDt>
        <NtryDtls><TxDtls><RltdPties>{party}</RltdPties></TxDtls></NtryDtls>
      </Ntry>""")
    total = sum((abs(a) for _, _, a in entries), D(0))
    net = closing - opening
    doc = f"""<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.08">
  <BkToCstmrStmt>
    <GrpHdr><MsgId>EX-{first:%Y%m%d}</MsgId><CreDtTm>{last + dt.timedelta(days=1)}T08:00:00Z</CreDtTm></GrpHdr>
    <Stmt>
      <Id>STMT-{first}</Id>
      <CreDtTm>{last + dt.timedelta(days=1)}T08:00:00Z</CreDtTm>
      <FrToDt><FrDtTm>{first}T00:00:00</FrDtTm><ToDtTm>{last}T23:59:59</ToDtTm></FrToDt>
      <Acct><Id><Othr><Id>{ACCT}</Id></Othr></Id><Ccy>USD</Ccy></Acct>
      <Bal>
        <Tp><CdOrPrtry><Cd>OPBD</Cd></CdOrPrtry></Tp>
        <Amt Ccy="USD">{opening:.2f}</Amt><CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>{first - dt.timedelta(days=1)}</Dt></Dt>
      </Bal>
      <Bal>
        <Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp>
        <Amt Ccy="USD">{closing:.2f}</Amt><CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>{last}</Dt></Dt>
      </Bal>
      <TxsSummry>
        <TtlNtries>
          <NbOfNtries>{len(entries)}</NbOfNtries><Sum>{total:.2f}</Sum>
          <TtlNetNtry><Amt>{abs(net):.2f}</Amt><CdtDbtInd>{'CRDT' if net >= 0 else 'DBIT'}</CdtDbtInd></TtlNetNtry>
        </TtlNtries>
      </TxsSummry>
{chr(10).join(ntry)}
    </Stmt>
  </BkToCstmrStmt>
</Document>
"""
    return doc, closing


def books_csv(lines):
    """QuickBooks Online general ledger CSV, debit-positive, one section per account (as the cash fixtures)."""
    acct_of = {"CUSTOMER": "Sales", "RENT": "Rent", "SUPPLIES": "Supplies"}
    sections = {}
    for day, desc, a in sorted(lines):
        other = next(v for k, v in acct_of.items() if desc.startswith(k))
        typ = "Deposit" if a > 0 else "Expense"
        sections.setdefault("Operating Checking", []).append((day, typ, desc.title(), other, a))
        sections.setdefault(other, []).append((day, typ, desc.title(), "Operating Checking", -a))

    def money(x):
        s = f"{abs(x):,.2f}"
        s = ("-" if x < 0 else "") + s
        return f'"{s}"' if "," in s else s

    out = ["Example Cash Co.", "General Ledger", "", "", ",Date,Transaction Type,Num,Name,Memo/Description,Split,Amount,Balance"]
    tot = D(0)
    for acct in ["Operating Checking", "Sales", "Rent", "Supplies"]:
        rows = sections.get(acct, [])
        if not rows:
            continue
        bal = D(0)
        out.append(f"{acct},,,,,,,,")
        for day, typ, nm, split, a in rows:
            bal += a
            out.append(f",{day.month:02d}/{day.day:02d}/{day.year},{typ},,{nm},,{split},{money(a)},{money(bal)}")
        t = money(bal).strip('"')
        t = ("-$" + t[1:]) if t.startswith("-") else "$" + t
        out.append(f"Total for {acct},,,,,,,{chr(34) + t + chr(34) if ',' in t else t},")
        tot += bal
    out.append(f"TOTAL,,,,,,,{tot:.2f},")
    return "\n".join(out) + "\n"


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def common(p):
    write(os.path.join(p, "map.csv"), "account,kind\n" + "".join(f"{a},{k}\n" for a, k in KIND.items()))
    write(os.path.join(p, "classify.toml"), "")


def month_measures(rows, mo, opening, lines, rf):
    """rf = (first, second, difference, note, state) for the roll-forward; the other three from the lines."""
    ml = [x for x in lines if x[0].strftime("%Y-%m") == mo]
    dep = sum((a for _, _, a in ml if a > 0), D(0))
    wd = sum((-a for _, _, a in ml if a < 0), D(0))
    exp = wd
    rows.append((mo, "bank roll-forward") + rf)
    if rf[-1] == "not proved" and "not covered" in rf[-2]:
        for m in ("receipts", "disbursements", "books cash"):
            rows.append((mo, m, "", "", "", rf[-2], "not proved"))
        return
    rows.append((mo, "receipts", f"{dep:.2f}", f"{dep:.2f}", "0.00", "non-revenue deposits 0.00", "ties"))
    rows.append((mo, "disbursements", f"{wd:.2f}", f"{exp:.2f}", "0.00", "non-expense withdrawals 0.00", "ties"))
    rows.append((mo, "books cash", f"{dep - wd:.2f}", f"{dep - wd:.2f}", "0.00", "", "ties"))


def key(p, rows, months_present):
    for y in sorted({m[:4] for m in months_present}):
        n = len([m for m in months_present if m.startswith(y)])
        ym = [m for m in months_present if m.startswith(y)]
        rows.append((f"FY{y}", "all measures", "", "", "", f"{n} of 12 months" + "".join(f"; {r[0]} {r[1]} differs by {r[4]}" for r in rows if r[0] in ym and r[6] == "differs"), "not proved"))
    rows.append((f"TTM {months_present[-1]}", "all measures", "", "", "", f"{len(months_present)} of 12 months" + "".join(f"; {r[0]} {r[1]} differs by {r[4]}" for r in rows if r[0] in months_present and r[6] == "differs"), "not proved"))
    write(os.path.join(p, "answer-key.csv"), "period,measure,first,second,difference,note,state\n"
          + "".join(",".join(r) + "\n" for r in rows))


def daily(p, first, last, entries, weekdays_only=False, breaks=None, skip=()):
    """Daily BAI2 files first..last. entries: {day: [(desc, amount)]}. breaks: {day: amount the opening is moved by}."""
    bal = OPENING
    stmts = []
    for day in days(first, last):
        if (weekdays_only and day.weekday() >= 5) or day.isoformat() in skip:
            continue
        opening = bal + (breaks or {}).get(day.isoformat(), D(0))
        text, bal = bai2_file(day, opening, entries.get(day.isoformat(), []))
        write(os.path.join(p, "bank", f"{day}.bai"), text)
        stmts.append((day, opening, bal))
    return stmts


def lines_of(entries):
    return [(dt.date.fromisoformat(d), desc, a) for d, es in entries.items() for desc, a in es]


def rfnote(opening, dep, wd, extra=""):
    return f"opening {opening:.2f} deposits {dep:.2f} withdrawals {wd:.2f}" + extra


def missing_days(stmts, mo):
    have = {s[0] for s in stmts}
    y, m = map(int, mo.split("-"))
    first = dt.date(y, m, 1)
    last = (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1))
    return [d for d in days(first.isoformat(), last.isoformat()) if d not in have]


def sums(lines, mo):
    ml = [x for x in lines if x[0].strftime("%Y-%m") == mo]
    return sum((a for _, _, a in ml if a > 0), D(0)), sum((-a for _, _, a in ml if a < 0), D(0))


# s6: one month of daily BAI2 files, every calendar day; weekends carry no entries. Ties.
E6 = {"2026-11-03": [("CUSTOMER PAYMENT ACME", D("1200.00"))], "2026-11-10": [("RENT HARBOR LANE", D("-500.00"))],
      "2026-11-18": [("CUSTOMER PAYMENT BLUE", D("800.00"))], "2026-11-24": [("SUPPLIES PAPER LANTERN", D("-150.00"))]}
p = os.path.join(OUT, "s6-daily-bai2")
st = daily(p, "2026-11-01", "2026-11-30", E6)
L = lines_of(E6)
write(os.path.join(p, "books.csv"), books_csv(L))
common(p)
rows = []
dep, wd = sums(L, "2026-11")
c = OPENING + dep - wd
month_measures(rows, "2026-11", OPENING, L, (f"{c:.2f}", f"{st[-1][2]:.2f}", f"{c - st[-1][2]:.2f}",
               rfnote(OPENING, dep, wd, "; second column is the last statement's closing balance (2026-11-30)"), "ties"))
key(p, rows, ["2026-11"])

# s7: weekday-only BAI2 files, Nov 2026 to Jan 2027, opened with --opening 5000.00.
# Nov: weekends missing, every Monday opens at the Friday close: the chain holds, the note lists the days.
# Dec: the 2026-12-14 file opens 40.00 below the 2026-12-11 close: the roll-forward differs.
# Jan: the data ends Friday 2027-01-29; no statement covers 30 and 31 January: the month is not proved at its end.
E7 = dict(E6)
E7.update({"2026-12-03": [("CUSTOMER PAYMENT ACME", D("1500.00"))], "2026-12-10": [("RENT HARBOR LANE", D("-500.00"))],
           "2027-01-06": [("CUSTOMER PAYMENT ACME", D("1000.00"))], "2027-01-12": [("RENT HARBOR LANE", D("-500.00"))]})
p = os.path.join(OUT, "s7-gaps")
st = daily(p, "2026-11-01", "2027-01-29", E7, weekdays_only=True, breaks={"2026-12-14": D("-40.00")})
L = lines_of(E7)
write(os.path.join(p, "books.csv"), books_csv(L))
common(p)
rows = []
opening = OPENING
for mo in ["2026-11", "2026-12", "2027-01"]:
    dep, wd = sums(L, mo)
    c = opening + dep - wd
    ms = [s for s in st if s[0].strftime("%Y-%m") == mo]
    gaps = " ".join(d.isoformat() for d in missing_days(st, mo))
    if mo == "2026-11":
        rf = (f"{c:.2f}", f"{ms[-1][2]:.2f}", f"{c - ms[-1][2]:.2f}",
              rfnote(opening, dep, wd, f"; second column is the last statement's closing balance (2026-11-30); no statement on {gaps}"), "ties")
    elif mo == "2026-12":
        rf = (f"{c:.2f}", f"{ms[-1][2]:.2f}", f"{c - ms[-1][2]:.2f}",
              rfnote(opening, dep, wd, f"; second column is the last statement's closing balance (2026-12-31); statement 2026-12-14 opens 40.00 below statement 2026-12-11's closing; no statement on {gaps}"), "differs")
    else:
        rf = ("", "", "", "no statement covers 2027-01-30 to 2027-01-31 at the end of the month; month not covered by the bank files", "not proved")
    month_measures(rows, mo, opening, L, rf)
    opening = ms[-1][2]
key(p, rows, ["2026-11", "2026-12", "2027-01"])

# s7b: as s7, plus one file for Monday 2027-02-01 that opens at the Friday 2027-01-29 close, run with --to 2027-01.
# January's end edge (30 and 31 January) now passes across the weekend, by the same rule as the 1 to 3 January gap.
p = os.path.join(OUT, "s7b-feb-continues")
st = daily(p, "2026-11-01", "2027-02-01", E7, weekdays_only=True, breaks={"2026-12-14": D("-40.00")})
L = lines_of(E7)
write(os.path.join(p, "books.csv"), books_csv(L))
common(p)
rows = []
opening = OPENING
for mo in ["2026-11", "2026-12", "2027-01"]:
    dep, wd = sums(L, mo)
    c = opening + dep - wd
    ms = [s for s in st if s[0].strftime("%Y-%m") == mo]
    gaps = " ".join(d.isoformat() for d in missing_days(st, mo))
    if mo == "2026-11":
        extra = f"; second column is the last statement's closing balance (2026-11-30); no statement on {gaps}"
        state = "ties"
    elif mo == "2026-12":
        extra = f"; second column is the last statement's closing balance (2026-12-31); statement 2026-12-14 opens 40.00 below statement 2026-12-11's closing; no statement on {gaps}"
        state = "differs"
    else:
        extra = f"; second column is the last statement's closing balance (2027-01-29); confirmed by statement 2027-02-01's opening; no statement on {gaps}"
        state = "ties"
    month_measures(rows, mo, opening, L, (f"{c:.2f}", f"{ms[-1][2]:.2f}", f"{c - ms[-1][2]:.2f}", rfnote(opening, dep, wd, extra), state))
    opening = ms[-1][2]
key(p, rows, ["2026-11", "2026-12", "2027-01"])

# s8: daily BAI2 files for every day of October 2026; the 2026-10-16 file opens 25.00 above the 2026-10-15 close.
E8 = {"2026-10-05": [("CUSTOMER PAYMENT ACME", D("900.00"))], "2026-10-14": [("RENT HARBOR LANE", D("-500.00"))],
      "2026-10-22": [("SUPPLIES PAPER LANTERN", D("-75.00"))]}
p = os.path.join(OUT, "s8-chain-break")
st = daily(p, "2026-10-01", "2026-10-31", E8, breaks={"2026-10-16": D("25.00")})
L = lines_of(E8)
write(os.path.join(p, "books.csv"), books_csv(L))
common(p)
rows = []
dep, wd = sums(L, "2026-10")
c = OPENING + dep - wd
month_measures(rows, "2026-10", OPENING, L, (f"{c:.2f}", f"{st[-1][2]:.2f}", f"{c - st[-1][2]:.2f}",
               rfnote(OPENING, dep, wd, "; second column is the last statement's closing balance (2026-10-31); statement 2026-10-16 opens 25.00 above statement 2026-10-15's closing"), "differs"))
key(p, rows, ["2026-10"])

# s9: weekly camt.053 statements, 2026-11-01 to 2026-12-31; one spans 2026-11-28 to 2026-12-04.
E9 = [("2026-11-03", "CUSTOMER PAYMENT ACME", D("1200.00")), ("2026-11-10", "RENT HARBOR LANE", D("-500.00")),
      ("2026-11-29", "CUSTOMER PAYMENT BLUE", D("800.00")), ("2026-12-02", "SUPPLIES PAPER LANTERN", D("-150.00")),
      ("2026-12-15", "CUSTOMER PAYMENT ACME", D("1300.00")), ("2026-12-28", "RENT HARBOR LANE", D("-500.00"))]
WEEKS = [("2026-11-01", "2026-11-07"), ("2026-11-08", "2026-11-14"), ("2026-11-15", "2026-11-21"), ("2026-11-22", "2026-11-27"),
         ("2026-11-28", "2026-12-04"), ("2026-12-05", "2026-12-11"), ("2026-12-12", "2026-12-18"), ("2026-12-19", "2026-12-25"),
         ("2026-12-26", "2026-12-31")]
p = os.path.join(OUT, "s9-month-edge")
bal = OPENING
st9 = []
for a, b in WEEKS:
    es = [(dt.date.fromisoformat(d), desc, x) for d, desc, x in E9 if a <= d <= b]
    text, close = camt_file(dt.date.fromisoformat(a), dt.date.fromisoformat(b), bal, es)
    write(os.path.join(p, "bank", f"statement-{a}.camt053.xml"), text)
    st9.append((a, b, bal, close))
    bal = close
L = [(dt.date.fromisoformat(d), desc, x) for d, desc, x in E9]
write(os.path.join(p, "books.csv"), books_csv(L))
common(p)
rows = []
dep, wd = sums(L, "2026-11")
c_nov = OPENING + dep - wd
edge = st9[4]
nov_close = edge[2] + sum((x for d, _, x in E9 if edge[0] <= d <= "2026-11-30"), D(0))
assert nov_close == c_nov
month_measures(rows, "2026-11", OPENING, L, (f"{c_nov:.2f}", "", "",
               rfnote(OPENING, dep, wd, "; closing computed from statement 2026-11-28 to 2026-12-04: its opening plus its entries dated in the month"), "computed"))
dep, wd = sums(L, "2026-12")
c_dec = c_nov + dep - wd
month_measures(rows, "2026-12", c_nov, L, (f"{c_dec:.2f}", f"{st9[-1][3]:.2f}", f"{c_dec - st9[-1][3]:.2f}",
               rfnote(c_nov, dep, wd, "; opening computed in 2026-11; second column is statement 2026-12-26 to 2026-12-31's closing balance"), "computed"))
key(p, rows, ["2026-11", "2026-12"])
print("ok")
