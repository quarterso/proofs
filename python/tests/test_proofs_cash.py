# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs cash`: the five hand-made scenarios in tests/fixtures/cash, read against their answer keys.

Written from the spec and the answer keys only. The keys come from fixtures/cash/make.py (plain sums, checked by hand in
the fixtures README); nothing here generates a key from Proofs.

Week 1: every fixture input reads in the pinned Quarter Ingest (QUARTER_INGEST_BIN) with 0 refusals. Skipped when it is unset.
Week 2: `cash` on each scenario equals its answer-key.csv (amounts in integer minor units, never float).

OFX statement balances: the header line of an Ingest read carries statements[].closing_minor and coverage (0.3.8).
`cash` uses a closing balance only when the coverage is one calendar month; every key row, roll-forward included, must
match exactly.
"""

import contextlib
import csv
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quarter import files, proofs
from quarter.nickel import cash, cash_read

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "cash"
ACCOUNT = "Operating Checking"
NOTICE = "Prepared from files supplied by the seller. Not confirmed with the bank."
BANNED = re.compile(r"\b(proves|seal|verified|QoE|audit|assurance|safe|fraud|observability)\b", re.IGNORECASE)
EM_DASH = "\u2014"
COLUMNS = ["period", "measure", "first", "second", "difference", "note", "state"]
HAVE_INGEST = bool(os.environ.get("QUARTER_INGEST_BIN"))


def minor(text):
    """'1234.56' to 123456, '-58.60' to -5860, '' to None. Decimal only, no float."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        text = str(text)
    text = text.strip()
    if text == "":
        return None
    return int((Decimal(text) * 100).to_integral_exact())


def normalise(row):
    out = {c: row.get(c) for c in COLUMNS}
    for c in ("first", "second", "difference"):
        out[c] = minor(out[c])
    for c in ("period", "measure", "note", "state"):
        out[c] = "" if out[c] is None else str(out[c])
    return out


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == COLUMNS, reader.fieldnames
        return [normalise(r) for r in reader]


def scenario_args(name, to=None):
    """The README's arguments for each scenario, with absolute paths. Returns (argv, scenario dir)."""
    d = FIXTURES / name
    common = [
        "--account", ACCOUNT, "--map", str(d / "map.csv"), "--classify", str(d / "classify.toml"),
        "--opening", "1000.00",
    ]  # fmt: skip
    if name.startswith("s4"):
        bank = sorted(str(p) for p in (d / "bank").glob("*.ofx"))
        extra = ["--bank", *bank, "--from", "2025-01", "--to", to or "2026-12", "--tax", str(d / "tax.csv")]
    elif name.startswith("s5"):
        bank = sorted(str(p) for p in (d / "bank").glob("*.ofx"))
        extra = ["--bank", *bank, "--from", "2026-10", "--to", "2026-11"]
    else:
        extra = ["--bank", str(d / "bank.csv"), "--from", "2026-10", "--to", "2026-12"]
        if name.startswith("s1"):
            extra += ["--tax", str(d / "tax.csv")]
    return [str(d / "books.csv"), *common, *extra], d


