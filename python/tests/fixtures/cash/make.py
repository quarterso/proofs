"""Writes the proofs cash fixtures and their answer keys.

The answer keys are plain sums of the scenario lines defined here, by month, fiscal year and trailing 12 months.
Nothing here runs or imports Proofs. Run: python3 -I make.py <fixtures dir>
"""
import os
import sys
from decimal import Decimal as D

OUT = sys.argv[1]
KIND = {"Operating Checking": "bank", "Sales": "revenue", "Rent": "expense", "Supplies": "expense",
        "Owner Contributions": "other", "Savings": "other", "Loan Payable": "other"}
RULES = [("OWNER CONTRIBUTION", "owner"), ("TRANSFER TO SAVINGS", "transfer"),
         ("LOAN PROCEEDS", "loan"), ("LOAN PAYMENT", "loan_payment")]
OPENING = D("1000.00")


def cls(desc, amt):
    for text, c in RULES:
        if text in desc.upper():
            return c
    return "revenue" if amt > 0 else "expense"


# A line: (bank_date or None, books_date or None, description, amount, books account)
def short():
    return [
        ("2026-10-03", "2026-10-03", "CUSTOMER PAYMENT ACME", "1200.00", "Sales"),
        ("2026-10-10", "2026-10-10", "RENT HARBOR LANE", "-500.00", "Rent"),
        ("2026-10-15", "2026-10-15", "OWNER CONTRIBUTION", "2000.00", "Owner Contributions"),
        ("2026-10-20", "2026-10-20", "CUSTOMER PAYMENT BLUE", "800.00", "Sales"),
        ("2026-10-25", "2026-10-25", "SUPPLIES PAPER LANTERN", "-150.00", "Supplies"),
        ("2026-11-03", "2026-11-03", "CUSTOMER PAYMENT ACME", "1500.00", "Sales"),
        ("2026-11-10", "2026-11-10", "RENT HARBOR LANE", "-500.00", "Rent"),
        ("2026-11-12", "2026-11-12", "TRANSFER TO SAVINGS", "-1000.00", "Savings"),
        ("2026-11-20", "2026-11-20", "CUSTOMER PAYMENT GREEN", "700.00", "Sales"),
        ("2026-11-26", "2026-11-26", "SUPPLIES PAPER LANTERN", "-125.50", "Supplies"),
        ("2026-12-02", "2026-12-02", "LOAN PROCEEDS RIVER BANK", "5000.00", "Loan Payable"),
        ("2026-12-05", "2026-12-05", "CUSTOMER PAYMENT ACME", "1300.00", "Sales"),
        ("2026-12-10", "2026-12-10", "RENT HARBOR LANE", "-500.00", "Rent"),
        ("2026-12-15", "2026-12-15", "LOAN PAYMENT RIVER BANK", "-250.00", "Loan Payable"),
        ("2026-12-22", "2026-12-22", "CUSTOMER PAYMENT BLUE", "900.00", "Sales"),
        ("2026-12-28", "2026-12-28", "SUPPLIES PAPER LANTERN", "-74.25", "Supplies"),
    ]


