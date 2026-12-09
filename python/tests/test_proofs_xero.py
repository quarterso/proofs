# SPDX-License-Identifier: Apache-2.0
"""Proofs on Xero General Ledger Detail exports (lane 2 of the Xero ledger work).

Written from the brief, the spec (ingest-xero-ledger, point 5), Lane 1's decisions and FORMATS, and Lane 1's synthetic
workbooks. Nothing here is read from the Proofs code that handles Xero.

Inputs are in tests/fixtures/xero. The gl-*.xlsx files are copied byte for byte from Quarter Ingest's
fixtures/xero (branch xero-ledger): gl-one-sided-payment, gl-identical-payments, gl-split-payment,
gl-two-split-payments and gl-all-row-kinds. gl-two-one-sided.xlsx is made by make-two-one-sided.py from the same
generator. Every name and amount is invented. The genuine Xero demo exports are not used anywhere.

The rules (PM, spec point 5 and since):
- tie-out: every account a one-sided transaction touches (the line's own account and each account in its Related
  account) is `not proved (one-sided transaction: row N)`, all rows if several, never `ties`.
- cash: may use a one-sided transaction (the bank side is what it measures) and lists its rows in its notes.
- Two identical same-day payments: anomalies reports a duplicate, cash counts both deposits.
- Split payments: one 100.00 bank line against 60.00 + 40.00 receivable lines counts 100.00 once; two split payments
  (100 / 60 + 40 and 50 / 30 + 20) count 150.00.
- The invoice (a receivable debit, a tax credit and two alike revenue credits) is one entry, read whole by tie-out.

These tests need QUARTER_INGEST_BIN and a binary with the Xero ledger reader. The released 0.3.10 refuses these files:
the tests then skip, with that reason. Tests that need Proofs changes fail until those changes land.
"""

import contextlib
import csv
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quarter import files, proofs

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "xero"
HAVE_INGEST = bool(os.environ.get("QUARTER_INGEST_BIN"))
SKIP_REASON = "set QUARTER_INGEST_BIN to the built quarter-ingest to run"
NO_XERO = (
    "this quarter-ingest has no Xero ledger reader (the released 0.3.10 refuses these files; needs Lane 1's build)"
)
BANNED = re.compile(r"\b(proves|seal|verified|QoE|audit|assurance|safe|fraud|observability)\b", re.IGNORECASE)
EM_DASH = chr(0x2014)
BANK = "Checking Account"
PHRASE = "not proved (one-sided transaction: row"

# The copied workbooks, pinned: a changed byte is a changed fixture.
SHA256 = {
    "gl-all-row-kinds.xlsx": "411d32d97c6d57c57b42b093f0d74fff855aff85a76a8f5263bf6196f9b8b649",
    "gl-identical-payments.xlsx": "400e7194c48c9bba3f9b48e91b4b06be6547bd2b38c64f0439bc43884e41cef8",
    "gl-one-sided-payment.xlsx": "f868565b1704f83bf304edd2e5ebbe557796381bac09fd3d9956fe5fb3b3c1c3",
    "gl-split-payment.xlsx": "ecdf4a8d6c8a232a8e9edb358a5678631044e95c897a010b0e455268514f337f",
    "gl-two-one-sided.xlsx": "41e50f41874e0fe46c4564b23ef1ce299d4a2da8a14d4e8c84e89d4c2d36a6ab",
    "gl-two-split-payments.xlsx": "f219d4220da2be4fa7f6202ec27c10d5220c5dd1dd56f0a083f9387da3f55754",
}

_probe = {}


def xero_reader_missing():
    """The reason to skip, or None when the binary reads a Xero ledger. Probed once."""
    if "reason" not in _probe:
        reason = None
        if not HAVE_INGEST:
            reason = SKIP_REASON
        else:
            try:
                files.run(FIXTURES / "gl-split-payment.xlsx")
            except files.ReadRefused:
                reason = NO_XERO
        _probe["reason"] = reason
    return _probe["reason"]


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = proofs.main(argv)
        except SystemExit as stop:  # argparse exits for usage errors
            code = stop.code if isinstance(stop.code, int) else (0 if stop.code is None else 2)
    return code, out.getvalue(), err.getvalue()