def run_cash(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = proofs.main(["cash", *argv])
        except SystemExit as stop:  # argparse exits for --help and for usage errors
            code = stop.code if isinstance(stop.code, int) else (0 if stop.code is None else 2)
    return code, out.getvalue(), err.getvalue()


def json_rows(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = next(v for v in data.values() if isinstance(v, list) and v and isinstance(v[0], dict))
    return [normalise(r) for r in data]


class CashCase(unittest.TestCase):
    def tmpdir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name).resolve()


@unittest.skipUnless(HAVE_INGEST, "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class Week1Reads(CashCase):
    def inputs(self):
        found = []
        for d in sorted(p for p in FIXTURES.iterdir() if p.is_dir()):
            for name in ("books.csv", "bank.csv"):
                if (d / name).is_file():
                    found.append(d / name)
            found += sorted((d / "bank").glob("*.ofx"))
        return found

    def test_there_are_five_scenarios_and_inputs_to_read(self):
        self.assertEqual(len([p for p in FIXTURES.iterdir() if p.is_dir()]), 5)
        self.assertGreater(len(self.inputs()), 30)

    def test_every_input_file_reads_with_no_refusal(self):
        for path in self.inputs():
            with self.subTest(file=str(path.relative_to(FIXTURES))):
                try:
                    _, items = files.run(path)
                except files.ReadRefused as refused:
                    self.fail(f"refused: {refused}")
                self.assertGreater(len(items), 0)

    def test_ofx_header_carries_each_statements_closing_balance_and_one_month_coverage(self):
        # Pins what `cash` relies on: the header line of an Ingest read has statements[].closing_minor equal to the
        # file's LEDGERBAL, and a coverage (from, through) of one calendar month.
        paths = sorted((FIXTURES / "s4-two-years" / "bank").glob("*.ofx")) + sorted(
            (FIXTURES / "s5-balance-break" / "bank").glob("*.ofx")
        )
        self.assertEqual(len(paths), 26)
        for path in paths:
            with self.subTest(file=path.name):
                head, _items = files.run(path)
                ledger = re.search(r"<LEDGERBAL>\s*<BALAMT>\s*([-0-9.]+)", path.read_text(encoding="utf-8"))
                self.assertIsNotNone(ledger)
                statements = head.get("statements")
                self.assertEqual(len(statements), 1)
                self.assertEqual(statements[0]["closing_minor"], minor(ledger.group(1)))
                cover = statements[0]["coverage"]
                self.assertEqual(cover["from"][8:], "01")
                self.assertEqual(cover["from"][:7], path.stem[-7:])


@unittest.skipUnless(HAVE_INGEST, "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class Week2Keys(CashCase):
    def run_scenario(self, name, key="answer-key.csv", to=None):
        argv, d = scenario_args(name, to)
        out = self.tmpdir() / "out"
        code, stdout, stderr = run_cash([*argv, "--out", str(out)])
        return code, stdout, stderr, out, read_rows(d / key)

    def check_rows(self, scenario, got, want):
        self.assertEqual(len(got), len(want), "same number of rows")
        for i, (g, w) in enumerate(zip(got, want)):
            with self.subTest(row=i, period=w["period"], measure=w["measure"]):
                self.assertEqual(g, w)

    def check_scenario(self, scenario, key="answer-key.csv", to=None):
        code, _, stderr, out, want = self.run_scenario(scenario, key, to)
        self.assertEqual(code, 1, stderr)  # not proved rows are in every scenario
        self.check_rows(scenario, read_rows(out / "answers.csv"), want)
        self.check_rows(scenario, json_rows(out / "answers.json"), want)
        self.assertTrue((out / "lines.csv").is_file())
        self.assertTrue((out / "receipts.jsonl").is_file())
        self.assertGreater((out / "receipts.jsonl").stat().st_size, 0)

    def test_s1_clean(self):
        self.check_scenario("s1-clean")

    def test_s2_unrecorded_deposit(self):
        self.check_scenario("s2-unrecorded-deposit")

    def test_s3_fees_not_recorded(self):
        self.check_scenario("s3-fees-not-recorded")

    def test_s4_two_years(self):
        self.check_scenario("s4-two-years")

    def test_s4_to_2026_11(self):
        self.check_scenario("s4-two-years", "answer-key-to-2026-11.csv", to="2026-11")

    def test_s5_balance_break(self):
        self.check_scenario("s5-balance-break")


@unittest.skipUnless(HAVE_INGEST, "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class Balances(CashCase):
    def rows(self, argv):
        out = self.tmpdir() / "out"
        code, _stdout, _stderr = run_cash([*argv, "--out", str(out)])
        return code, {(r["period"], r["measure"]): r for r in read_rows(out / "answers.csv")}

    def test_every_answer_key_row_has_exactly_seven_csv_fields(self):
        keys = sorted(FIXTURES.glob("*/answer-key*.csv"))
        self.assertEqual(len(keys), 6)
        for key in keys:
            with open(key, newline="", encoding="utf-8") as fh:
                for n, fields in enumerate(csv.reader(fh), start=1):
                    with self.subTest(key=f"{key.parent.name}/{key.name}", row=n):
                        self.assertEqual(len(fields), 7, fields)

    def test_bank_csv_with_opening_is_computed(self):
        argv, _ = scenario_args("s1-clean")
        _code, got = self.rows(argv)
        rolls = [r for (p, m), r in got.items() if m == "bank roll-forward" and re.fullmatch(r"\d{4}-\d{2}", p)]
        self.assertEqual(len(rolls), 3)
        self.assertEqual({r["state"] for r in rolls}, {"computed"})

    def test_bank_csv_without_opening_is_not_proved(self):
        argv, _ = scenario_args("s1-clean")
        at = argv.index("--opening")
        del argv[at : at + 2]
        _code, got = self.rows(argv)
        rolls = [r for (p, m), r in got.items() if m == "bank roll-forward"]
        self.assertEqual(len(rolls), 3)
        self.assertEqual({r["state"] for r in rolls}, {"not proved"})
        self.assertTrue(all(r["first"] is None and r["second"] is None for r in rolls))

    def test_an_ofx_statement_without_its_ledger_balance_is_not_proved_and_the_next_month_too(self):
        d = self.tmpdir() / "s4"
        shutil.copytree(FIXTURES / "s4-two-years", d)
        target = d / "bank" / "statement-2026-10.ofx"
        text = target.read_text(encoding="utf-8")
        stripped = re.sub(r"<LEDGERBAL>.*?</LEDGERBAL>", "", text, flags=re.DOTALL)
        self.assertNotEqual(stripped, text)
        target.write_text(stripped, encoding="utf-8")
        argv, _ = scenario_args("s4-two-years")
        src = str(FIXTURES / "s4-two-years")
        argv = [a.replace(src, str(d)) for a in argv]
        code, got = self.rows(argv)
        self.assertEqual(code, 1)
        october = got[("2026-10", "bank roll-forward")]
        self.assertEqual(october["state"], "not proved")
        self.assertIn("statement balance not read", october["note"])
        november = got[("2026-11", "bank roll-forward")]
        self.assertEqual(november["state"], "not proved")
        self.assertIsNone(november["first"])
        self.assertEqual(got[("2026-09", "bank roll-forward")]["state"], "ties")
        self.assertEqual(got[("2026-12", "bank roll-forward")]["state"], "ties")


@unittest.skipUnless(HAVE_INGEST, "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class Refusals(CashCase):
    def setup_copy(self):
        d = self.tmpdir() / "s1"
        shutil.copytree(FIXTURES / "s1-clean", d)
        return d

    def refuse(self, d, replace=None, expect=()):
        argv, _ = scenario_args("s1-clean")
        src = str(FIXTURES / "s1-clean")
        argv = [a.replace(src, str(d)) for a in argv]
        for flag, value in (replace or {}).items():
            argv[argv.index(flag) + 1] = value
        argv += ["--out", str(self.tmpdir() / "out")]
        code, out, err = run_cash(argv)
        text = out + err
        self.assertEqual(code, 2, text)
        self.assertTrue(any(e.lower() in text.lower() for e in expect), f"none of {expect} in: {text}")

    def test_a_books_account_missing_from_the_map_is_refused_by_name(self):
        d = self.setup_copy()
        lines = (d / "map.csv").read_text().splitlines()
        (d / "map.csv").write_text("\n".join(l for l in lines if not l.startswith("Rent,")) + "\n")
        self.refuse(d, expect=["Rent"])

    def test_an_unknown_account_kind_is_refused_by_name(self):
        d = self.setup_copy()
        text = (d / "map.csv").read_text().replace("Rent,expense", "Rent,widget")
        (d / "map.csv").write_text(text)
        self.refuse(d, expect=["widget", "Rent"])

    def test_a_classify_class_that_does_not_fit_the_sign_is_refused_by_name(self):
        d = self.setup_copy()
        # CUSTOMER PAYMENT lines are deposits; `expense` is a withdrawal class.
        (d / "classify.toml").write_text('[[rule]]\nmatch = "CUSTOMER PAYMENT"\nclass = "expense"\n')
        self.refuse(d, expect=["expense", "CUSTOMER PAYMENT"])

    def test_from_after_to_is_refused(self):
        self.refuse(self.setup_copy(), {"--from": "2026-12", "--to": "2026-10"}, expect=["2026-12", "--from", "from"])

    def test_more_than_36_months_is_refused(self):
        self.refuse(self.setup_copy(), {"--from": "2023-01", "--to": "2026-12"}, expect=["36"])


@unittest.skipUnless(HAVE_INGEST, "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class Copy(CashCase):
    def check_words(self, text):
        found = BANNED.search(text)
        self.assertIsNone(found, found and found.group(0))
        self.assertNotIn(EM_DASH, text)

    def test_help_uses_none_of_the_banned_words(self):
        code, out, err = run_cash(["--help"])
        self.assertEqual(code, 0, err)
        self.assertTrue(out.strip())
        self.check_words(out + err)

    def test_text_output_uses_none_of_the_banned_words_and_carries_the_notice(self):
        argv, _ = scenario_args("s1-clean")
        code, out, err = run_cash([*argv, "--out", str(self.tmpdir() / "out")])
        self.assertEqual(code, 1, err)
        self.check_words(out + err)
        self.assertIn(NOTICE, out)


NOT_COVERED = "month not covered by the bank files"
MEASURES = ("bank roll-forward", "receipts", "disbursements", "books cash")


def monthly_rolls(rows):
    return {p: r for (p, m), r in rows.items() if m == "bank roll-forward" and re.fullmatch(r"\d{4}-\d{2}", p)}


@unittest.skipUnless(HAVE_INGEST, "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class Decisions(CashCase):
    """The spec owner's decisions on the reviewer's findings (docs/cash-decisions.md)."""

    def rebased(self, name, d, to=None, bank=None):
        argv, _ = scenario_args(name, to)
        src = str(FIXTURES / name)
        argv = [a.replace(src, str(d)) for a in argv]
        if bank is not None:
            at, stop = argv.index("--bank"), argv.index("--from")
            argv[at + 1 : stop] = [str(b) for b in bank]
        return argv

    def copy(self, name):
        d = self.tmpdir() / name
        shutil.copytree(FIXTURES / name, d)
        return d

    def go(self, argv):
        out = self.tmpdir() / "out"
        code, stdout, stderr = run_cash([*argv, "--out", str(out)])
        rows = {(r["period"], r["measure"]): r for r in read_rows(out / "answers.csv")} if code in (0, 1) else {}
        return code, stdout + stderr, out, rows

    @staticmethod
    def without(argv, flag):
        at = argv.index(flag)
        return argv[:at] + argv[at + 2 :]

    @staticmethod
    def strip_balance(path):
        text = path.read_text(encoding="utf-8")
        stripped = re.sub(r"<LEDGERBAL>.*?</LEDGERBAL>", "", text, flags=re.DOTALL)
        assert stripped != text
        path.write_text(stripped, encoding="utf-8")

    def s4_without(self, month):
        d = self.copy("s4-two-years")
        (d / "bank" / f"statement-{month}.ofx").unlink()
        return d

    # 1. coverage is evidence, never "between two covered months"

    def test_an_ofx_month_with_no_statement_is_not_covered_and_nor_is_its_year(self):
        d = self.s4_without("2026-05")
        code, text, _out, rows = self.go(self.rebased("s4-two-years", d, bank=sorted((d / "bank").glob("*.ofx"))))
        self.assertEqual(code, 1, text)
        for measure in MEASURES:
            row = rows[("2026-05", measure)]
            self.assertEqual((row["state"], row["note"]), ("not proved", NOT_COVERED), measure)
        self.assertEqual(rows[("2026-04", "bank roll-forward")]["state"], "ties")
        june = rows[("2026-06", "bank roll-forward")]
        self.assertEqual(june["state"], "not proved")
        self.assertIn("2026-05", june["note"])
        self.assertEqual(rows[("2026-07", "bank roll-forward")]["state"], "ties")
        for key in (("FY2026", "all measures"), ("TTM 2026-12", "all measures")):
            self.assertEqual(rows[key]["state"], "not proved", key)
            self.assertTrue(rows[key]["note"].startswith("11 of 12 months"), key)
        gross = rows[("FY2026", "tax gross_receipts")]
        self.assertEqual((gross["state"], gross["note"]), ("not proved", "11 of 12 months"))
        self.assertEqual(rows[("FY2025", "bank roll-forward")]["state"], "ties")
        self.assertIn("fiscal year 2026 not proved (11 of 12 months)", text)

    def test_a_csv_month_with_no_line_is_not_covered_and_the_next_month_says_why(self):
        d = self.copy("s1-clean")
        text = (d / "bank.csv").read_text(encoding="utf-8")
        (d / "bank.csv").write_text("".join(l for l in text.splitlines(True) if not l.startswith("2026-11-")))
        code, text, _out, rows = self.go(self.rebased("s1-clean", d))
        self.assertEqual(code, 1, text)
        for measure in MEASURES:
            row = rows[("2026-11", measure)]
            self.assertEqual((row["state"], row["note"]), ("not proved", NOT_COVERED), measure)
        self.assertEqual(rows[("2026-10", "bank roll-forward")]["state"], "computed")
        december = rows[("2026-12", "bank roll-forward")]
        self.assertEqual(december["state"], "not proved")
        self.assertIn("2026-11", december["note"])
        self.assertNotIn("no --opening", december["note"])
        self.assertEqual(rows[("FY2026", "all measures")]["note"], "2 of 12 months")

    def test_an_empty_ofx_statement_still_covers_its_month_and_ties_at_zero(self):
        d = self.copy("s5-balance-break")
        november = (d / "bank" / "statement-2026-11.ofx").read_text(encoding="utf-8")
        december = re.sub(r"<STMTTRN>.*?</STMTTRN>\s*", "", november, flags=re.DOTALL)
        december = december.replace("<DTSTART>20261101</DTSTART>", "<DTSTART>20261201</DTSTART>")
        december = december.replace("<DTEND>20261201</DTEND>", "<DTEND>20270101</DTEND>")
        self.assertNotIn("<STMTTRN>", december)
        (d / "bank" / "statement-2026-12.ofx").write_text(december, encoding="utf-8")
        bank = sorted((d / "bank").glob("*.ofx"))
        argv = self.rebased("s5-balance-break", d, bank=bank)
        argv[argv.index("--to") + 1] = "2026-12"
        code, text, _out, rows = self.go(argv)
        self.assertEqual(code, 1, text)
        for measure in MEASURES:
            self.assertEqual(rows[("2026-12", measure)]["state"], "ties", measure)
        self.assertEqual(rows[("2026-12", "bank roll-forward")]["first"], 177500)
        self.assertEqual(rows[("2026-11", "bank roll-forward")]["state"], "differs")

    # 2. files.py is vendored and pinned

    def test_files_py_matches_its_vendor_lock_pin_and_the_header_read_lives_in_cash_read(self):
        lock = Path(files.__file__).resolve().parents[2] / "vendor.lock"
        if not lock.is_file():
            self.skipTest("no vendor.lock beside this package")
        entry = next(
            e for e in json.loads(lock.read_text(encoding="utf-8"))["entries"] if e["dest"].endswith("files.py")
        )
        self.assertEqual(hashlib.sha256(Path(files.__file__).read_bytes()).hexdigest(), entry["sha256"])
        self.assertFalse(hasattr(files, "read_with_header"))
        bank, head = cash_read.read(FIXTURES / "s5-balance-break" / "bank" / "statement-2026-10.ofx")
        self.assertEqual(
            (bank.kind, len(bank.records), head["statements"][0]["closing_minor"]), ("statement", 2, 140000)
        )
        csv_file, _head = cash_read.read(FIXTURES / "s1-clean" / "bank.csv")
        self.assertEqual((csv_file.kind, csv_file.statements), ("csv", []))

    # 3. the year's summary

    def test_a_year_ties_only_when_every_row_ties_roll_forward_included(self):
        d = self.copy("s4-two-years")
        argv = self.rebased("s4-two-years", d)
        _code, text, _out, _rows = self.go(argv)
        self.assertIn("fiscal year 2025 ties", text)
        self.assertIn("fiscal year 2026 differs", text)  # the return's gross receipts differ by 500.00
        no_tax = self.without(argv, "--tax")
        december = d / "bank" / "statement-2026-12.ofx"
        december.write_text(december.read_text(encoding="utf-8").replace("35260.00", "35000.00"), encoding="utf-8")
        _code, text, _out, rows = self.go(no_tax)
        self.assertEqual(rows[("FY2026", "bank roll-forward")]["state"], "differs")
        self.assertIn("fiscal year 2025 ties", text)
        self.assertIn("fiscal year 2026 differs", text)
        self.strip_balance(december)
        _code, text, _out, rows = self.go(no_tax)
        self.assertEqual(rows[("FY2026", "bank roll-forward")]["state"], "not proved")
        self.assertIn("fiscal year 2026 not proved (1 of 4 rows not proved)", text)

    def test_a_computed_closing_does_not_stop_a_tie_but_the_summary_says_so(self):
        books, bank = [], []
        for month in range(1, 13):
            day = date(2026, month, 15)
            for account, minor in (("Checking", 10000), ("Sales", -10000)):
                rec = {"type": "ledger_line", "account": account, "day": day.isoformat(), "amount_minor": minor}
                books.append({"record": rec, "file": "books.csv", "line": month})
            rec = {"type": "bank_line", "counterparty": {"name": "CUSTOMER"}}
            bank.append(
                files.Record(
                    "bank", "bank_line", f"id{month}", 10000, "USD", day, frozenset(), month, "bank.csv", "csv", rec
                )
            )
        result = cash.compute(
            books,
            [cash_read.BankFile("bank.csv", "csv", bank, [])],
            account="Checking",
            start="2026-01",
            end="2026-12",
            opening_minor=0,
            kinds={"Checking": "bank", "Sales": "revenue"},
        )
        self.assertIn("fiscal year 2026 ties (closing computed)", result["summary"])
        states = {r["state"] for r in result["rows"] if r["period"] == "FY2026"}
        self.assertEqual(states, {"ties", "computed"})

    # 5. one kind of bank file per month

    def test_a_csv_and_a_statement_file_for_the_same_month_are_refused_naming_both(self):
        d = self.copy("s5-balance-break")
        october = d / "oct.csv"
        october.write_text(
            "Date,Description,Amount,Transaction ID\n2026-10-06,CUSTOMER PAYMENT ACME,900.00,EX-00001\n"
            "2026-10-14,RENT HARBOR LANE,-500.00,EX-00002\n",
            encoding="utf-8",
        )
        bank = [october, *sorted((d / "bank").glob("*.ofx"))]
        code, text, _out, _rows = self.go(self.rebased("s5-balance-break", d, bank=bank))
        self.assertEqual(code, 2, text)
        for part in ("2026-10", "oct.csv", "statement-2026-10.ofx"):
            self.assertIn(part, text)

    # 6. amounts

    def test_opening_and_tax_amounts_take_plain_ascii_amounts_only(self):
        d = self.copy("s1-clean")
        for bad in ("1e30", "1e5", "$12", "NaN", "0x10", "1000.005", "99999999999999999999999999.99", "١٢٣"):
            with self.subTest(opening=bad):
                argv = self.rebased("s1-clean", d)
                argv[argv.index("--opening") + 1] = bad
                code, text, _out, _rows = self.go(argv)
                self.assertEqual(code, 2, text)
                self.assertIn("--opening", text)
                self.assertNotIn("Traceback", text)
        (d / "tax.csv").write_text("fiscal_year,line,amount\n2026,gross_receipts,1e40\n", encoding="utf-8")
        code, text, _out, _rows = self.go(self.rebased("s1-clean", d))
        self.assertEqual(code, 2, text)
        self.assertIn("--tax", text)
        for good, minor_units in (("1000", 100000), ("-5.5", -550), ("1,234.56", 123456)):
            self.assertEqual(cash.parse_amount(good, "--opening"), minor_units)

    # 7. notes say the real reason

    def test_notes_never_blame_a_missing_opening_that_was_given_or_an_earlier_month_that_does_not_exist(self):
        d = self.copy("s1-clean")
        argv = self.rebased("s1-clean", d)
        _code, _text, _out, rows = self.go(self.without(argv, "--opening"))
        rolls = monthly_rolls(rows)
        self.assertEqual({r["state"] for r in rolls.values()}, {"not proved"})
        self.assertIn("no --opening was given", rolls["2026-10"]["note"])
        self.assertNotIn("earlier month", rolls["2026-10"]["note"])
        d4 = self.s4_without("2025-06")
        _code, _text, _out, rows = self.go(self.rebased("s4-two-years", d4, bank=sorted((d4 / "bank").glob("*.ofx"))))
        july = rows[("2025-07", "bank roll-forward")]
        self.assertEqual(july["state"], "not proved")
        self.assertIn("2025-06", july["note"])
        self.assertNotIn("no --opening", july["note"])
        self.assertNotIn("no --opening", rows[("2025-06", "bank roll-forward")]["note"])

    # 8. a CSV month with a known opening is computed whatever the other months are

    def test_a_csv_month_then_a_statement_month_chain_from_the_opening(self):
        d = self.copy("s5-balance-break")
        october = d / "oct.csv"
        october.write_text(
            "Date,Description,Amount,Transaction ID\n2026-10-06,CUSTOMER PAYMENT ACME,900.00,EX-00001\n"
            "2026-10-14,RENT HARBOR LANE,-500.00,EX-00002\n",
            encoding="utf-8",
        )
        bank = [october, d / "bank" / "statement-2026-11.ofx"]
        code, text, _out, rows = self.go(self.rebased("s5-balance-break", d, bank=bank))
        self.assertEqual(code, 1, text)
        self.assertEqual(rows[("2026-10", "bank roll-forward")]["state"], "computed")
        self.assertEqual(rows[("2026-10", "bank roll-forward")]["first"], 140000)
        november = rows[("2026-11", "bank roll-forward")]
        self.assertEqual((november["state"], november["first"], november["second"]), ("differs", 185000, 177500))
        self.assertEqual(november["difference"], 7500)

    # 9. the receipts record every option that changes the answer

    def test_receipts_record_every_option_that_changes_the_answer(self):
        d = self.copy("s4-two-years")
        first = self.tmpdir() / "a"
        second = self.tmpdir() / "b"
        argv = self.rebased("s4-two-years", d)
        run_cash([*argv, "--out", str(first)])
        other = list(argv)
        other[other.index("--opening") + 1] = "5000.00"
        other += ["--fiscal-year-end", "6"]
        run_cash([*other, "--out", str(second)])
        inputs = [json.loads((p / "receipts.jsonl").read_text().splitlines()[0])["inputs"] for p in (first, second)]
        for key in (
            "opening_minor",
            "fiscal_year_end",
            "map_sha256",
            "classify_sha256",
            "tax_sha256",
            "account",
            "from",
            "to",
        ):
            self.assertIn(key, inputs[0])
        self.assertEqual((inputs[0]["opening_minor"], inputs[0]["fiscal_year_end"]), (100000, 12))
        self.assertEqual((inputs[1]["opening_minor"], inputs[1]["fiscal_year_end"]), (500000, 6))
        self.assertEqual(inputs[0]["map_sha256"], hashlib.sha256((d / "map.csv").read_bytes()).hexdigest())
        self.assertEqual(inputs[0]["classify_sha256"], hashlib.sha256((d / "classify.toml").read_bytes()).hexdigest())
        self.assertEqual(inputs[0]["tax_sha256"], hashlib.sha256((d / "tax.csv").read_bytes()).hexdigest())

    # 11. --classify

    def test_classify_reads_single_quoted_literal_strings_and_refuses_other_keys_saying_so(self):
        d = self.copy("s1-clean")
        text = (d / "classify.toml").read_text(encoding="utf-8")
        self.assertNotIn("'", text)
        self.assertNotIn("\\", text)
        (d / "classify.toml").write_text(text.replace('"', "'"), encoding="utf-8")
        code, out_text, out, _rows = self.go(self.rebased("s1-clean", d))
        self.assertEqual(code, 1, out_text)
        self.assertEqual(read_rows(out / "answers.csv"), read_rows(FIXTURES / "s1-clean" / "answer-key.csv"))
        (d / "classify.toml").write_text(text + 'note = "x"\n', encoding="utf-8")
        code, out_text, _out, _rows = self.go(self.rebased("s1-clean", d))
        self.assertEqual(code, 2, out_text)
        self.assertIn("note", out_text)
        self.assertIn("only match and class", out_text)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_INGEST, "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class OptionalTaxLines(CashCase):
    """returns_allowances and cost_of_goods_sold get no row of their own: shown in the notes, never in the exit code."""

    def test_optional_tax_lines_leave_s4_rows_and_exit_code_unchanged_with_the_values_in_the_notes(self):
        argv, _d = scenario_args("s4-two-years")
        base = self.tmpdir() / "base"
        code0, _out0, _err0 = run_cash([*argv, "--out", str(base)])
        want = read_rows(base / "answers.csv")
        at = argv.index("--tax")
        tax = self.tmpdir() / "tax.csv"
        original = Path(argv[at + 1]).read_text(encoding="utf-8")
        tax.write_text(
            original.rstrip("\n") + "\n2026,returns_allowances,120.00\n2026,cost_of_goods_sold,50.00\n",
            encoding="utf-8",
        )
        argv[at + 1] = str(tax)
        out = self.tmpdir() / "with"
        code, _stdout, _stderr = run_cash([*argv, "--out", str(out)])
        got = read_rows(out / "answers.csv")
        self.assertEqual(code, code0)
        self.assertEqual(len(got), len(want))
        also = "return also states returns_allowances 120.00; return also states cost_of_goods_sold 50.00"
        for g, w in zip(got, want):
            with self.subTest(period=w["period"], measure=w["measure"]):
                self.assertNotIn("returns_allowances", g["measure"])
                self.assertNotIn("cost_of_goods_sold", g["measure"])
                for col in ("period", "measure", "first", "second", "difference", "state"):
                    self.assertEqual(g[col], w[col])
                if g["period"] == "FY2026" and g["measure"].startswith("tax "):
                    self.assertEqual(g["note"], f"{w['note']}; {also}" if w["note"] else also)
                else:
                    self.assertEqual(g["note"], w["note"])


@unittest.skipUnless(HAVE_INGEST, "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class UndatedLines(CashCase):
    """A books line with no readable date in the bank account or a revenue or expense account is refused, naming the
    line; in an "other" account it is a note and the answers do not change. Quarter Ingest already refuses an undated
    row in a QuickBooks Online CSV; the computation's own rule is tested on Ingest's items with one date taken out."""

    def test_an_undated_revenue_row_in_the_books_file_is_refused_naming_the_line(self):
        argv, d = scenario_args("s1-clean")
        text = (d / "books.csv").read_text(encoding="utf-8")
        row = ',10/20/2026,Deposit,,Customer Payment Blue,,Operating Checking,-800.00,"-2,000.00"'
        self.assertEqual(text.count(row), 1)
        books = self.tmpdir() / "books.csv"
        books.write_text(text.replace(row, row.replace("10/20/2026", "", 1)), encoding="utf-8")
        argv[0] = str(books)
        code, stdout, stderr = run_cash([*argv, "--out", str(self.tmpdir() / "out")])
        self.assertEqual(code, 2)
        self.assertRegex(stdout + stderr, r"line \d+")

    def compute_with_undated(self, account_name, *, n):
        """s1 through compute, with the date taken out of the n-th ledger line of account_name."""
        from quarter import files
        from quarter.nickel import cash as cash_job
        from quarter.nickel import cash_read

        _argv, d = scenario_args("s1-clean")
        _head, items = files.run(d / "books.csv", "books")
        hit = [it for it in items if (it.get("record") or {}).get("account") == account_name]
        self.assertGreater(len(hit), n)
        for key in ("day", "occurred_at"):
            hit[n]["record"].pop(key, None)
        bank, _h = cash_read.read(d / "bank.csv")
        kinds = cash_job.read_map((d / "map.csv").read_text(encoding="utf-8"))
        rules = cash_job.read_classify((d / "classify.toml").read_text(encoding="utf-8"))
        return lambda: cash_job.compute(
            items, [bank], account=ACCOUNT, start="2026-10", end="2026-12", opening_minor=100000, kinds=kinds,
            rules=rules,
        )  # fmt: skip

    def test_an_undated_revenue_line_is_refused_naming_file_and_line(self):
        from quarter.nickel.cash import CashError

        run = self.compute_with_undated("Sales", n=1)
        with self.assertRaises(CashError) as got:
            run()
        said = str(got.exception)
        self.assertIn("no readable date", said)
        self.assertIn("Sales", said)
        self.assertRegex(said, r"books\.csv line \d+")

    def test_an_undated_bank_account_line_is_refused(self):
        from quarter.nickel.cash import CashError

        with self.assertRaises(CashError):
            self.compute_with_undated(ACCOUNT, n=0)()

    def test_an_undated_other_line_is_a_note_and_the_answers_do_not_change(self):
        from quarter import files
        from quarter.nickel import cash as cash_job
        from quarter.nickel import cash_read

        _argv, d = scenario_args("s1-clean")
        _head, items = files.run(d / "books.csv", "books")
        bank, _h = cash_read.read(d / "bank.csv")
        kinds = cash_job.read_map((d / "map.csv").read_text(encoding="utf-8"))
        rules = cash_job.read_classify((d / "classify.toml").read_text(encoding="utf-8"))
        base = cash_job.compute(
            items, [bank], account=ACCOUNT, start="2026-10", end="2026-12", opening_minor=100000, kinds=kinds,
            rules=rules,
        )  # fmt: skip
        got = self.compute_with_undated("Owner Contributions", n=0)()
        self.assertEqual(got["rows"], base["rows"])
        self.assertTrue(any("have no date and were left out" in n for n in got["notes"]))
