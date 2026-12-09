# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs cash` over statement chains: the scenarios in tests/fixtures/chain (s6 to s9), read against their keys.

Written from the statement-chain spec and the answer keys only. The keys come from fixtures/chain/make.py and the
hand arithmetic in the fixtures README; nothing here generates a key from Proofs. The s1 to s5 keys are tested in
test_proofs_cash.py and are not repeated here.

Week 1: every chain fixture input reads in Quarter Ingest (QUARTER_INGEST_BIN) with 0 refusals.
Header pin: the Ingest header's statements entry carries opening_minor (BAI2 010, camt.053 OPBD) and closing_minor
(BAI2 015, CLBD), and the coverage the spec describes. It needs Ingest with opening_minor (Lane 1, not in the pinned
0.3.8). Those tests skip, with the reason, only when the header has no opening_minor key at all, so CI on the released
pin runs them.
Keys: `cash` on each scenario equals its answer-key.csv (amounts in integer minor units, never float).
"""

import csv
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_proofs_cash import ACCOUNT, COLUMNS, minor, read_rows, run_cash  # noqa: F401
from test_proofs_cash import scenario_args as cash_scenario_args

from quarter import files
from quarter.nickel import cash, cash_read

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "chain"
HAVE_INGEST = bool(os.environ.get("QUARTER_INGEST_BIN"))
SKIP_REASON = "set QUARTER_INGEST_BIN to the built quarter-ingest to run"
NO_OPENING = "this quarter-ingest has no opening_minor in the header (needs Ingest from statement-opening, not 0.3.8)"

# The README's arguments after the common ones: scenario directory -> (--from, --to).
PERIODS = {
    "s6-daily-bai2": ("2026-11", "2026-11"),
    "s7-gaps": ("2026-11", "2027-01"),
    "s7b-feb-continues": ("2026-11", "2027-01"),
    "s8-chain-break": ("2026-10", "2026-10"),
    "s9-month-edge": ("2026-11", "2026-12"),
}


def scenarios():
    return sorted(p for p in FIXTURES.iterdir() if p.is_dir())


def bank_files(d):
    return sorted(p for p in (d / "bank").iterdir() if p.is_file())


def scenario_args(d):
    """The README's arguments for one scenario, with absolute paths."""
    start, end = PERIODS[d.name]
    return [
        str(d / "books.csv"),
        "--account", ACCOUNT, "--map", str(d / "map.csv"), "--classify", str(d / "classify.toml"),
        "--opening", "5000.00",
        "--bank", *[str(p) for p in bank_files(d)],
        "--from", start, "--to", end,
    ]  # fmt: skip


def bai2_balances(text):
    """(as-of date, opening_minor, closing_minor) from a one-group BAI2 file: record 02's date, record 03's 010 and 015."""
    as_of = opening = closing = None
    for line in text.splitlines():
        fields = line.strip().rstrip("/").split(",")
        if fields[0] == "02":
            as_of = date(2000 + int(fields[4][:2]), int(fields[4][2:4]), int(fields[4][4:6]))
        elif fields[0] == "03":
            for code in ("010", "015"):
                value = int(fields[fields.index(code) + 1])
                if code == "010":
                    opening = value
                else:
                    closing = value
    return as_of, opening, closing


def camt_balances(text):
    """(from date, through date, opening_minor, closing_minor) from a one-statement camt.053: FrToDt, OPBD and CLBD."""
    window = re.search(r"<FrDtTm>(\d{4}-\d{2}-\d{2}).*?<ToDtTm>(\d{4}-\d{2}-\d{2})", text, re.DOTALL)
    found = {}
    for code in ("OPBD", "CLBD"):
        bal = re.search(
            rf"<Cd>{code}</Cd>.*?<Amt[^>]*>([0-9.]+)</Amt>\s*<CdtDbtInd>(CRDT|DBIT)</CdtDbtInd>", text, re.DOTALL
        )
        value = minor(bal.group(1))
        found[code] = -value if bal.group(2) == "DBIT" else value
    return date.fromisoformat(window.group(1)), date.fromisoformat(window.group(2)), found["OPBD"], found["CLBD"]


class ChainCase(unittest.TestCase):
    def tmpdir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name).resolve()


@unittest.skipUnless(HAVE_INGEST, SKIP_REASON)
class Week1Reads(ChainCase):
    def inputs(self):
        found = []
        for d in scenarios():
            found.append(d / "books.csv")
            found += bank_files(d)
        return found

    def test_there_are_five_scenarios_and_inputs_to_read(self):
        self.assertEqual([d.name for d in scenarios()], sorted(PERIODS))
        self.assertGreater(len(self.inputs()), 100)

    def test_every_input_file_reads_with_no_refusal(self):
        for path in self.inputs():
            with self.subTest(file=str(path.relative_to(FIXTURES))):
                try:
                    _, items = files.run(path)
                except files.ReadRefused as refused:
                    self.fail(f"refused: {refused}")
                if path.name == "books.csv":  # a statement with no entries reads as 0 items
                    self.assertGreater(len(items), 0)