def all_text(directory):
    """Every text file an answers folder holds, joined."""
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(Path(directory).iterdir()) if p.is_file())


def entries_of(path):
    """(head, ledger_line records) of a workbook, read as Proofs reads it."""
    head, items = files.run(FIXTURES / path)
    return head, [i for i in items if i["record"]["type"] == "ledger_line"]


class XeroCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reason = xero_reader_missing()
        if reason:
            raise unittest.SkipTest(reason)

    def tmpdir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name).resolve()

    # ----- tie-out -----

    def tie(self, books, trial_balance):
        out = self.tmpdir() / "answers"
        code, text, err = run_main(
            ["tie-out", str(FIXTURES / books), "--trial-balance", str(trial_balance), "--out", str(out), "--json"]
        )
        self.assertIn(code, (0, 1), err)
        result = json.loads(text)
        return code, result, {a["account"]: a for a in result["answers"]}, out

    def tie_text(self, books, trial_balance):
        out = self.tmpdir() / "answers"
        code, text, err = run_main(
            ["tie-out", str(FIXTURES / books), "--trial-balance", str(trial_balance), "--out", str(out)]
        )
        self.assertIn(code, (0, 1), err)
        return code, text, all_text(out)

    # ----- cash -----

    def cash(self, books, bank, opening):
        out = self.tmpdir() / "cash"
        code, text, err = run_main(
            [
                "cash", str(FIXTURES / books), "--bank", str(FIXTURES / bank), "--account", BANK,
                "--map", str(FIXTURES / "map.csv"), "--classify", str(FIXTURES / "classify.toml"),
                "--opening", opening, "--from", "2026-11", "--to", "2026-11", "--out", str(out),
            ]
        )  # fmt: skip
        self.assertIn(code, (0, 1), err + text)  # 1: some measure differs, which is an answer, not a failure
        with open(out / "answers.csv", newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        with open(out / "lines.csv", newline="", encoding="utf-8") as fh:
            lines = list(csv.DictReader(fh))
        month = {r["measure"]: r for r in rows if r["period"] == "2026-11"}
        return month, lines, text, out

    def books_lines(self, lines, book_file):
        """The amounts (minor units) of the books file's lines that cash used."""
        return sorted(int(ln["amount_minor"]) for ln in lines if ln["file"] == book_file)


class Fixtures(unittest.TestCase):
    def test_the_copied_workbooks_are_byte_for_byte_what_lane_1_wrote(self):
        for name, digest in SHA256.items():
            with self.subTest(file=name):
                self.assertEqual(hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest(), digest)

    def test_the_hand_written_inputs_are_plain_ascii_with_no_em_dash(self):
        for path in FIXTURES.glob("*.csv"):
            with self.subTest(file=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertNotIn(EM_DASH, text)
                self.assertTrue(text.isascii())


class WhatTheLedgersRead(XeroCase):
    """What Ingest hands to Proofs for these files (Lane 1's contract); the Proofs rules below stand on it."""

    def test_the_one_sided_payment_is_listed_in_the_head_with_its_row(self):
        head, lines = entries_of("gl-one-sided-payment.xlsx")
        self.assertEqual(head["format"], "xero-general-ledger-detail")
        self.assertEqual(len(head["one_sided"]), 1)
        one = head["one_sided"][0]
        self.assertEqual((one["account"], one["rows"], one["related"]), (BANK, [8], "120 - Accounts Receivable"))
        single = [ln for ln in lines if ln["record"]["entry_basis"] == "single"]
        self.assertEqual([ln["line"] for ln in single], [8])

    def test_two_one_sided_payments_are_two_entries_each_with_its_row(self):
        head, _ = entries_of("gl-two-one-sided.xlsx")
        self.assertEqual([o["rows"] for o in head["one_sided"]], [[8], [9]])

    def test_files_with_every_side_present_list_nothing_one_sided(self):
        for name in ("gl-all-row-kinds", "gl-identical-payments", "gl-split-payment", "gl-two-split-payments"):
            with self.subTest(file=name):
                head, _ = entries_of(f"{name}.xlsx")
                self.assertEqual(head.get("one_sided") or [], [])

    def test_identical_payments_are_two_entries(self):
        _, lines = entries_of("gl-identical-payments.xlsx")
        bank = [ln["record"]["entry"] for ln in lines if ln["record"]["account"] == BANK]
        self.assertEqual(len(bank), 2)
        self.assertEqual(len(set(bank)), 2)

    def test_a_split_payment_is_one_entry_of_three_lines(self):
        _, lines = entries_of("gl-split-payment.xlsx")
        self.assertEqual(len(lines), 3)
        self.assertEqual(len({ln["record"]["entry"] for ln in lines}), 1)

    def test_two_split_payments_are_one_entry_of_six_lines(self):
        _, lines = entries_of("gl-two-split-payments.xlsx")
        self.assertEqual(len(lines), 6)
        self.assertEqual(len({ln["record"]["entry"] for ln in lines}), 1)

    def test_the_invoice_is_one_entry_of_four_lines(self):
        _, lines = entries_of("gl-all-row-kinds.xlsx")
        invoice = [ln for ln in lines if ln["record"]["transaction_type"] == "Receivable Invoice"]
        self.assertEqual(len(invoice), 4)
        self.assertEqual(len({ln["record"]["entry"] for ln in invoice}), 1)
        self.assertEqual(sum(ln["record"]["amount_minor"] for ln in invoice), 0)


class TieOutOneSided(XeroCase):
    """Fixture (c): a bank payment whose receivable side is not in the file."""

    TB = FIXTURES / "trial-balance-one-sided.csv"

    def test_the_account_of_the_line_is_not_proved_and_names_the_row(self):
        code, result, by, _ = self.tie("gl-one-sided-payment.xlsx", self.TB)
        answer = by[BANK]
        self.assertNotEqual(answer["kind"], "tied")
        self.assertIn(f"{PHRASE} 8)", json.dumps(answer))
        self.assertFalse(result["ties"])
        self.assertNotEqual(code, 0)

    def test_the_account_named_as_related_is_not_proved_either(self):
        # The line's Related account reads "120 - Accounts Receivable"; the trial balance writes "Accounts Receivable",
        # and that account has no section in the file at all.
        _, _, by, _ = self.tie("gl-one-sided-payment.xlsx", self.TB)
        answer = by["Accounts Receivable"]
        self.assertNotEqual(answer["kind"], "tied")
        self.assertIn(f"{PHRASE} 8)", json.dumps(answer))

    def test_an_account_the_transaction_does_not_touch_still_ties(self):
        _, _, by, _ = self.tie("gl-one-sided-payment.xlsx", self.TB)
        self.assertEqual(by["Rent"]["kind"], "tied")
        self.assertNotIn("not proved", json.dumps(by["Rent"]))

    def test_the_summary_and_the_answers_file_say_it_in_the_same_words(self):
        _, text, files_text = self.tie_text("gl-one-sided-payment.xlsx", self.TB)
        self.assertIn(f"{PHRASE} 8)", text)
        self.assertIn(f"{PHRASE} 8)", files_text)

    def test_every_row_is_named_when_there_are_several(self):
        tb = FIXTURES / "trial-balance-two-one-sided.csv"
        _, _, by, _ = self.tie("gl-two-one-sided.xlsx", tb)
        for account in (BANK, "Accounts Receivable"):
            with self.subTest(account=account):
                answer = by[account]
                self.assertNotEqual(answer["kind"], "tied")
                text = json.dumps(answer)
                self.assertRegex(text, r"not proved \(one-sided transaction: rows? ")
                self.assertRegex(text, r"\b8\b")
                self.assertRegex(text, r"\b9\b")
        self.assertEqual(by["Rent"]["kind"], "tied")

    def test_no_account_of_a_file_with_every_side_present_is_called_one_sided(self):
        _, _, by, _ = self.tie("gl-all-row-kinds.xlsx", FIXTURES / "trial-balance-all-row-kinds.csv")
        self.assertNotIn("one-sided transaction", json.dumps(list(by.values())))

    def test_the_words_follow_the_house_rules(self):
        _, text, files_text = self.tie_text("gl-one-sided-payment.xlsx", self.TB)
        for said in (text, files_text):
            self.assertIsNone(BANNED.search(said))
            self.assertNotIn(EM_DASH, said)


class TieOutInvoice(XeroCase):
    """The invoice (receivable 1,080.00 against tax 80.00 and two alike revenue lines of 500.00) is one entry."""

    TB = FIXTURES / "trial-balance-all-row-kinds.csv"
    LEDGER = "gl-all-row-kinds.xlsx"

    def test_every_account_of_the_file_ties_to_its_trial_balance_line(self):
        _, _, by, _ = self.tie(self.LEDGER, self.TB)
        for account in (BANK, "Accounts Receivable", "Historical Adjustment", "Rent", "Sales Tax", "Studio Sales"):
            with self.subTest(account=account):
                self.assertEqual(by[account]["kind"], "tied")

    def test_two_alike_lines_of_the_one_entry_are_not_a_posted_twice_entry(self):
        # The trial balance says Studio Sales is 500.00 where the ledger holds 1,000.00: if the second alike line
        # were read as a second copy of an entry, it would explain the whole difference. It is one entry, so
        # nothing explains it and the difference stays open.
        text = self.TB.read_text(encoding="utf-8")
        text = text.replace('Studio Sales,,"1,000.00"', "Studio Sales,,500.00")
        text = text.replace('Opening Equity,,"11,000.00"', 'Opening Equity,,"11,500.00"')
        short = self.tmpdir() / "trial-balance.csv"
        short.write_text(text, encoding="utf-8")
        _, _, by, _ = self.tie(self.LEDGER, short)
        answer = by["Studio Sales"]
        self.assertEqual(answer["kind"], "differs")
        self.assertEqual(answer["difference_minor"], -50000)
        self.assertEqual(answer["explained"], [])
        self.assertEqual(answer["unexplained_minor"], -50000)


class Anomalies(XeroCase):
    def anomalies(self, books):
        out = self.tmpdir() / "answers"
        code, text, err = run_main(["anomalies", str(FIXTURES / books), "--out", str(out), "--json"])
        self.assertIn(code, (0, 1), err)
        return json.loads(text)

    def test_two_identical_same_day_payments_are_reported_as_a_duplicate(self):
        result = self.anomalies("gl-identical-payments.xlsx")
        self.assertEqual(result["entries"], 2)
        found = [a for a in result["answers"] if a["kind"] == "duplicate"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["amount_minor"], 12500)
        self.assertEqual(found[0]["day"], "2026-11-11")
        self.assertNotEqual(found[0]["entry"], found[0]["other"])

    def test_a_split_payment_is_not_a_duplicate(self):
        for name in ("gl-split-payment.xlsx", "gl-two-split-payments.xlsx"):
            with self.subTest(file=name):
                result = self.anomalies(name)
                self.assertEqual(result["counts"]["duplicate"], 0)
                self.assertEqual(result["entries"], 1)

    def test_an_invoice_with_two_alike_lines_is_not_a_duplicate_of_itself(self):
        result = self.anomalies("gl-all-row-kinds.xlsx")
        self.assertEqual(result["counts"]["duplicate"], 0)
        self.assertEqual(result["entries"], 5)


class CashOneSided(XeroCase):
    def test_the_bank_side_is_measured(self):
        month, _, _, _ = self.cash("gl-one-sided-payment.xlsx", "bank-one-sided.csv", "5000.00")
        self.assertEqual((month["books cash"]["first"], month["books cash"]["second"]), ("-950.00", "-950.00"))
        self.assertEqual(month["books cash"]["state"], "ties")
        self.assertEqual(month["receipts"]["first"], "250.00")
        self.assertEqual(month["disbursements"]["first"], "1200.00")
        self.assertEqual(month["disbursements"]["second"], "1200.00")
        self.assertEqual(month["disbursements"]["state"], "ties")
        self.assertEqual(month["bank roll-forward"]["first"], "4050.00")

    def test_the_one_sided_row_is_listed_in_the_notes(self):
        _, _, text, out = self.cash("gl-one-sided-payment.xlsx", "bank-one-sided.csv", "5000.00")
        mention = re.search(r"one-sided[^\n]{0,200}", text + "\n" + all_text(out), re.IGNORECASE)
        self.assertIsNotNone(mention, "no note names the one-sided transaction")
        self.assertRegex(mention.group(0), r"\b8\b")

    def test_every_row_is_listed_when_there_are_several(self):
        month, _, text, out = self.cash("gl-two-one-sided.xlsx", "bank-two-one-sided.csv", "5000.00")
        self.assertEqual((month["books cash"]["first"], month["books cash"]["second"]), ("-775.00", "-775.00"))
        mention = re.search(r"one-sided[^\n]{0,200}", text + "\n" + all_text(out), re.IGNORECASE)
        self.assertIsNotNone(mention, "no note names the one-sided transactions")
        self.assertRegex(mention.group(0), r"\b8\b")
        self.assertRegex(mention.group(0), r"\b9\b")

    def test_a_file_with_every_side_present_has_no_one_sided_note(self):
        _, _, text, out = self.cash("gl-split-payment.xlsx", "bank-split.csv", "1000.00")
        self.assertNotIn("one-sided", (text + all_text(out)).lower())

    def test_the_words_follow_the_house_rules(self):
        _, _, text, out = self.cash("gl-one-sided-payment.xlsx", "bank-one-sided.csv", "5000.00")
        said = text + "\n" + all_text(out)
        self.assertIsNone(BANNED.search(said))
        self.assertNotIn(EM_DASH, said)


class CashPayments(XeroCase):
    def test_two_identical_payments_count_both_deposits(self):
        month, lines, _, _ = self.cash("gl-identical-payments.xlsx", "bank-identical.csv", "2000.00")
        self.assertEqual(month["receipts"]["first"], "250.00")
        self.assertEqual((month["books cash"]["first"], month["books cash"]["second"]), ("250.00", "250.00"))
        self.assertEqual(month["books cash"]["state"], "ties")
        self.assertEqual(self.books_lines(lines, "gl-identical-payments.xlsx"), [12500, 12500])
        self.assertEqual(month["bank roll-forward"]["first"], "2250.00")

    def test_a_split_payment_counts_its_bank_line_once(self):
        month, lines, _, _ = self.cash("gl-split-payment.xlsx", "bank-split.csv", "1000.00")
        self.assertEqual(month["receipts"]["first"], "100.00")
        self.assertEqual((month["books cash"]["first"], month["books cash"]["second"]), ("100.00", "100.00"))
        self.assertEqual(month["books cash"]["state"], "ties")
        self.assertEqual(self.books_lines(lines, "gl-split-payment.xlsx"), [10000])

    def test_two_split_payments_count_150_00(self):
        month, lines, _, _ = self.cash("gl-two-split-payments.xlsx", "bank-two-split.csv", "1000.00")
        self.assertEqual(month["receipts"]["first"], "150.00")
        self.assertEqual((month["books cash"]["first"], month["books cash"]["second"]), ("150.00", "150.00"))
        self.assertEqual(month["books cash"]["state"], "ties")
        self.assertEqual(self.books_lines(lines, "gl-two-split-payments.xlsx"), [5000, 10000])
        self.assertEqual(month["bank roll-forward"]["first"], "1150.00")


if __name__ == "__main__":
    unittest.main()
