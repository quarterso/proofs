# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs books-bank`: the bank account in the books, line by line, against the bank. Every name is made up."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stand_in import CONTRACT, StandIn, lines
from test_proofs_recurring import item, rec

from quarter import proofs
from quarter.nickel import books_bank, feed

ACCOUNT = "Operating Checking"


def ledger(day, minor, entry, account=ACCOUNT, file="books.csv"):
    return {
        "file": file,
        "kind": "books",
        "line": None,
        "record": {
            "account": account,
            "amount_minor": minor,
            "currency": "USD",
            "day": day,
            "entry": entry,
            "type": "ledger_line",
        },
    }


def kinds(result, kind):
    return [a for a in result["answers"] if a["kind"] == kind]


class BooksBank(unittest.TestCase):
    def test_equal_amounts_within_the_window_match_and_cite_both_sides(self):
        r = books_bank.check([ledger("2026-11-03", 92015, "dep-1")], [rec("TRANSFER", "2026-11-05", 92015, 2)], ACCOUNT)
        m = kinds(r, "matched")[0]
        self.assertEqual((m["books"], m["bank"], m["business_days"]), ("books.csv entry dep-1", "bank.csv line 2", 2))
        self.assertEqual(r["counts"], {"books_only": 0, "bank_only": 0, "matched": 1})

    def test_a_cent_apart_is_two_answers_never_a_match(self):
        r = books_bank.check([ledger("2026-11-18", -120000, "bill")], [rec("CHECK", "2026-11-18", -120001, 2)], ACCOUNT)
        self.assertEqual((r["counts"]["books_only"], r["counts"]["bank_only"]), (1, 1))

    def test_beyond_the_window_is_unmatched(self):
        books = [ledger("2026-11-02", -5000, "a"), ledger("2026-11-30", 1, "edge")]
        bank = [rec("START", "2026-11-02", 7, 1), rec("X", "2026-11-09", -5000, 2), rec("Y", "2026-11-30", 1, 3)]
        r = books_bank.check(books, bank, ACCOUNT, days=3)
        self.assertEqual([a["books"] for a in kinds(r, "books_only")], ["books.csv entry a"])
        self.assertEqual(books_bank.check(books, bank, ACCOUNT, days=5)["counts"]["matched"], 2)

    def test_the_nearest_date_wins_and_each_bank_line_is_used_once(self):
        books = [ledger("2026-11-10", -899, "first"), ledger("2026-11-12", -899, "second")]
        bank = [rec("A", "2026-11-12", -899, 2)]
        r = books_bank.check(books, bank, ACCOUNT)
        self.assertEqual(kinds(r, "matched")[0]["books"], "books.csv entry first")
        self.assertEqual(kinds(r, "books_only")[0]["books"], "books.csv entry second")

    def test_only_the_named_account_is_compared(self):
        books = [ledger("2026-11-06", -8420, "e"), ledger("2026-11-06", 8420, "e", account="Office Supplies")]
        r = books_bank.check(books, [rec("PAPER", "2026-11-06", -8420, 2)], ACCOUNT)
        self.assertEqual(r["counts"], {"books_only": 0, "bank_only": 0, "matched": 1})

    def test_an_unbooked_bank_line_is_bank_only(self):
        r = books_bank.check([], [rec("Monthly account fee", "2026-11-20", -1200, 7)], ACCOUNT)
        self.assertEqual(kinds(r, "bank_only")[0]["bank"], "bank.csv line 7")

    def test_books_outside_the_bank_dates_are_left_out_and_counted(self):
        books = [ledger("2026-10-01", 500, "old"), ledger("2026-11-05", 500, "in")]
        r = books_bank.check(books, [rec("A", "2026-11-05", 500, 2)], ACCOUNT)
        self.assertEqual((r["books_outside_period"], r["counts"]["books_only"]), (1, 0))
        self.assertIn("1 books line(s) outside", books_bank.summary(r))

    def test_overlapping_statements_count_once(self):
        bank = [rec("A", "2026-11-05", 500, 2, file="q1.csv"), rec("A", "2026-11-05", 500, 9, file="q1b.csv")]
        r = books_bank.check([ledger("2026-11-05", 500, "in")], bank, ACCOUNT)
        self.assertEqual((r["counts"]["bank_only"], r["merged"]), (0, 1))

    def test_a_check_matches_its_bank_line_only_with_the_same_sign(self):
        # A check out of the bank account is negative in the ledger (a credit to the bank) and negative at the bank.
        r = books_bank.check([ledger("2026-11-10", -89900, "check")], [rec("CHECK", "2026-11-12", -89900, 2)], ACCOUNT)
        self.assertEqual(r["counts"]["matched"], 1)
        flipped = books_bank.check(
            [ledger("2026-11-10", 89900, "check")], [rec("CHECK", "2026-11-12", -89900, 2)], ACCOUNT
        )
        self.assertEqual((flipped["counts"]["matched"], flipped["reversed_sign"]), (0, 1))
        self.assertIn("1 books line(s) would match only with the sign reversed", books_bank.summary(flipped))

    def test_a_deposit_never_pairs_with_a_payment_of_the_same_size(self):
        books = [ledger("2026-11-05", 50000, "deposit")]
        bank = [rec("PAYMENT", "2026-11-05", -50000, 2)]
        r = books_bank.check(books, bank, ACCOUNT)
        self.assertEqual(r["counts"], {"books_only": 1, "bank_only": 1, "matched": 0})

    def test_accounts_lists_every_ledger_account_most_lines_first(self):
        items = [ledger("2026-11-01", 1, "a"), ledger("2026-11-02", 1, "b"), ledger("2026-11-02", -1, "b", "Rent")]
        self.assertEqual(books_bank.accounts(items), [(ACCOUNT, 2), ("Rent", 1)])