@unittest.skipUnless(HAVE_INGEST, SKIP_REASON)
class HeaderPin(ChainCase):
    def entry(self, path):
        head, _items = files.run(path)
        statements = head.get("statements")
        self.assertEqual(len(statements), 1, path.name)
        if "opening_minor" not in statements[0]:
            self.skipTest(NO_OPENING)
        return statements[0]

    def test_bai2_header_carries_opening_closing_and_one_day_coverage(self):
        paths = [p for d in scenarios() for p in bank_files(d) if p.suffix == ".bai"]
        self.assertGreater(len(paths), 100)
        self.entry(paths[0])  # skips the whole test when this Ingest has no opening_minor
        for path in paths:
            with self.subTest(file=f"{path.parent.parent.name}/{path.name}"):
                as_of, opening, closing = bai2_balances(path.read_text(encoding="utf-8"))
                got = self.entry(path)
                self.assertEqual(got["opening_minor"], opening)
                self.assertEqual(got["closing_minor"], closing)
                self.assertEqual(got["coverage"]["from"], as_of.isoformat())
                self.assertEqual(got["coverage"]["through"], as_of.isoformat())

    def test_camt053_header_carries_opening_closing_and_frtodt_coverage(self):
        paths = [p for d in scenarios() for p in bank_files(d) if p.name.endswith(".camt053.xml")]
        self.assertEqual(len(paths), 9)
        self.entry(paths[0])
        for path in paths:
            with self.subTest(file=path.name):
                first, through, opening, closing = camt_balances(path.read_text(encoding="utf-8"))
                got = self.entry(path)
                self.assertEqual(got["opening_minor"], opening)
                self.assertEqual(got["closing_minor"], closing)
                self.assertEqual(got["coverage"]["from"], first.isoformat())
                self.assertEqual(got["coverage"]["through"], through.isoformat())


@unittest.skipUnless(HAVE_INGEST, SKIP_REASON)
class Keys(ChainCase):
    def check_scenario(self, name):
        d = FIXTURES / name
        want = read_rows(d / "answer-key.csv")
        out = self.tmpdir() / "out"
        code, _stdout, stderr = run_cash([*scenario_args(d), "--out", str(out)])
        expected_code = 0 if all(r["state"] == "ties" for r in want) else 1
        self.assertEqual(code, expected_code, stderr)
        got = read_rows(out / "answers.csv")
        self.assertEqual(len(got), len(want), "same number of rows")
        for i, (g, w) in enumerate(zip(got, want)):
            with self.subTest(row=i, period=w["period"], measure=w["measure"]):
                self.assertEqual(g, w)

    def test_s6_daily_bai2(self):
        self.check_scenario("s6-daily-bai2")

    def test_s7_gaps(self):
        self.check_scenario("s7-gaps")

    def test_a_partial_period_names_the_months_inside_it_that_differ(self):
        out = self.tmpdir() / "out"
        code, _stdout, stderr = run_cash([*scenario_args(FIXTURES / "s7-gaps"), "--out", str(out)])
        self.assertEqual(code, 1, stderr)
        rows = {(r["period"], r["measure"]): r for r in read_rows(out / "answers.csv")}
        self.assertEqual(
            rows[("FY2026", "all measures")]["note"], "2 of 12 months; 2026-12 bank roll-forward differs by 40.00"
        )
        self.assertEqual(rows[("FY2027", "all measures")]["note"], "1 of 12 months")

    def test_s7b_feb_continues(self):
        self.check_scenario("s7b-feb-continues")

    def test_s8_chain_break(self):
        self.check_scenario("s8-chain-break")

    def test_s9_month_edge(self):
        self.check_scenario("s9-month-edge")


ACCT_ID = "7730012345"


def units(minor_units):
    """Integer minor units as 1234.56 (no float)."""
    whole, cents = divmod(abs(minor_units), 100)
    return f"{'-' if minor_units < 0 else ''}{whole}.{cents:02d}"


def bai2_text(day, opening, entries, acct=ACCT_ID):
    """A one-day BAI2 file written by hand: opening (010), closing (015), one 16 record per (description, minor)."""
    closing = opening + sum(a for _, a in entries)
    asof, made = day.strftime("%y%m%d"), (day + timedelta(days=1)).strftime("%y%m%d")
    acc = [f"03,{acct},USD,010,{opening},,,015,{closing},,/"]
    control = opening + closing
    for i, (desc, a) in enumerate(entries, 1):
        acc.append(f"16,{'165' if a > 0 else '475'},{abs(a)},0,BR{asof}{i:02d},,{desc}")
        control += abs(a)
    acc.append(f"49,{control},{len(acc) + 1}/")
    group = [f"02,EXAMPLECO,123456780,1,{asof},,USD,2/", *acc]
    group.append(f"98,{control},1,{len(group) + 1}/")
    lines = [f"01,EXAMPLEBANK,EXAMPLECO,{made},0800,1,80,,2/", *group]
    lines.append(f"99,{control},1,{len(lines) + 1}/")
    return "\n".join(lines) + "\n"


def camt_text(first, last, opening, entries):
    """A camt.053 statement written by hand: FrToDt first..last, OPBD, CLBD, booked entries (day, description, minor)."""
    closing = opening + sum(a for _, _, a in entries)
    ntry = []
    for i, (day, desc, a) in enumerate(entries, 1):
        side = "CRDT" if a > 0 else "DBIT"
        who = "Dbtr" if a > 0 else "Cdtr"
        ntry.append(
            f'<Ntry><NtryRef>E{first:%m%d}{i:02d}</NtryRef><Amt Ccy="USD">{units(abs(a))}</Amt>'
            f"<CdtDbtInd>{side}</CdtDbtInd><Sts><Cd>BOOK</Cd></Sts><BookgDt><Dt>{day}</Dt></BookgDt>"
            f"<ValDt><Dt>{day}</Dt></ValDt><NtryDtls><TxDtls><RltdPties><{who}><Pty><Nm>{desc}</Nm></Pty></{who}>"
            f"</RltdPties></TxDtls></NtryDtls></Ntry>"
        )
    total = sum(abs(a) for _, _, a in entries)
    net = closing - opening
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.08"><BkToCstmrStmt>'
        f"<GrpHdr><MsgId>EX-{first:%Y%m%d}</MsgId><CreDtTm>{last + timedelta(days=1)}T08:00:00Z</CreDtTm></GrpHdr>"
        f"<Stmt><Id>STMT-{first}</Id><CreDtTm>{last + timedelta(days=1)}T08:00:00Z</CreDtTm>"
        f"<FrToDt><FrDtTm>{first}T00:00:00</FrDtTm><ToDtTm>{last}T23:59:59</ToDtTm></FrToDt>"
        f"<Acct><Id><Othr><Id>{ACCT_ID}</Id></Othr></Id><Ccy>USD</Ccy></Acct>"
        f'<Bal><Tp><CdOrPrtry><Cd>OPBD</Cd></CdOrPrtry></Tp><Amt Ccy="USD">{units(opening)}</Amt>'
        f"<CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>{first - timedelta(days=1)}</Dt></Dt></Bal>"
        f'<Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp><Amt Ccy="USD">{units(closing)}</Amt>'
        f"<CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>{last}</Dt></Dt></Bal>"
        f"<TxsSummry><TtlNtries><NbOfNtries>{len(entries)}</NbOfNtries><Sum>{units(total)}</Sum>"
        f"<TtlNetNtry><Amt>{units(abs(net))}</Amt><CdtDbtInd>{'CRDT' if net >= 0 else 'DBIT'}</CdtDbtInd>"
        f"</TtlNetNtry></TtlNtries></TxsSummry>{''.join(ntry)}</Stmt></BkToCstmrStmt></Document>\n"
    )


