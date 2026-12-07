# SPDX-License-Identifier: Apache-2.0
"""proofs tie-out: each account's ledger total against the trial balance, every difference explained or shown."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quarter import proofs
from quarter.nickel import tie_out


def gl(account, day, minor, entry, line, file="books.csv"):
    return {
        "file": file,
        "kind": "books",
        "line": line,
        "record": {
            "type": "ledger_line",
            "account": account,
            "day": day,
            "amount_minor": minor,
            "entry": entry,
            "currency": "USD",
        },
    }


def tb(account, minor, line, as_of="2026-11-30", file="tb.csv"):
    side = "credit" if minor < 0 else "debit"
    return {
        "file": file,
        "kind": "books",
        "line": line,
        "record": {
            "type": "trial_balance_line",
            "account": account,
            "balance_minor": minor,
            "side": side,
            "as_of": as_of,
            "currency": "USD",
        },
    }


def by(result):
    return {a["account"]: a for a in result["answers"]}


BOOKS = [gl("Checking", "2026-11-03", 50000, "dep-1", 7), gl("Sales", "2026-11-03", -50000, "dep-1", 20)]
BALANCE = [tb("Checking", 50000, 6), tb("Sales", -50000, 7)]


class Ties(unittest.TestCase):
    def test_equal_totals_tie_and_cite_the_trial_balance_row(self):
        r = tie_out.check(BOOKS, BALANCE)
        self.assertTrue(r["ties"])
        self.assertEqual(r["counts"], {"differs": 0, "periods_differ": 0, "explained": 0, "tied": 2})
        self.assertEqual(by(r)["Checking"]["trial_balance_line"], "tb.csv line 6")
        self.assertIn("The ledger ties to the trial balance.", tie_out.summary(r))

    def test_a_line_dated_after_the_trial_balance_explains_its_difference(self):
        late = [gl("Checking", "2026-12-01", -45000, "rent", 9), gl("Rent", "2026-12-01", 45000, "rent", 30)]
        r = tie_out.check(BOOKS + late, BALANCE)
        a = by(r)["Checking"]
        self.assertEqual((a["kind"], a["difference_minor"], a["unexplained_minor"]), ("explained", -45000, 0))
        self.assertEqual(
            a["explained"],
            [{"reason": "dated_after_trial_balance", "amount_minor": -45000, "lines": ["books.csv line 9"]}],
        )
        rent = by(r)["Rent"]
        self.assertEqual((rent["kind"], rent["trial_balance_line"]), ("explained", None))
        self.assertIn("not in the trial balance", rent["why"])

    def test_an_entry_posted_twice_explains_exactly_its_extra_copy(self):
        twice = [
            gl("Checking", "2026-11-13", -120000, "chk-1102", 11),
            gl("Checking", "2026-11-13", -120000, "chk-1102-2", 12),
        ]
        r = tie_out.check(BOOKS + twice, [tb("Checking", -70000, 6), tb("Sales", -50000, 7)])
        a = by(r)["Checking"]
        self.assertEqual(a["kind"], "explained")
        self.assertEqual(
            a["explained"],
            [
                {
                    "reason": "duplicated_entry",
                    "amount_minor": -120000,
                    "lines": ["books.csv line 11", "books.csv line 12"],
                }
            ],
        )

    def test_a_repeat_that_does_not_add_up_to_the_difference_explains_nothing(self):
        twice = [gl("Checking", "2026-11-13", -120000, "chk", 11), gl("Checking", "2026-11-13", -120000, "chk-2", 12)]
        r = tie_out.check(BOOKS + twice, [tb("Checking", -190500, 6), tb("Sales", -50000, 7)])
        a = by(r)["Checking"]
        self.assertEqual((a["kind"], a["explained"], a["unexplained_minor"]), ("differs", [], 500))
        self.assertIn("look posted twice but do not add up", a["why"])

    def test_two_same_day_lines_from_different_entries_are_not_a_duplicate(self):
        two = [gl("Checking", "2026-11-13", -5000, "coffee-a", 11), gl("Checking", "2026-11-13", -5000, "coffee-b", 12)]
        r = tie_out.check(BOOKS + two, [tb("Checking", 45000, 6), tb("Sales", -50000, 7)])
        self.assertEqual((by(r)["Checking"]["kind"], by(r)["Checking"]["explained"]), ("differs", []))

    def test_an_unexplained_amount_is_shown_whole_and_never_netted(self):
        r = tie_out.check(BOOKS, [tb("Checking", 50000, 6), tb("Sales", -50371, 7), tb("Suspense", 371, 8)])
        sales, suspense = by(r)["Sales"], by(r)["Suspense"]
        self.assertEqual((sales["kind"], sales["unexplained_minor"], sales["offset_by"]), ("differs", 371, "Suspense"))
        self.assertEqual((suspense["unexplained_minor"], suspense["offset_by"]), (-371, "Sales"))
        self.assertIn("no ledger line", suspense["why"])
        self.assertFalse(r["ties"])
        self.assertEqual(sum(a["unexplained_minor"] for a in r["answers"]), 0)
        self.assertEqual(r["counts"]["differs"], 2)

    def test_three_accounts_off_by_the_same_amount_are_not_paired(self):
        balance = [
            tb("Checking", 50000, 6),
            tb("Sales", -50100, 7),
            tb("A", 100, 8),
            tb("B", 100, 9),
            tb("C", -100, 10),
        ]
        r = tie_out.check(BOOKS, balance)
        self.assertEqual({a["offset_by"] for a in r["answers"]}, {None})

    def test_every_account_is_answered_once_and_parts_add_up(self):
        late = [gl("Checking", "2026-12-01", -45000, "rent", 9), gl("Rent", "2026-12-01", 45000, "rent", 30)]
        r = tie_out.check(BOOKS + late, [*BALANCE, tb("Loan", -900, 8)])
        self.assertEqual(sorted(a["account"] for a in r["answers"]), ["Checking", "Loan", "Rent", "Sales"])
        for a in r["answers"]:
            explained = sum(e["amount_minor"] for e in a["explained"])
            self.assertEqual(a["ledger_minor"] - a["trial_balance_minor"], a["difference_minor"])
            self.assertEqual(explained + a["unexplained_minor"], a["difference_minor"])

    def test_a_line_with_no_date_stays_in_the_total_and_is_counted(self):
        books = [*BOOKS, gl("Checking", "", -700, "odd", 9), gl("Fees", None, 700, "odd", 31)]
        r = tie_out.check(books, BALANCE)
        checking, fees = by(r)["Checking"], by(r)["Fees"]
        self.assertEqual(
            (checking["ledger_minor"], checking["kind"], checking["unexplained_minor"]), (49300, "differs", -700)
        )
        self.assertEqual((checking["undated_lines"], checking["explained"]), (1, []))
        self.assertIn("1 ledger line(s) with no date counted", checking["why"])
        self.assertEqual((fees["kind"], fees["unexplained_minor"], fees["undated_lines"]), ("differs", 700, 1))
        tied = tie_out.check(books, [tb("Checking", 49300, 6), tb("Sales", -50000, 7), tb("Fees", 700, 8)])
        self.assertTrue(tied["ties"])
        self.assertEqual(by(tied)["Fees"]["undated_lines"], 1)

    def test_an_account_on_one_side_only_differs_and_is_never_skipped(self):
        books = [*BOOKS, gl("Checking", "2026-11-05", -900, "x", 9), gl("Travel", "2026-11-05", 900, "x", 31)]
        r = tie_out.check(books, [tb("Checking", 49100, 6), tb("Sales", -50000, 7), tb("Loan", -1200, 8)])
        travel, loan = by(r)["Travel"], by(r)["Loan"]
        self.assertEqual(
            (travel["kind"], travel["unexplained_minor"], travel["trial_balance_line"]), ("differs", 900, None)
        )
        self.assertEqual((loan["kind"], loan["unexplained_minor"], loan["in_ledger"]), ("differs", 1200, False))
        self.assertIn("not in the trial balance", travel["why"])
        self.assertIn("no ledger line", loan["why"])
        self.assertIn("- differs: Loan:", tie_out.summary(r))
        self.assertIn("- differs: Travel:", tie_out.summary(r))


class Opening(unittest.TestCase):
    def test_an_opening_balance_carries_in_and_earlier_lines_are_left_out(self):
        books = [gl("Checking", "2026-10-15", 99999, "old", 3), gl("Sales", "2026-10-15", -99999, "old", 18), *BOOKS]
        opening = [
            tb("Checking", 20000, 6, as_of="2026-10-31", file="open.csv"),
            tb("Equity", -20000, 7, as_of="2026-10-31", file="open.csv"),
        ]
        closing = [tb("Checking", 70000, 6), tb("Sales", -50000, 7), tb("Equity", -20000, 8)]
        r = tie_out.check(books, closing, opening)
        self.assertTrue(r["ties"])
        self.assertEqual((r["opening"], r["lines_before_opening"]), ("2026-10-31", 2))
        self.assertIn("from 2026-10-31 to 2026-11-30", tie_out.summary(r))

    def test_an_opening_day_not_before_the_closing_one_is_refused(self):
        with self.assertRaises(ValueError):
            tie_out.check(BOOKS, BALANCE, [tb("Checking", 1, 6, as_of="2026-11-30")])


class Refusals(unittest.TestCase):
    def test_bad_inputs_are_refused(self):
        for books, balance in (
            ([], BALANCE),
            (BOOKS, []),
            (BOOKS, [tb("Checking", 1, 6), tb("Checking", 2, 7)]),
            (BOOKS, [tb("Checking", 1, 6), tb("Sales", -1, 7, as_of="2026-10-31")]),
        ):
            with self.assertRaises(ValueError):
                tie_out.check(books, balance)

    def test_the_command_refuses_a_ledger_given_as_the_trial_balance(self):
        err = io.StringIO()
        with (
            mock.patch.object(proofs, "_run", return_value=(BOOKS, "0" * 64)),
            contextlib.redirect_stderr(err),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            code = proofs.main(["tie-out", "books.csv", "--trial-balance", "books.csv"])
        self.assertEqual(code, 2)
        self.assertIn("not a trial balance", err.getvalue())


class Same(unittest.TestCase):
    def test_the_same_files_give_the_same_bytes_in_any_order(self):
        late = [gl("Checking", "2026-12-01", -45000, "rent", 9), gl("Rent", "2026-12-01", 45000, "rent", 30)]
        books = BOOKS + late
        balance = [*BALANCE, tb("Suspense", 371, 8)]
        first = json.dumps(tie_out.check(books, balance), sort_keys=True)
        self.assertEqual(first, json.dumps(tie_out.check(books, balance), sort_keys=True))
        self.assertEqual(first, json.dumps(tie_out.check(books[::-1], balance[::-1]), sort_keys=True))


if __name__ == "__main__":
    unittest.main()