class NotChecked(unittest.TestCase):
    BANK = (rec("Fee", "2026-11-03", -500, 2),)

    def test_a_books_line_outside_the_bank_files_dates_is_listed_and_the_books_are_not_said_to_agree(self):
        r = books_bank.check(
            [ledger("2026-11-03", -500, "a"), ledger("2026-11-25", -70000, "late")], list(self.BANK), ACCOUNT
        )
        self.assertEqual(r["counts"], {"books_only": 0, "bank_only": 0, "matched": 1})
        self.assertEqual(
            r["outside"],
            [{"day": "2026-11-25", "amount_minor": -70000, "currency": "USD", "books": "books.csv entry late"}],
        )
        text = books_bank.summary(r)
        self.assertNotIn("agree with the bank", text)
        self.assertIn("1 books line(s) outside the bank files' dates were not checked", text)

    def test_a_books_line_with_no_date_is_kept_counted_and_never_matched_by_guess(self):
        for day in ("", None, "2026-11"):
            r = books_bank.check([ledger("2026-11-03", -500, "a"), ledger(day, -500, "b")], list(self.BANK), ACCOUNT)
            self.assertEqual((r["counts"]["matched"], r["books_undated"]), (1, 1), day)
            self.assertEqual(r["undated"], [{"amount_minor": -500, "currency": "USD", "books": "books.csv entry b"}])
            self.assertNotIn("agree with the bank", books_bank.summary(r))
            self.assertIn("1 books line(s) have no date and were not checked", books_bank.summary(r))

    def test_with_every_line_checked_the_books_agree(self):
        r = books_bank.check([ledger("2026-11-03", -500, "a")], list(self.BANK), ACCOUNT)
        self.assertEqual((r["outside"], r["books_undated"]), ([], 0))
        self.assertIn("The books agree with the bank.", books_bank.summary(r))

    def test_the_feed_check_carries_the_same_lists(self):
        r = feed.check(
            [ledger("2026-11-03", -500, "a"), ledger("", -900, "b"), ledger("2026-12-20", -1, "c")],
            list(self.BANK),
            ACCOUNT,
        )
        self.assertEqual((len(r["outside"]), r["books_undated"]), (1, 1))
        self.assertIn("have no date and were not checked", feed.summary(r))


class Command(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        for name in ("books.csv", "bank.csv"):
            (self.dir / name).write_text(f"{name} bytes")

    def run_cli(self, *args, books=None):
        out, err = io.StringIO(), io.StringIO()
        canned = {
            "books.csv": books
            or lines(CONTRACT, ledger("2026-11-03", 92015, "dep-1"), ledger("2026-11-04", 31040, "dep-2")),
            "bank.csv": lines(CONTRACT, item("TRANSFER", "2026-11-05", 92015, 2, file="bank.csv")),
        }
        with StandIn(outputs=canned), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = proofs.main(["books-bank", *[str(a) for a in args]])
        return code, out.getvalue(), err.getvalue()

    def test_without_an_account_it_refuses_and_lists_the_ledger_accounts(self):
        code, _, err = self.run_cli(self.dir / "books.csv", self.dir / "bank.csv")
        self.assertEqual(code, 2)
        self.assertIn("name the bank account with --account", err)
        self.assertIn("'Operating Checking' (2 lines)", err)

    def test_writes_answers_and_exits_1_on_a_difference(self):
        code, out, _ = self.run_cli(
            self.dir / "books.csv", self.dir / "bank.csv", "--account", ACCOUNT, "--out", self.dir / "ans"
        )
        self.assertEqual(code, 1, out)
        rows = (self.dir / "ans/answers.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(sorted(json.loads(x)["kind"] for x in rows), ["books_only", "matched"])
        self.assertIn("1 matched, 1 only in the books, 0 only at the bank", out)

    def test_a_file_that_is_not_a_ledger_is_refused(self):
        bank_lines = lines(CONTRACT, item("TRANSFER", "2026-11-05", 92015, 2, file="books.csv"))
        code, _, err = self.run_cli(
            self.dir / "books.csv", self.dir / "bank.csv", "--account", ACCOUNT, books=bank_lines
        )
        self.assertEqual(code, 2)
        self.assertIn("not a general ledger export", err)


if __name__ == "__main__":
    unittest.main()