def ofx_text(start, end, closing, entries):
    """An OFX statement written by hand (it never carries an opening balance): DTSTART..DTEND, LEDGERBAL, entries."""
    trn = "".join(
        f"<STMTTRN><TRNTYPE>{'CREDIT' if a > 0 else 'DEBIT'}</TRNTYPE><DTPOSTED>{day:%Y%m%d}</DTPOSTED>"
        f"<TRNAMT>{units(a)}</TRNAMT><FITID>EX-{i:05d}</FITID><NAME>{desc}</NAME></STMTTRN>\n"
        for i, (day, desc, a) in enumerate(entries, 1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
        '<?OFX OFXHEADER="200" VERSION="220" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>\n'
        "<OFX><SIGNONMSGSRSV1><SONRS><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>"
        "<DTSERVER>20261201</DTSERVER><LANGUAGE>ENG</LANGUAGE></SONRS></SIGNONMSGSRSV1><BANKMSGSRSV1><STMTTRNRS>"
        "<TRNUID>1</TRNUID><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS><STMTRS><CURDEF>USD</CURDEF>"
        f"<BANKACCTFROM><BANKID>EXAMPLEBANK</BANKID><ACCTID>{ACCT_ID}</ACCTID><ACCTTYPE>CHECKING</ACCTTYPE>"
        f"</BANKACCTFROM><BANKTRANLIST><DTSTART>{start:%Y%m%d}</DTSTART><DTEND>{end:%Y%m%d}</DTEND>\n"
        f"{trn}</BANKTRANLIST><LEDGERBAL><BALAMT>{units(closing)}</BALAMT><DTASOF>{end:%Y%m%d}</DTASOF></LEDGERBAL>"
        "</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>\n"
    )


WHY = "the same account may be written differently by two formats (Ingest masks them differently); run one format per account"

ACME = "CUSTOMER PAYMENT ACME"
BLUE = "CUSTOMER PAYMENT BLUE"
RENT = "RENT HARBOR LANE"
PAPER = "SUPPLIES PAPER LANTERN"


@unittest.skipUnless(HAVE_INGEST, SKIP_REASON)
class Fixes(ChainCase):
    """The spec owner's answers and the reviewer's findings (docs/cash-decisions.md 17 and 22 to 32). Each scenario is built
    in a temp dir from hand-written statements; the books, map and classify files are copies of s6's, and only the
    bank roll-forward rows are read here, with figures worked out by hand in each test."""

    def scenario(self, bank):
        d = self.tmpdir()
        for name in ("books.csv", "map.csv", "classify.toml"):
            shutil.copy(FIXTURES / "s6-daily-bai2" / name, d / name)
        (d / "bank").mkdir()
        for name, text in bank.items():
            (d / "bank" / name).write_text(text, encoding="utf-8")
        return d

    def go(self, d, start, end, opening="5000.00", extra=()):
        out = self.tmpdir() / "out"
        argv = [
            str(d / "books.csv"), "--account", ACCOUNT, "--map", str(d / "map.csv"),
            "--classify", str(d / "classify.toml"), *(["--opening", opening] if opening else []),
            "--bank", *sorted(str(p) for p in (d / "bank").iterdir()), "--from", start, "--to", end, *extra,
            "--out", str(out),
        ]  # fmt: skip
        code, stdout, stderr = run_cash(argv)
        rows = {}
        if (out / "answers.csv").exists():
            rows = {(r["period"], r["measure"]): r for r in read_rows(out / "answers.csv")}
        return code, stdout, stderr, rows, out

    def roll(self, rows, period):
        return rows[(period, "bank roll-forward")]

    def day(self, text):
        return date.fromisoformat(text)

    # Q1: the days with no statement are always listed, after the break text

    def test_q1_a_month_with_a_break_still_lists_its_days_with_no_statement_after_it(self):
        d = FIXTURES / "s7-gaps"
        out = self.tmpdir() / "out"
        code, _o, err = run_cash([*scenario_args(d), "--out", str(out)])
        self.assertEqual(code, 1, err)
        note = {(r["period"], r["measure"]): r for r in read_rows(out / "answers.csv")}[
            ("2026-12", "bank roll-forward")
        ]["note"]
        self.assertEqual(note.count("no statement on 2026-12-05 2026-12-06"), 1)
        self.assertLess(note.index("opens 40.00 below"), note.index("no statement on"))

    # Q2: --opening starts the chain when the first statement does not start on the first day

    def test_q2_the_first_statement_must_open_at_opening_or_the_roll_forward_differs_naming_both(self):
        bank = {
            "2026-11-02.bai": bai2_text(self.day("2026-11-02"), 500000, [(ACME, 120000)]),
            "2026-11-03.bai": bai2_text(self.day("2026-11-03"), 620000, [(RENT, -50000)]),
            "2026-11-30.bai": bai2_text(self.day("2026-11-30"), 570000, []),
        }
        d = self.scenario(bank)
        _code, _o, err, rows, _out = self.go(d, "2026-11", "2026-11", opening="5000.00")
        got = self.roll(rows, "2026-11")
        self.assertEqual((got["first"], got["second"], got["state"]), (570000, 570000, "ties"), err)
        self.assertIn("no statement on 2026-11-01 2026-11-04", got["note"])
        # 5100.00 given: 5100 + 1200 - 500 = 5800 against the closing 5700; statement 2026-11-02 opens 100.00 below it.
        _code, _o, err, rows, _out = self.go(d, "2026-11", "2026-11", opening="5100.00")
        got = self.roll(rows, "2026-11")
        self.assertEqual(
            (got["first"], got["second"], got["difference"], got["state"]), (580000, 570000, 10000, "differs")
        )
        self.assertIn("statement 2026-11-02 opens 100.00 below --opening", got["note"])
        self.assertIn("no statement on 2026-11-01 2026-11-04", got["note"])

    # Q3: a computed closing that disagrees with the month's roll-forward differs, the computed figure second

    def edge_files(self):
        return {
            "a.camt053.xml": camt_text(self.day("2026-11-01"), self.day("2026-11-24"), 500000, [(self.day("2026-11-05"), ACME, 100000)]),
            "b.camt053.xml": camt_text(
                self.day("2026-11-25"), self.day("2026-12-03"), 600000,
                [(self.day("2026-11-28"), BLUE, 50000), (self.day("2026-12-02"), PAPER, -20000)],
            ),
            "c.camt053.xml": camt_text(self.day("2026-12-04"), self.day("2026-12-31"), 630000, [(self.day("2026-12-20"), RENT, -10000)]),
        }  # fmt: skip

    def test_q3_a_computed_closing_that_disagrees_differs_with_the_figure_in_the_second_column(self):
        d = self.scenario(self.edge_files())
        # 5000 + 1000 + 500 = 6500 against statement b's opening 6000 plus its 500 dated in November: ties as computed.
        _c, _o, err, rows, _out = self.go(d, "2026-11", "2026-11", opening="5000.00")
        got = self.roll(rows, "2026-11")
        self.assertEqual((got["first"], got["second"], got["state"]), (650000, None, "computed"), err)
        # 5100.00 given: 5100 + 1500 = 6600 against the computed 6500: differs by 100.00, the computed 6500.00 second.
        _c, _o, err, rows, _out = self.go(d, "2026-11", "2026-11", opening="5100.00")
        got = self.roll(rows, "2026-11")
        self.assertEqual((got["first"], got["second"], got["difference"]), (660000, 650000, 10000), err)
        self.assertEqual(got["state"], "differs")
        self.assertIn("closing computed from statement 2026-11-25 to 2026-12-03", got["note"])

    def test_d23_offsetting_breaks_with_a_computed_closing_still_differ_with_a_difference(self):
        a1 = camt_text(self.day("2026-11-01"), self.day("2026-11-10"), 500000, [])
        a2 = camt_text(self.day("2026-11-11"), self.day("2026-11-20"), 504000, [(self.day("2026-11-15"), ACME, 100000)])
        a3 = camt_text(self.day("2026-11-21"), self.day("2026-11-24"), 600000, [])
        b = camt_text(self.day("2026-11-25"), self.day("2026-12-03"), 600000, [(self.day("2026-11-28"), BLUE, 50000)])
        d = self.scenario({"a1.camt053.xml": a1, "a2.camt053.xml": a2, "a3.camt053.xml": a3, "b.camt053.xml": b})
        _c, _o, err, rows, _out = self.go(d, "2026-11", "2026-11")
        got = self.roll(rows, "2026-11")
        # 5000 + 1000 + 500 = 6500 and the computed closing is 6000 + 500 = 6500: the two breaks (+40, -40) offset.
        self.assertEqual(
            (got["state"], got["first"], got["second"], got["difference"]), ("differs", 650000, 650000, 0), err
        )
        self.assertIn("opens 40.00 above", got["note"])
        self.assertIn("opens 40.00 below", got["note"])

    # F2: a month whose first statement started before it never takes that statement's opening as its own

    def test_f2_s9_december_alone_opens_at_the_edge_statements_opening_plus_its_entries_before_the_month(self):
        d = FIXTURES / "s9-month-edge"
        argv = scenario_args(d)
        at = argv.index("--opening")
        del argv[at : at + 2]
        at = argv.index("--from")
        argv[at + 1] = argv[at + 3] = "2026-12"
        out = self.tmpdir() / "out"
        _code, _o, err = run_cash([*argv, "--out", str(out)])
        got = {(r["period"], r["measure"]): r for r in read_rows(out / "answers.csv")}[("2026-12", "bank roll-forward")]
        # statement 2026-11-28 opens at 5700.00; 800.00 dated 29 November comes before December: the month opens 6500.00.
        self.assertEqual((got["first"], got["second"], got["state"]), (715000, 715000, "computed"), err)
        self.assertIn("opening 6500.00", got["note"])
        self.assertIn("opening computed from statement 2026-11-28 to 2026-12-04", got["note"])

    def test_f2_a_statement_over_two_months_never_ties_the_second_month_and_computes_the_first(self):
        files = {
            "c1.camt053.xml": camt_text(self.day("2026-11-01"), self.day("2026-11-10"), 500000, [(self.day("2026-11-05"), ACME, 100000)]),
            "c2.camt053.xml": camt_text(
                self.day("2026-11-11"), self.day("2026-12-10"), 600000,
                [(self.day("2026-11-15"), RENT, -50000), (self.day("2026-12-05"), ACME, 90000)],
            ),
            "c3.camt053.xml": camt_text(self.day("2026-12-11"), self.day("2026-12-31"), 640000, [(self.day("2026-12-20"), RENT, -10000)]),
        }  # fmt: skip
        d = self.scenario(files)
        # December alone: 6000 - 500 (15 Nov) = 5500 opens it, 5500 + 900 - 100 = 6300 = the last closing: computed.
        _c, _o, err, rows, _out = self.go(d, "2026-12", "2026-12", opening=None)
        got = self.roll(rows, "2026-12")
        self.assertEqual((got["first"], got["second"], got["state"]), (630000, 630000, "computed"), err)
        self.assertIn("opening computed from statement 2026-11-11 to 2026-12-10", got["note"])
        # November ends inside statement c2: 6000 + (-500) = 5500; 5000 + 1000 - 500 = 5500.
        _c, _o, err, rows, _out = self.go(d, "2026-11", "2026-12")
        self.assertEqual(
            (self.roll(rows, "2026-11")["first"], self.roll(rows, "2026-11")["state"]), (550000, "computed")
        )
        self.assertEqual(self.roll(rows, "2026-12")["state"], "computed")

    # F3: a missing file across a month end leaves the earlier month's end edge not proved

    def test_f3_a_missing_file_across_a_month_end_is_not_proved_naming_the_break_never_differs_by_nothing(self):
        bank = {
            "2026-11-27.bai": bai2_text(self.day("2026-11-27"), 500000, []),
            "2026-12-01.bai": bai2_text(self.day("2026-12-01"), 570000, []),
            "2026-12-31.bai": bai2_text(self.day("2026-12-31"), 570000, []),
        }
        d = self.scenario(bank)
        _c, _o, _err, rows, _out = self.go(d, "2026-11", "2026-12")
        for measure in ("bank roll-forward", "receipts", "disbursements", "books cash"):
            got = rows[("2026-11", measure)]
            self.assertEqual(
                (got["state"], got["first"], got["second"], got["difference"]), ("not proved", None, None, None)
            )
        note = self.roll(rows, "2026-11")["note"]
        self.assertIn("no statement covers 2026-11-28 to 2026-11-30 at the end of the month", note)
        self.assertIn("statement 2026-12-01 opens 700.00 above statement 2026-11-27's closing", note)
        # December starts on its first day with a stated opening, 5700.00, and ties.
        december = self.roll(rows, "2026-12")
        self.assertEqual((december["first"], december["second"], december["state"]), (570000, 570000, "ties"))

    # F4: a break at the month's first link is named, whatever the earlier closing came from

    def test_f4_a_break_after_an_ofx_statement_balance_is_named(self):
        bank = {
            "statement-2026-10.ofx": ofx_text(self.day("2026-10-01"), self.day("2026-11-01"), 500000, [(self.day("2026-10-06"), ACME, 90000)]),
            "2026-11-01.bai": bai2_text(self.day("2026-11-01"), 504000, []),
            "2026-11-30.bai": bai2_text(self.day("2026-11-30"), 504000, []),
        }  # fmt: skip
        d = self.scenario(bank)
        _c, _o, err, rows, _out = self.go(d, "2026-11", "2026-11", opening=None)
        got = self.roll(rows, "2026-11")
        self.assertEqual(
            (got["first"], got["second"], got["difference"], got["state"]), (500000, 504000, -4000, "differs"), err
        )
        self.assertIn("statement 2026-11-01 opens 40.00 above the 2026-10 statement balance", got["note"])

    def test_f4_a_break_after_the_month_before_names_its_last_statement(self):
        bank = {
            "2026-10-30.bai": bai2_text(self.day("2026-10-30"), 500000, []),
            "2026-10-31.bai": bai2_text(self.day("2026-10-31"), 500000, []),
            "2026-11-01.bai": bai2_text(self.day("2026-11-01"), 503000, []),
            "2026-11-30.bai": bai2_text(self.day("2026-11-30"), 503000, []),
        }
        d = self.scenario(bank)
        _c, _o, err, rows, _out = self.go(d, "2026-10", "2026-11")
        got = self.roll(rows, "2026-11")
        self.assertEqual((got["difference"], got["state"]), (-3000, "differs"), err)
        self.assertIn("statement 2026-11-01 opens 30.00 above statement 2026-10-31's closing", got["note"])

    # F5: no opening read: a partial statement covers no month, and the receipts inputs record the Ingest version

    def test_f5_a_partial_ofx_month_is_not_proved_on_every_measure_and_the_versions_are_recorded(self):
        path = "statement-2026-11-first-half.ofx"
        d = self.scenario(
            {
                path: ofx_text(
                    self.day("2026-11-01"), self.day("2026-11-16"), 560000, [(self.day("2026-11-03"), ACME, 120000)]
                )
            }
        )
        code, _o, err, rows, out = self.go(d, "2026-11", "2026-11")
        self.assertEqual(code, 1, err)
        for measure in ("bank roll-forward", "receipts", "disbursements", "books cash"):
            got = rows[("2026-11", measure)]
            self.assertEqual((got["state"], got["note"]), ("not proved", cash.NOT_COVERED), measure)
        full = json.loads((out / "answers.json").read_text(encoding="utf-8"))
        self.assertTrue(any(n.startswith("statement opening not read in ") for n in full["notes"]), full["notes"])
        head, _items = files.run(d / "bank" / path)
        self.assertEqual(
            full["inputs"]["bank_ingest_versions"],
            [{"file": str(d / "bank" / path), "tool_version": head["tool_version"]}],
        )
        first_receipt = json.loads((out / "receipts.jsonl").read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(first_receipt["inputs"]["bank_ingest_versions"], full["inputs"]["bank_ingest_versions"])

    def test_f5_a_balance_read_without_its_opening_says_so(self):
        whole = {"coverage": {"from": "2026-11-01", "through": "2026-11-30"}, "closing_minor": 560000}
        one = cash_read.BankFile("a.ofx", "statement", [], [whole])
        self.assertEqual(cash._no_balance_why(self.month(2026, 11), [one]), "statement opening not read")
        none = cash_read.BankFile("b.ofx", "statement", [], [{k: v for k, v in whole.items() if k != "closing_minor"}])
        self.assertEqual(cash._no_balance_why(self.month(2026, 11), [none]), "statement balance not read")

    def month(self, year, month):
        return cash.month_index(year, month)

    # F6: a period roll-forward never ties over a month with a balance break

    def twelve_months(self):
        last = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
        bank, balance = {}, 500000
        for m in range(1, 13):
            first_opening = balance
            if m == 6:
                balance += 4000  # a break inside June: the 30 June file opens 40.00 above the 1 June closing
            if m == 9:
                balance -= 4000  # and one back inside September, so the year's closing equals its opening
            first, end = date(2026, m, 1), date(2026, m, last[m - 1])
            bank[f"{first}.bai"] = bai2_text(first, first_opening, [])
            bank[f"{end}.bai"] = bai2_text(end, balance, [])
        return bank

    def test_f6_a_year_with_two_offsetting_breaks_differs_naming_the_months_and_the_summary_says_so(self):
        d = self.scenario(self.twelve_months())
        _code, stdout, err, rows, out = self.go(d, "2026-01", "2026-12")
        self.assertEqual(self.roll(rows, "2026-06")["state"], "differs", err)
        self.assertEqual(self.roll(rows, "2026-09")["state"], "differs")
        for period in ("FY2026", "TTM 2026-12"):
            got = self.roll(rows, period)
            # 5000.00 opening, nothing moves, 5000.00 closing: the amounts agree, the breaks do not.
            self.assertEqual((got["first"], got["second"], got["difference"]), (500000, 500000, 0), period)
            self.assertEqual(got["state"], "differs", period)
            self.assertIn("balance break in 2026-06, 2026-09", got["note"])
        # F9: the one-line summary carries the roll-forward per month and per year.
        summary = json.loads((out / "answers.json").read_text(encoding="utf-8"))["summary"]
        self.assertIn("bank roll-forward ties in 10 of 12", summary)
        self.assertIn("fiscal year 2026 bank roll-forward differs", summary)
        self.assertEqual(stdout.splitlines()[0], summary)

    # F7: one account per run

    def test_f7_files_of_two_accounts_are_refused_naming_the_files_and_the_accounts(self):
        bank = {
            "2026-11-02.bai": bai2_text(self.day("2026-11-02"), 500000, []),
            "2026-11-03.bai": bai2_text(self.day("2026-11-03"), 500000, [], acct="7730099999"),
        }
        d = self.scenario(bank)
        code, _o, err, rows, _out = self.go(d, "2026-11", "2026-11")
        self.assertEqual(code, 2)
        self.assertEqual(rows, {})
        for text in ("2026-11-02.bai", "2026-11-03.bai", "****2345", "****9999", "one account per run", WHY):
            self.assertIn(text, err)

    def test_f7_one_file_naming_two_accounts_is_refused(self):
        two = bai2_text(self.day("2026-11-02"), 500000, [])
        lines = two.splitlines()
        extra = ["03,7730099999,USD,010,300000,,,015,300000,,/", "49,600000,2/"]
        group = [lines[1], lines[2], lines[3], *extra]
        group.append(f"98,1600000,2,{len(group) + 1}/")  # two accounts in the one group
        text = "\n".join([lines[0], *group, f"99,1600000,1,{len(group) + 2}/"]) + "\n"
        d = self.scenario({"2026-11-02.bai": text})
        head, _items = files.run(d / "bank" / "2026-11-02.bai")  # Ingest reads it: its header lists two accounts
        self.assertEqual(sorted(s["account"] for s in head["statements"]), ["****2345", "****9999"])
        code, _o, err, rows, _out = self.go(d, "2026-11", "2026-11")
        self.assertEqual(code, 2, err)
        self.assertEqual(rows, {})
        for text in ("2026-11-02.bai", "****2345", "****9999", "one account per run", WHY):
            self.assertIn(text, err)

    # F8: two statements that read the same carry their file names

    def test_f8_two_files_with_the_same_dates_are_told_apart_by_file_name_and_others_are_not(self):
        text = bai2_text(self.day("2026-11-02"), 500000, [(ACME, 120000)])
        bank = {
            "2026-11-02.bai": text,
            "2026-11-02-copy.bai": text,
            "2026-11-30.bai": bai2_text(self.day("2026-11-30"), 620000, []),
        }
        d = self.scenario(bank)
        _c, _o, err, rows, _out = self.go(d, "2026-11", "2026-11")
        note = self.roll(rows, "2026-11")["note"]
        self.assertEqual(self.roll(rows, "2026-11")["state"], "differs", err)
        self.assertIn(
            "statement 2026-11-02 (2026-11-02.bai) and statement 2026-11-02 (2026-11-02-copy.bai) cover the same days",
            note,
        )

    def test_f7_files_of_two_formats_for_one_mask_run_with_a_note_that_says_the_match_is_by_four_digits(self):
        bank = {
            "2026-11-02.bai": bai2_text(self.day("2026-11-02"), 500000, []),
            "c.camt053.xml": camt_text(self.day("2026-11-03"), self.day("2026-11-30"), 500000, []),
        }
        d = self.scenario(bank)
        code, _o, err, _rows, out = self.go(d, "2026-11", "2026-11")
        self.assertNotEqual(code, 2, err)
        notes = json.loads((out / "answers.json").read_text(encoding="utf-8"))["notes"]
        self.assertIn(
            "bank files of different formats (BAI2, camt.053) are matched to one account by the last four digits only",
            notes,
        )
        # One format: no such note.
        d = self.scenario({"2026-11-02.bai": bai2_text(self.day("2026-11-02"), 500000, [])})
        _c, _o, err, _rows, out = self.go(d, "2026-11", "2026-11")
        notes = json.loads((out / "answers.json").read_text(encoding="utf-8"))["notes"]
        self.assertFalse([n for n in notes if "different formats" in n], notes)

    # Decision 33: a month wholly inside a multi-month statement that carries an opening is computed

    def three_month_files(self):
        return {
            "a.camt053.xml": camt_text(self.day("2026-11-01"), self.day("2026-11-09"), 500000, [(self.day("2026-11-05"), ACME, 100000)]),
            "b.camt053.xml": camt_text(
                self.day("2026-11-10"), self.day("2027-01-20"), 600000,
                [(self.day("2026-11-15"), RENT, -50000), (self.day("2026-12-05"), ACME, 90000),
                 (self.day("2026-12-20"), RENT, -20000), (self.day("2027-01-10"), BLUE, 30000)],
            ),
            "c.camt053.xml": camt_text(self.day("2027-01-21"), self.day("2027-01-31"), 650000, [(self.day("2027-01-25"), RENT, -10000)]),
        }  # fmt: skip

    def test_d33_a_month_inside_a_three_month_statement_is_computed_and_its_neighbours_follow(self):
        label = "statement 2026-11-10 to 2027-01-20"
        d = self.scenario(self.three_month_files())
        _c, _o, err, rows, _out = self.go(d, "2026-11", "2027-01")
        # November: 5000 + 1000 - 500 = 5500; B's opening 6000 + its November entry (-500) = 5500.
        nov = self.roll(rows, "2026-11")
        self.assertEqual((nov["first"], nov["second"], nov["state"]), (550000, None, "computed"), err)
        # December: opens at 5500 (6000 - 500, the entries dated before the month); 5500 + 900 - 200 = 6200 = 6000 - 500 + 900 - 200.
        dec = self.roll(rows, "2026-12")
        self.assertEqual(
            (dec["first"], dec["second"], dec["difference"], dec["state"]), (620000, None, None, "computed"), err
        )
        self.assertIn("opening 5500.00 deposits 900.00 withdrawals 200.00", dec["note"])
        self.assertIn(f"closing computed from {label}", dec["note"])
        # January opens at 6200: 6200 + 300 - 100 = 6400 = statement C's closing.
        jan = self.roll(rows, "2027-01")
        self.assertEqual(
            (jan["first"], jan["second"], jan["difference"], jan["state"]), (640000, 640000, 0, "computed"), err
        )
        self.assertIn("opening computed in 2026-12", jan["note"])
        # December is covered for the other measures as the edge months are.
        for measure in ("receipts", "disbursements", "books cash"):
            self.assertNotIn(f"{cash.NOT_COVERED}", rows[("2026-12", measure)]["note"], measure)
        # December alone, with no --opening: the same opening, from the statement.
        _c, _o, err, rows, _out = self.go(d, "2026-12", "2026-12", opening=None)
        dec = self.roll(rows, "2026-12")
        self.assertEqual((dec["first"], dec["state"]), (620000, "computed"), err)
        self.assertIn(f"opening computed from {label}", dec["note"])

    def test_d33_without_an_opening_the_middle_month_stays_not_proved(self):
        files = self.three_month_files()
        files["b.camt053.xml"] = re.sub(r"<Bal><Tp><CdOrPrtry><Cd>OPBD</Cd>.*?</Bal>", "", files["b.camt053.xml"])
        d = self.scenario(files)
        _c, _o, err, rows, _out = self.go(d, "2026-12", "2026-12")
        for measure in ("bank roll-forward", "receipts", "disbursements", "books cash"):
            got = rows[("2026-12", measure)]
            self.assertEqual((got["state"], got["note"]), ("not proved", cash.NOT_COVERED), (measure, err))

    # Q4: a file with several statements is not chained in this release

    def test_q4_a_file_with_several_statements_is_not_chained(self):
        one = {"coverage": {"from": "2026-11-02", "through": "2026-11-02"}, "opening_minor": 1, "closing_minor": 2}
        two = cash_read.BankFile("a.bai", "statement", [], [one, dict(one)])
        self.assertEqual(cash.chain_statements([two]), [])
        self.assertEqual(len(cash.chain_statements([cash_read.BankFile("b.bai", "statement", [], [one])])), 1)

    # Decision 36: a period keeps its own sums; a month not proved makes the measure not proved unless the figure differs

    def year_ending_on_a_friday(self, drop=4000):
        last = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 25]  # the data stops on Friday 25 December
        bank, balance = {}, 500000
        for m in range(1, 13):
            first_opening = balance
            if m == 6:
                balance -= drop  # the 30 June file opens 40.00 below the 1 June closing
            first, end = date(2026, m, 1), date(2026, m, last[m - 1])
            bank[f"{first}.bai"] = bai2_text(first, first_opening, [])
            bank[f"{end}.bai"] = bai2_text(end, balance, [])
        return bank

    def quiet_year(self, bank, books_date="01/05/2025"):
        """A scenario whose books hold one pair of lines (dated books_date; 2025 is left out), so only the bank files move."""
        d = self.scenario(bank)
        (d / "books.csv").write_text(
            "Example Cash Co.\nGeneral Ledger\n\n\n,Date,Transaction Type,Num,Name,Memo/Description,Split,Amount,Balance\n"
            f"Operating Checking,,,,,,,,\n,{books_date},Deposit,,Customer Payment Acme,,Sales,100.00,100.00\n"
            f"Total for Operating Checking,,,,,,,$100.00,\nSales,,,,,,,,\n"
            f",{books_date},Deposit,,Customer Payment Acme,,Operating Checking,-100.00,-100.00\n",
            encoding="utf-8",
        )
        return d

    def test_d36_a_year_with_a_break_and_a_month_not_proved_differs_and_the_rest_are_not_proved(self):
        d = self.quiet_year(self.year_ending_on_a_friday())
        _c, _o, err, rows, _out = self.go(d, "2026-01", "2026-12")
        self.assertEqual(self.roll(rows, "2026-06")["difference"], 4000, err)
        self.assertEqual(self.roll(rows, "2026-12")["state"], "not proved")
        for period in ("FY2026", "TTM 2026-12"):
            got = self.roll(rows, period)
            self.assertEqual(
                (got["state"], got["first"], got["second"], got["difference"], got["note"]),
                ("differs", None, None, 4000, "differs in 2026-06; not proved: 2026-12"),
                period,
            )
            for measure in ("receipts", "disbursements", "books cash"):
                other = rows[(period, measure)]
                self.assertEqual(
                    (other["state"], other["note"]), ("not proved", "not proved: 2026-12"), (period, measure)
                )
        # A period with fewer than 12 months present stays one all-measures row.
        _c, _o, err, rows, _out = self.go(d, "2026-03", "2026-12")
        got = rows[("FY2026", "all measures")]
        self.assertEqual(
            (got["state"], got["note"]),
            ("not proved", "10 of 12 months; 2026-06 bank roll-forward differs by 40.00"),
            err,
        )
        self.assertNotIn(("FY2026", "bank roll-forward"), rows)

    def test_d36_a_year_with_a_month_not_proved_and_no_break_is_not_proved_never_ties(self):
        d = self.quiet_year(self.year_ending_on_a_friday(drop=0))
        _c, _o, err, rows, _out = self.go(d, "2026-01", "2026-12")
        got = self.roll(rows, "FY2026")
        self.assertEqual((got["state"], got["note"]), ("not proved", "not proved: 2026-12"), err)

    def test_d36_a_period_whose_own_figure_differs_wins_over_a_month_not_proved(self):
        d = self.quiet_year(self.year_ending_on_a_friday(drop=0), books_date="03/05/2026")
        _c, _o, err, rows, _out = self.go(d, "2026-01", "2026-12")
        got = rows[("FY2026", "receipts")]
        self.assertEqual(
            (got["state"], got["difference"], got["note"]),
            ("differs", -10000, "non-revenue deposits 0.00; 2026-03 receipts differs by -100.00; not proved: 2026-12"),
            err,
        )
        self.assertEqual(rows[("FY2026", "disbursements")]["state"], "not proved", err)

    def test_d36_a_period_measure_that_differs_with_a_month_not_proved_names_the_months_not_proved(self):
        d = self.quiet_year(self.year_ending_on_a_friday(drop=0), books_date="03/05/2026")
        _c, _o, err, rows, _out = self.go(d, "2026-01", "2026-12")
        got = rows[("FY2026", "receipts")]
        self.assertEqual(
            (got["state"], got["note"]),
            ("differs", "non-revenue deposits 0.00; 2026-03 receipts differs by -100.00; not proved: 2026-12"),
            err,
        )
        self.assertEqual(rows[("TTM 2026-12", "receipts")]["note"], got["note"])

    def test_d36_no_answer_row_in_any_scenario_says_differs_without_its_difference(self):
        runs = []  # (name, argv or rows)
        for name in ("s1-clean", "s2-unrecorded-deposit", "s3-fees-not-recorded", "s4-two-years", "s5-balance-break"):
            runs.append((name, cash_scenario_args(name)[0]))
        runs.append(("s4 to 2026-11", cash_scenario_args("s4-two-years", to="2026-11")[0]))
        for d in scenarios():
            runs.append((d.name, scenario_args(d)))
        edge = self.scenario(self.edge_files())
        for opening in ("5000.00", "5100.00"):  # decision 23: the computed closing agrees, then disagrees
            _c, _o, _e, rows, _out = self.go(edge, "2026-11", "2026-11", opening=opening)
            runs.append((f"d23 opening {opening}", rows))
        for name, argv in runs:
            if isinstance(argv, dict):
                rows = argv
            else:
                out = self.tmpdir() / "out"
                run_cash([*argv, "--out", str(out)])
                rows = {(r["period"], r["measure"]): r for r in read_rows(out / "answers.csv")}
            for key, row in rows.items():
                if row["state"] == "differs":
                    with self.subTest(run=name, row=key):
                        self.assertNotEqual(row["difference"], "")


class Keyfiles(unittest.TestCase):
    def test_every_answer_key_row_has_exactly_seven_csv_fields(self):
        keys = sorted(FIXTURES.glob("*/answer-key*.csv"))
        self.assertEqual(len(keys), 5)
        for key in keys:
            with open(key, newline="", encoding="utf-8") as fh:
                for n, fields in enumerate(csv.reader(fh), start=1):
                    with self.subTest(key=f"{key.parent.name}/{key.name}", row=n):
                        self.assertEqual(len(fields), 7, fields)


if __name__ == "__main__":
    unittest.main()