def months(first, last):
    y, m = map(int, first.split("-"))
    out = []
    while f"{y:04d}-{m:02d}" <= last:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def long():
    """s4: 24 months, Jan 2025 to Dec 2026. Same pattern every month, a few events, one timing case."""
    lines = []
    for i, mo in enumerate(months("2025-01", "2026-12")):
        a = D("1000.00") + D(10) * i          # ACME grows 10.00 a month
        b = D("600.00") + D(5) * i            # BLUE grows 5.00 a month
        lines += [
            (f"{mo}-05", f"{mo}-05", "CUSTOMER PAYMENT ACME", f"{a:.2f}", "Sales"),
            (f"{mo}-08", f"{mo}-08", "RENT HARBOR LANE", "-500.00", "Rent"),
            (f"{mo}-18", f"{mo}-18", "CUSTOMER PAYMENT BLUE", f"{b:.2f}", "Sales"),
            (f"{mo}-24", f"{mo}-24", "SUPPLIES PAPER LANTERN", "-120.00", "Supplies"),
        ]
    lines += [
        ("2025-03-12", "2025-03-12", "OWNER CONTRIBUTION", "3000.00", "Owner Contributions"),
        ("2025-06-02", "2025-06-02", "LOAN PROCEEDS RIVER BANK", "10000.00", "Loan Payable"),
        ("2026-02-16", "2026-02-16", "TRANSFER TO SAVINGS", "-2000.00", "Savings"),
        # The timing case: booked 2026-10-30, reaches the bank 2026-11-02.
        ("2026-11-02", "2026-10-30", "CUSTOMER PAYMENT LATE OCT", "1000.00", "Sales"),
    ]
    for mo in months("2025-07", "2026-12"):
        lines.append((f"{mo}-15", f"{mo}-15", "LOAN PAYMENT RIVER BANK", "-300.00", "Loan Payable"))
    return sorted(lines, key=lambda r: (r[0] or r[1]))


SCENARIOS = {
    "s1-clean": dict(lines=short(), bank="csv", first="2026-10", last="2026-12", tax={2026: ("24000.00", "7500.00")}),
    "s2-unrecorded-deposit": dict(lines=short() + [("2026-11-18", None, "CUSTOMER PAYMENT DELTA", "450.00", "Sales")],
                                  bank="csv", first="2026-10", last="2026-12"),
    "s3-fees-not-recorded": dict(lines=short(), bank="csv", first="2026-10", last="2026-12", fees={
        ("2026-10-03", "CUSTOMER PAYMENT ACME"): "35.10", ("2026-10-20", "CUSTOMER PAYMENT BLUE"): "23.50"}),
    "s4-two-years": dict(lines=long(), bank="ofx", first="2025-01", last="2026-12", tax="computed"),
    "s5-balance-break": dict(lines=[
        ("2026-10-06", "2026-10-06", "CUSTOMER PAYMENT ACME", "900.00", "Sales"),
        ("2026-10-14", "2026-10-14", "RENT HARBOR LANE", "-500.00", "Rent"),
        ("2026-11-06", "2026-11-06", "CUSTOMER PAYMENT ACME", "950.00", "Sales"),
        ("2026-11-14", "2026-11-14", "RENT HARBOR LANE", "-500.00", "Rent"),
    ], bank="ofx", first="2026-10", last="2026-11",
        # Posted by the bank in November but missing from the exported transaction list; in the ledger balance only.
        hidden=[("2026-11-20", "SERVICE CHARGE", "-75.00")]),
}
TAX_DIFF_2026 = D("500.00")   # s4: the 2026 return's gross receipts are 500.00 above the bank and the books


def mmdd(d):
    y, m, dd = d.split("-")
    return f"{m}/{dd}/{y}"


def money(x):
    s = f"{abs(x):,.2f}"
    s = ("-" if x < 0 else "") + s
    return f'"{s}"' if "," in s else s


