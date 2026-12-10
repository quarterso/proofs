# SPDX-License-Identifier: Apache-2.0
"""Proofs on Xero General Ledger Detail exports (lane 2 of the Xero ledger work).

Written from the brief, the spec (ingest-xero-ledger, point 5), Lane 1's decisions and FORMATS, and Lane 1's synthetic
workbooks. Nothing here is read from the Proofs code that handles Xero.

Inputs are in tests/fixtures/xero. The gl-*.xlsx files are copied byte for byte from Quarter Ingest's
fixtures/xero (branch xero-ledger): gl-one-sided-payment, gl-identical-payments, gl-split-payment,
gl-two-split-payments, gl-all-row-kinds, gl-opening-not-stated and gl-two-invoices-shared-tax-reference.
gl-two-one-sided.xlsx is made by
make-two-one-sided.py, and gl-identical-one-sided.xlsx, gl-one-sided-lower-case.xlsx and gl-identical-invoices.xlsx by make-more-one-sided.py,
from the same generator. Every name and amount is invented. The genuine Xero demo exports are not used anywhere.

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
from quarter.nickel import anomalies as anomalies_job
from quarter.nickel import ledger_head
from quarter.nickel import tie_out as tie_job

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
    "gl-identical-invoices.xlsx": "66f0ce8d9dbe4e4f38c9978cc67b5eef0e61d7fe9fa39bd0cdd16c70d15af920",
    "gl-identical-one-sided.xlsx": "f5b692d080f23be4883b7d2ef56f99a36bdd563fa85c79eb0b5686f07cd5fd09",
    "gl-identical-payments.xlsx": "400e7194c48c9bba3f9b48e91b4b06be6547bd2b38c64f0439bc43884e41cef8",
    "gl-one-sided-lower-case.xlsx": "cbfcc5766315cffd7565ef41652b8bd42edfcf6ead8baeb545338c89dc5f440a",
    "gl-one-sided-payment.xlsx": "f868565b1704f83bf304edd2e5ebbe557796381bac09fd3d9956fe5fb3b3c1c3",
    "gl-opening-not-stated.xlsx": "5591414d1da431af11c20eb1371a3dc8fa9530bc9da6c96ae0c72ff3c0a73f23",
    "gl-split-payment.xlsx": "ecdf4a8d6c8a232a8e9edb358a5678631044e95c897a010b0e455268514f337f",
    "gl-two-one-sided.xlsx": "41e50f41874e0fe46c4564b23ef1ce299d4a2da8a14d4e8c84e89d4c2d36a6ab",
    "gl-two-invoices-shared-tax-reference.xlsx": "6e30a90595aaff391bdb94c6152763ca189568d1f8ff4e847affe362759e2e4f",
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

    def test_two_identical_same_day_one_sided_payments_are_reported_as_a_duplicate(self):
        # Rows 8 and 9 each name Accounts Receivable, which has no section: both are one-sided (entry_basis single).
        _head, lines = entries_of("gl-identical-one-sided.xlsx")
        self.assertEqual({ln["record"]["entry_basis"] for ln in lines}, {"single"})
        result = self.anomalies("gl-identical-one-sided.xlsx")
        found = [a for a in result["answers"] if a["kind"] == "duplicate"]
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["amount_minor"], found[0]["day"]), (12500, "2026-11-11"))
        self.assertNotEqual(found[0]["entry"], found[0]["other"])
        self.assertIn("single lines (partner unknown) compared", anomalies_job.summary(result))

    def test_a_one_sided_payment_alone_is_not_a_duplicate(self):
        self.assertEqual(self.anomalies("gl-one-sided-payment.xlsx")["counts"]["duplicate"], 0)


class TieOutLowerCaseRelated(XeroCase):
    def test_a_lower_case_related_account_still_leaves_its_account_not_proved(self):
        # Related reads "120 - accounts receivable"; the trial balance writes "Accounts Receivable".
        _, result, by, _ = self.tie("gl-one-sided-lower-case.xlsx", FIXTURES / "trial-balance-one-sided.csv")
        self.assertEqual(by["Accounts Receivable"]["kind"], "not_proved")
        self.assertIn(f"{PHRASE} 8)", json.dumps(by["Accounts Receivable"]))
        self.assertEqual([a["account"] for a in result["answers"]].count("Accounts Receivable"), 1)
        self.assertFalse([a for a in result["answers"] if a["account"] == "accounts receivable"])
        self.assertFalse(result["ties"])


class TieOutCopies(XeroCase):
    """Xero entry ids carry no copy number. Entries of the same content in different entries are a possible duplicate:
    a note for review, never an explanation (two separate identical invoices look the same)."""

    ONCE = FIXTURES / "trial-balance-identical-once.csv"
    BOTH = FIXTURES / "trial-balance-identical-invoices.csv"
    WORDS = "possible duplicate for review: two entries with the same accounts, amounts and day: rows"

    def states(self, books, trial_balance):
        code, result, by, _ = self.tie(books, trial_balance)
        return code, result["counts"], result["ties"], {a: (x["kind"], x["unexplained_minor"]) for a, x in by.items()}

    def without_the_content_check(self, books, trial_balance):
        original = tie_job._look_alikes
        tie_job._look_alikes = lambda lines, contents: []
        try:
            return self.states(books, trial_balance)
        finally:
            tie_job._look_alikes = original

    def test_two_identical_payments_with_the_payment_in_the_trial_balance_once_are_flagged_not_explained(self):
        code, result, by, _ = self.tie("gl-identical-payments.xlsx", self.ONCE)
        for account in (BANK, "Accounts Receivable"):
            with self.subTest(account=account):
                self.assertEqual(by[account]["kind"], "differs")
                self.assertEqual(by[account]["explained"], [])
                self.assertIn(self.WORDS, by[account]["why"])
        self.assertIn("rows 8, 9", by[BANK]["why"])
        self.assertIn("rows 16, 17", by["Accounts Receivable"]["why"])
        self.assertNotIn("duplicated_entry", json.dumps(result))
        self.assertEqual(code, 1)

    def test_it_changes_no_state_count_or_exit_code(self):
        for books, tb in (("gl-identical-payments.xlsx", self.ONCE), ("gl-identical-invoices.xlsx", self.BOTH)):
            with self.subTest(books=books):
                self.assertEqual(self.states(books, tb), self.without_the_content_check(books, tb))

    def test_two_separate_identical_invoices_that_the_trial_balance_holds_both_of_still_tie_and_are_flagged(self):
        code, result, by, _ = self.tie("gl-identical-invoices.xlsx", self.BOTH)
        self.assertEqual(code, 0)
        self.assertTrue(result["ties"])
        self.assertEqual({a["kind"] for a in result["answers"]} - {"tied"}, set())
        for account in ("Accounts Receivable", "Studio Sales"):
            with self.subTest(account=account):
                self.assertIn(self.WORDS, by[account]["why"])
        self.assertIn(self.WORDS, by["Accounts Receivable"]["why"])
        self.assertIn("rows 8, 9", by["Accounts Receivable"]["why"])
        self.assertIn("rows 16, 17", by["Studio Sales"]["why"])
        _, text, files_text = self.tie_text("gl-identical-invoices.xlsx", self.BOTH)
        self.assertIn(self.WORDS, text)
        self.assertIn(self.WORDS, files_text)

    def test_cash_is_unchanged_by_it(self):
        original = tie_job._look_alikes
        with_check, _, _, _ = self.cash("gl-identical-payments.xlsx", "bank-identical.csv", "2000.00")
        tie_job._look_alikes = lambda lines, contents: []
        try:
            without, _, _, _ = self.cash("gl-identical-payments.xlsx", "bank-identical.csv", "2000.00")
        finally:
            tie_job._look_alikes = original
        self.assertEqual(with_check, without)

    def test_alike_lines_inside_one_entry_are_not_flagged(self):
        _, _, by, _ = self.tie("gl-all-row-kinds.xlsx", FIXTURES / "trial-balance-all-row-kinds.csv")
        self.assertNotIn("possible duplicate", json.dumps(list(by.values())))

    def test_entries_that_differ_in_content_are_not_flagged(self):
        lines = [
            {"file": "a.xlsx", "line": n, "entry": e, "account": acct, "minor": m, "day": "2026-11-11", "type": "P"}
            for n, (e, acct, m) in enumerate(
                [
                    ("pair-8-16", "Bank", 100),
                    ("pair-8-16", "AR", -100),
                    ("pair-9-17", "Bank", 100),
                    ("pair-9-17", "AR", -90),
                ]
            )
        ]
        self.assertEqual(
            tie_job._look_alikes([ln for ln in lines if ln["account"] == "Bank"], tie_job._contents(lines)), []
        )

    def test_an_invoice_with_two_alike_lines_posted_twice_is_one_group_of_the_two_entries(self):
        lines = []
        for entry in ("txn-8", "txn-20"):
            for acct, m in (("Sales", -50), ("Sales", -50), ("AR", 100)):
                lines.append(
                    {"file": "a.xlsx", "line": len(lines), "entry": entry, "account": acct, "minor": m,
                     "day": "2026-11-12", "type": "Receivable Invoice"}
                )  # fmt: skip
        sales = [ln for ln in lines if ln["account"] == "Sales"]
        groups = tie_job._look_alikes(sales, tie_job._contents(lines))
        self.assertEqual(len(groups), 1)  # one group: the two entries, each with its two alike lines
        self.assertEqual({ln["entry"] for ln in groups[0]}, {"txn-8", "txn-20"})

    def test_quickbooks_style_ids_are_never_flagged_by_content(self):
        lines = [
            {"file": "a.csv", "line": n, "entry": e, "account": "Bank", "minor": 100, "day": "2026-11-11", "type": None}
            for n, e in enumerate(("1001", "1002"))
        ]
        self.assertEqual(tie_job._look_alikes(lines, tie_job._contents(lines)), [])


class TieOutNoOpening(XeroCase):
    TB = FIXTURES / "trial-balance-opening-not-stated.csv"
    NOTE = "the ledger states no opening for this account; a year-to-date trial balance includes it"

    def test_an_account_with_no_stated_opening_carries_the_note_and_keeps_its_state(self):
        head, _ = entries_of("gl-opening-not-stated.xlsx")
        self.assertTrue(all("opening not stated" in a["says"] for a in head["accounts"]))
        _, _, by, _ = self.tie("gl-opening-not-stated.xlsx", self.TB)
        for account in (BANK, "Studio Sales"):
            with self.subTest(account=account):
                self.assertEqual(by[account]["kind"], "differs")
                self.assertIn(self.NOTE, by[account]["why"])
                self.assertEqual(by[account]["notes"], [self.NOTE])
        self.assertIn(self.NOTE, self.tie_text("gl-opening-not-stated.xlsx", self.TB)[1])

    def test_an_account_whose_opening_is_stated_has_no_note(self):
        _, _, by, _ = self.tie("gl-identical-payments.xlsx", FIXTURES / "trial-balance-identical-once.csv")
        self.assertNotIn(self.NOTE, json.dumps(list(by.values())))

    def test_no_note_when_an_opening_trial_balance_gives_the_opening(self):
        opening = self.tmpdir() / "opening.csv"
        opening.write_text(
            'Example Gardens Co. (US)\nTrial Balance\n"As of October 31, 2026"\n\n,Debit,Credit\n'
            'Checking Account,"5,000.00",\nStudio Sales,,"3,000.00"\nOpening Equity,,"2,000.00"\n'
            'TOTAL,"$5,000.00","$5,000.00"\n',
            encoding="utf-8",
        )
        out = self.tmpdir() / "answers"
        code, text, err = run_main(
            ["tie-out", str(FIXTURES / "gl-opening-not-stated.xlsx"), "--trial-balance", str(self.TB),
             "--opening", str(opening), "--out", str(out), "--json"]
        )  # fmt: skip
        self.assertIn(code, (0, 1), err)
        self.assertNotIn(self.NOTE, text)


def head_with_merged():
    """A head line as Ingest will write it: lines it could not split into entries, listed under `merged`."""
    return {
        "format": "xero-general-ledger-detail",
        "merged": [
            {
                "rows": [8, 9],
                "account": "Checking Account",
                "note": "the file does not show which lines belong together",
            }
        ],
    }


def ledger_item(entry, account, minor, line, day="2026-11-11"):
    record = {"type": "ledger_line", "entry": entry, "account": account, "amount_minor": minor, "currency": "USD"}
    record.update({"day": day, "entry_basis": "paired", "transaction_type": "Receivable Payment"})
    return {"file": "gl.xlsx", "kind": "books", "line": line, "record": record}


class MergedEntries(unittest.TestCase):
    """Written on a constructed head line (with `account`, a shape the real head does not use); MergedThroughIngest
    below reads the real head."""

    NOTE = "cannot tell duplicates apart in rows 8, 9: the file does not show which lines belong together"

    def test_the_head_reader_parses_merged_in_one_place(self):
        found = ledger_head.merged(head_with_merged(), "gl.xlsx")
        self.assertEqual([(e["rows"], e["accounts"]) for e in found], [([8, 9], ["Checking Account"])])
        self.assertEqual(ledger_head.merged_note(found), self.NOTE)
        self.assertEqual(ledger_head.merged({"format": "x"}, "gl.xlsx"), [])
        self.assertEqual(ledger_head.merged_note([]), "")

    def test_the_note_names_the_file_when_there_are_several(self):
        found = ledger_head.merged(head_with_merged(), "a.xlsx") + ledger_head.merged(head_with_merged(), "b.xlsx")
        self.assertIn("a.xlsx rows 8, 9; b.xlsx rows 8, 9", ledger_head.merged_note(found))

    def test_anomalies_says_so_instead_of_reading_clean(self):
        items = [
            ledger_item("txn-8", "Checking Account", 12500, 8),
            ledger_item("txn-8", "Accounts Receivable", -12500, 16),
        ]
        merged = ledger_head.merged(head_with_merged(), "gl.xlsx")
        result = anomalies_job.check(items, merged=merged)
        self.assertEqual(result["notes"], [self.NOTE[0].upper() + self.NOTE[1:]])
        self.assertIn("- " + result["notes"][0] + ".", anomalies_job.summary(result))
        self.assertNotIn("notes", anomalies_job.check(items))

    def test_tie_out_says_so_too(self):
        items = [
            ledger_item("txn-8", "Checking Account", 12500, 8),
            ledger_item("txn-8", "Accounts Receivable", -12500, 16),
        ]
        tb = [
            {"file": "tb.csv", "line": n, "record": {"type": "trial_balance_line", "account": a, "balance_minor": m,
                                                      "currency": "USD", "as_of": "2026-11-30"}}
            for n, (a, m) in enumerate([("Checking Account", 12500), ("Accounts Receivable", -12500)], 6)
        ]  # fmt: skip
        merged = ledger_head.merged(head_with_merged(), "gl.xlsx")
        result = tie_job.check(items, tb, merged=merged)
        self.assertIn(self.NOTE[0].upper() + self.NOTE[1:], result["notes"])
        self.assertTrue(result["ties"])  # the state stays as computed; the note is beside it
        self.assertIn(self.NOTE[0].upper() + self.NOTE[1:], tie_job.summary(result))
        self.assertNotIn("notes", tie_job.check(items, tb))


class MergedThroughIngest(XeroCase):
    """Two same-day invoices whose References do not split them into balancing parts (the two tax lines share one
    reference). The real Ingest lists the six lines under `merged`; tie-out and anomalies say they cannot tell
    duplicates apart in those rows, and change no state."""

    LEDGER = "gl-two-invoices-shared-tax-reference.xlsx"
    TB = FIXTURES / "trial-balance-two-invoices-merged.csv"
    ROWS = (8, 9, 16, 17, 24, 25)
    NOTE = (
        "Cannot tell duplicates apart in rows 8, 9, 16, 17, 24, 25: the file does not show which lines belong together"
    )

    def test_the_real_head_lists_the_merged_rows_and_ledger_head_reads_them(self):
        head, lines = entries_of(self.LEDGER)
        self.assertEqual(
            head["merged"],
            [
                {
                    "rows": list(self.ROWS),
                    "source": "Receivable Invoice",
                    "date": "2026-11-18",
                    "note": "the file does not show which lines belong together",
                }
            ],
        )
        self.assertEqual([ln["line"] for ln in lines], list(self.ROWS))  # every line still its own record
        self.assertEqual(len({ln["record"]["entry"] for ln in lines}), 1)
        found = ledger_head.merged(head, self.LEDGER)
        want = [(list(self.ROWS), "Receivable Invoice", "2026-11-18")]
        self.assertEqual([(e["rows"], e["source"], e["date"]) for e in found], want)
        self.assertEqual(ledger_head.merged_note(found), self.NOTE[0].lower() + self.NOTE[1:])

    def test_tie_out_says_it_cannot_tell_duplicates_apart_and_still_ties(self):
        code, result, by, _ = self.tie(self.LEDGER, self.TB)
        self.assertEqual(result["notes"], [self.NOTE])
        tied = dict.fromkeys(("Accounts Receivable", "Sales Tax", "Studio Sales"), "tied")
        self.assertEqual({a: x["kind"] for a, x in by.items()}, tied)
        self.assertTrue(result["ties"])
        self.assertEqual(code, 0)
        _, text, files_text = self.tie_text(self.LEDGER, self.TB)
        self.assertIn(self.NOTE, text)
        for said in (text, files_text):
            self.assertIsNone(BANNED.search(said))
            self.assertNotIn(EM_DASH, said)

    def test_anomalies_says_it_cannot_tell_duplicates_apart(self):
        out = self.tmpdir() / "answers"
        code, text, err = run_main(["anomalies", str(FIXTURES / self.LEDGER), "--out", str(out), "--json"])
        self.assertIn(code, (0, 1), err)
        result = json.loads(text)
        self.assertEqual(result["notes"], [self.NOTE])
        self.assertEqual(result["counts"]["duplicate"], 0)
        _, summary, _ = run_main(["anomalies", str(FIXTURES / self.LEDGER), "--out", str(self.tmpdir() / "a")])
        self.assertIn(f"- {self.NOTE}.", summary)
        self.assertIsNone(BANNED.search(summary))


class RelatedNamesCompareWithoutCase(unittest.TestCase):
    def test_a_related_cell_in_any_case_finds_its_account(self):
        head = {"one_sided": [{"account": "Checking Account", "rows": [8], "related": "120 - ACCOUNTS  receivable"}]}
        sided = ledger_head.one_sided(head, "gl.xlsx")
        items = [
            ledger_item("row-8", "Checking Account", 25000, 8),
            ledger_item("row-3", "Accounts Receivable", 100, 3),
        ]
        tb = [
            {"file": "tb.csv", "line": n, "record": {"type": "trial_balance_line", "account": a, "balance_minor": m,
                                                      "currency": "USD", "as_of": "2026-11-30"}}
            for n, (a, m) in enumerate([("Checking Account", 25000), ("Accounts Receivable", 100)], 6)
        ]  # fmt: skip
        result = tie_job.check(items, tb, one_sided=sided)
        kinds = {a["account"]: a["kind"] for a in result["answers"]}
        self.assertEqual(kinds, {"Checking Account": "not_proved", "Accounts Receivable": "not_proved"})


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