def build(name, sc, key="answer-key.csv"):
    """Writes a scenario. With another key name, writes only that answer key (same files, a shorter --to)."""
    files = key == "answer-key.csv"
    p = os.path.join(OUT, name)
    os.makedirs(p, exist_ok=True)
    fees = {k: D(v) for k, v in sc.get("fees", {}).items()}
    bank, books = [], []          # bank: (date, desc, amt); books: (date, name, account, checking amount)
    for bdate, kdate, desc, amt, acct in sc["lines"]:
        amt = D(amt)
        if bdate:
            fee = fees.get((bdate, desc))
            bank.append((bdate, "PROCESSOR PAYOUT" if fee else desc, amt - fee if fee else amt))
        if kdate:
            books.append((kdate, desc.title(), acct, amt))
    bank.sort(key=lambda r: r[0])
    books.sort(key=lambda r: r[0])
    hidden = [(d, desc, D(a)) for d, desc, a in sc.get("hidden", [])]
    ms = months(sc["first"], sc["last"])

    # Bank files
    if not files:
        pass
    elif sc["bank"] == "csv":
        with open(os.path.join(p, "bank.csv"), "w") as f:
            f.write("Date,Description,Amount,Transaction ID\n")
            for i, (d, desc, a) in enumerate(bank, 1):
                f.write(f"{d},{desc},{a:.2f},EX-{i:04d}\n")
    else:
        bal = OPENING
        os.makedirs(os.path.join(p, "bank"), exist_ok=True)
        n = 0
        for mo in ms:
            ml = [r for r in bank if r[0].startswith(mo)]
            bal += sum((a for _, _, a in ml), D(0)) + sum((a for d, _, a in hidden if d.startswith(mo)), D(0))
            last = months(mo, mo)[0]
            y, m = map(int, mo.split("-"))
            end = (f"{y + 1:04d}0101" if m == 12 else f"{y:04d}{m + 1:02d}01")
            body = []
            for d, desc, a in ml:
                n += 1
                body.append(f"<STMTTRN><TRNTYPE>{'CREDIT' if a > 0 else 'DEBIT'}</TRNTYPE>"
                            f"<DTPOSTED>{d.replace('-', '')}</DTPOSTED><TRNAMT>{a:.2f}</TRNAMT>"
                            f"<FITID>EX-{n:05d}</FITID><NAME>{desc}</NAME></STMTTRN>")
            doc = ('<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
                   '<?OFX OFXHEADER="200" VERSION="220" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>\n'
                   "<OFX><SIGNONMSGSRSV1><SONRS><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>"
                   f"<DTSERVER>{end}</DTSERVER><LANGUAGE>ENG</LANGUAGE></SONRS></SIGNONMSGSRSV1>"
                   "<BANKMSGSRSV1><STMTTRNRS><TRNUID>1</TRNUID><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>"
                   "<STMTRS><CURDEF>USD</CURDEF><BANKACCTFROM><BANKID>EXAMPLEBANK</BANKID><ACCTID>EXAMPLE-CHK</ACCTID>"
                   f"<ACCTTYPE>CHECKING</ACCTTYPE></BANKACCTFROM><BANKTRANLIST><DTSTART>{mo.replace('-', '')}01</DTSTART>"
                   f"<DTEND>{end}</DTEND>\n" + "\n".join(body) + "\n</BANKTRANLIST>"
                   f"<LEDGERBAL><BALAMT>{bal:.2f}</BALAMT><DTASOF>{end}</DTASOF></LEDGERBAL>"
                   "</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>\n")
            with open(os.path.join(p, "bank", f"statement-{mo}.ofx"), "w") as f:
                f.write(doc)
            del last

    # Books: QuickBooks Online general ledger CSV, debit-positive, one section per account
    sections = {}
    for d, nm, acct, a in books:
        typ = "Deposit" if a > 0 else "Expense"
        sections.setdefault("Operating Checking", []).append((d, typ, nm, acct, a))
        sections.setdefault(acct, []).append((d, typ, nm, "Operating Checking", -a))
    order = ["Operating Checking", "Sales", "Rent", "Supplies", "Owner Contributions", "Savings", "Loan Payable"]
    first, last = ms[0], ms[-1]
    with open(os.path.join(p, "books.csv") if files else os.devnull, "w") as f:
        f.write(f"Example Cash Co.\nGeneral Ledger\n{first} to {last}\n\n")
        f.write(",Date,Transaction Type,Num,Name,Memo/Description,Split,Amount,Balance\n")
        tot = D(0)
        for acct in order:
            rows = sorted(sections.get(acct, []), key=lambda r: r[0])
            if not rows:
                continue
            bal = D(0)
            f.write(f"{acct},,,,,,,,\n")
            for d, typ, nm, split, a in rows:
                bal += a
                f.write(f",{mmdd(d)},{typ},,{nm},,{split},{money(a)},{money(bal)}\n")
            t = money(bal).strip('"')
            t = ("-$" + t[1:]) if t.startswith("-") else "$" + t
            f.write(f"Total for {acct},,,,,,,{chr(34) + t + chr(34) if ',' in t else t},\n")
            tot += bal
        f.write(f"TOTAL,,,,,,,{tot:.2f},\n")
    with open(os.path.join(p, "map.csv") if files else os.devnull, "w") as f:
        f.write("account,kind\n")
        for a, k in KIND.items():
            f.write(f"{a},{k}\n")
    with open(os.path.join(p, "classify.toml") if files else os.devnull, "w") as f:
        for t, c in RULES:
            f.write(f'[[rule]]\nmatch = "{t}"\nclass = "{c}"\n\n')

    # Figures by month
    def fig(mo_list):
        bl = [r for r in bank if r[0][:7] in mo_list]
        bk = [r for r in books if r[0][:7] in mo_list]
        dep = sum((a for _, _, a in bl if a > 0), D(0))
        wd = sum((-a for _, _, a in bl if a < 0), D(0))
        nonrev = sum((a for _, desc, a in bl if a > 0 and cls(desc, a) != "revenue"), D(0))
        nonexp = sum((-a for _, desc, a in bl if a < 0 and cls(desc, a) != "expense"), D(0))
        rev = sum((-(-a) for _, _, acct, a in bk if KIND[acct] == "revenue"), D(0))
        exp = sum((-a for _, _, acct, a in bk if KIND[acct] == "expense"), D(0))
        bookcash = sum((a for *_, a in bk), D(0))
        hid = sum((a for d, _, a in hidden if d[:7] in mo_list), D(0))
        return dict(dep=dep, wd=wd, nonrev=nonrev, nonexp=nonexp, rev=rev, exp=exp, bookcash=bookcash, hid=hid)

    rows = []

    def st(x):
        return "ties" if x == 0 else "differs"

    def measures(period, f, opening, mlist=None):
        def months_differ(measure):
            # Decision (PM, 2026-12-09): a period keeps its own sum; its note names every month inside it that differs.
            if not mlist:
                return ""
            return "".join(f"; {r[0]} {r[1]} differs by {r[4]}" for r in rows if r[0] in mlist and r[1] == measure and r[6] == "differs")

        closing = opening + f["dep"] - f["wd"]
        note = f"opening {opening:.2f} deposits {f['dep']:.2f} withdrawals {f['wd']:.2f}"
        if sc["bank"] == "csv":
            rows.append((period, "bank roll-forward", f"{closing:.2f}", "", "",
                         note + "; no statement balance; closing computed from --opening", "computed"))
        else:
            stmt = closing + f["hid"]
            rows.append((period, "bank roll-forward", f"{closing:.2f}", f"{stmt:.2f}", f"{closing - stmt:.2f}",
                         note + "; second column is the statement's ledger balance", st(closing - stmt)))
        r1, r2 = f["dep"] - f["nonrev"], f["rev"]
        rows.append((period, "receipts", f"{r1:.2f}", f"{r2:.2f}", f"{r1 - r2:.2f}",
                     f"non-revenue deposits {f['nonrev']:.2f}" + months_differ("receipts"), st(r1 - r2)))
        d1, d2 = f["wd"] - f["nonexp"], f["exp"]
        rows.append((period, "disbursements", f"{d1:.2f}", f"{d2:.2f}", f"{d1 - d2:.2f}",
                     f"non-expense withdrawals {f['nonexp']:.2f}" + months_differ("disbursements"), st(d1 - d2)))
        c1, c2 = f["dep"] - f["wd"], f["bookcash"]
        rows.append((period, "books cash", f"{c1:.2f}", f"{c2:.2f}", f"{c1 - c2:.2f}", months_differ("books cash").lstrip("; "), st(c1 - c2)))
        return closing + f["hid"]  # the next month opens at the statement balance

    opening = OPENING
    open_at = {}
    for mo in ms:
        open_at[mo] = opening
        opening = measures(mo, fig([mo]), opening)

    # Every fiscal year (December year end) the data touches, then the trailing 12 months ending --to
    years = sorted({int(m[:4]) for m in ms})
    for y in years:
        ym = [m for m in ms if m.startswith(str(y))]
        if len(ym) == 12:
            measures(f"FY{y}", fig(ym), open_at[ym[0]], ym)
        else:
            rows.append((f"FY{y}", "all measures", "", "", "", f"{len(ym)} of 12 months" + "".join(f"; {r[0]} {r[1]} differs by {r[4]}" for r in rows if r[0] in ym and r[6] == "differs"), "not proved"))
    ttm = ms[-12:]
    if len(ms) >= 12:
        measures(f"TTM {ms[-1]}", fig(ttm), open_at[ttm[0]], ttm)
    else:
        rows.append((f"TTM {ms[-1]}", "all measures", "", "", "", f"{len(ms)} of 12 months" + "".join(f"; {r[0]} {r[1]} differs by {r[4]}" for r in rows if r[0] in ms and r[6] == "differs"), "not proved"))

    # Tax return figures (typed by the professional)
    tax = sc.get("tax")
    if tax == "computed":
        tax = {}
        for y in years:
            f = fig([m for m in months(sc["first"], sc.get("files_last", sc["last"])) if m.startswith(str(y))])
            gr = f["rev"] + (TAX_DIFF_2026 if y == 2026 else D(0))
            tax[y] = (f"{gr:.2f}", f"{f['exp']:.2f}")
    if tax:
        with open(os.path.join(p, "tax.csv") if files else os.devnull, "w") as fh:
            fh.write("fiscal_year,line,amount\n")
            for y, (gr, ded) in sorted(tax.items()):
                fh.write(f"{y},gross_receipts,{gr}\n{y},total_deductions,{ded}\n")
        for y, (gr, ded) in sorted(tax.items()):
            ym = [m for m in ms if m.startswith(str(y))]
            if len(ym) < 12:
                for line in ("gross_receipts", "total_deductions"):
                    rows.append((f"FY{y}", f"tax {line}", "", "", "", f"{len(ym)} of 12 months", "not proved"))
                continue
            f = fig(ym)
            gr, ded = D(gr), D(ded)
            rd = f["dep"] - f["nonrev"]
            rows.append((f"FY{y}", "tax gross_receipts vs bank", f"{gr:.2f}", f"{rd:.2f}", f"{gr - rd:.2f}",
                         "first column is the return; second the year's revenue deposits", st(gr - rd)))
            rows.append((f"FY{y}", "tax gross_receipts vs books", f"{gr:.2f}", f"{f['rev']:.2f}", f"{gr - f['rev']:.2f}",
                         "first column is the return; second the year's books revenue", st(gr - f["rev"])))
            rows.append((f"FY{y}", "tax total_deductions vs books", f"{ded:.2f}", f"{f['exp']:.2f}",
                         f"{ded - f['exp']:.2f}", "first column is the return; second the year's books expenses",
                         st(ded - f["exp"])))

    with open(os.path.join(p, key), "w") as f:
        f.write("period,measure,first,second,difference,note,state\n")
        for r in rows:
            f.write(",".join(r) + "\n")


for name, sc in SCENARIOS.items():
    build(name, sc)
# s4 again with --to 2026-11: the trailing 12 months (Dec 2025 to Nov 2026) differ from FY2026, which is now 11 of 12.
build("s4-two-years", dict(SCENARIOS["s4-two-years"], last="2026-11", files_last="2026-12"), key="answer-key-to-2026-11.csv")
print("ok")
