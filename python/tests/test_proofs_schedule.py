# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs schedule`: a schedule you keep against the ledger balance on one day. Every name is made up."""

import contextlib
import io
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_proofs_flux import line

from quarter import proofs
from quarter.nickel import schedule

DAY = "2026-11-30"


def row(account, amount, n=2):
    return {"account": account, "amount": Decimal(amount), "line": n}


def opening(account, minor, as_of="2025-12-31"):
    return {
        "file": "tb.csv",
        "kind": "books",
        "line": 6,
        "record": {
            "type": "trial_balance_line",
            "account": account,
            "balance_minor": minor,
            "side": "debit" if minor >= 0 else "credit",
            "as_of": as_of,
            "currency": "USD",
        },
    }


def one(result):
    (a,) = result["answers"]
    return a


PREPAID = [
    line("Prepaid Insurance", "2026-01-05", 1200000, "p1"),
    line("Prepaid Insurance", "2026-11-30", -1100000, "p2"),
]
ACCRUED = [line("Accrued Expenses", "2026-11-30", -340000, "a1"), line("Accrued Expenses", "2026-11-30", -65000, "a2")]


class Ties(unittest.TestCase):
    def test_an_asset_schedule_ties_to_a_debit_balance(self):
        a = one(schedule.check(PREPAID, [row("Prepaid Insurance", "1000.00")], DAY))
        self.assertEqual(
            (a["kind"], a["schedule_minor"], a["ledger_minor"], a["side"], a["difference_minor"]),
            ("tied", 100000, 100000, "debit", 0),
        )
        self.assertEqual((a["items"], a["ledger_lines"], a["schedule_rows"]), (1, 2, ["schedule.csv:2"]))

    def test_a_liability_schedule_in_positive_numbers_ties_to_a_credit_balance(self):
        rows = [row("Accrued Expenses", "3400.00", 2), row("Accrued Expenses", "650.00", 3)]
        a = one(schedule.check(ACCRUED, rows, DAY))
        self.assertEqual(
            (a["kind"], a["schedule_minor"], a["ledger_minor"], a["side"]), ("tied", 405000, -405000, "credit")
        )
        self.assertEqual(a["schedule_rows"], ["schedule.csv:2", "schedule.csv:3"])

    def test_a_cent_apart_differs_and_the_difference_is_shown_whole(self):
        a = one(schedule.check(PREPAID, [row("Prepaid Insurance", "1000.01")], DAY))
        self.assertEqual((a["kind"], a["difference_minor"]), ("differs", -1))
        self.assertIn("0.01 USD under the schedule", a["why"])

    def test_a_negative_schedule_total_does_not_tie_to_a_debit_balance_of_the_same_size(self):
        a = one(schedule.check(PREPAID, [row("Prepaid Insurance", "-1000.00")], DAY))
        self.assertEqual((a["kind"], a["difference_minor"]), ("differs", 200000))

    def test_the_answer_says_which_side_the_ledger_is_on_since_the_ledger_does_not_say_what_an_account_is(self):
        flipped = [line("Accrued Expenses", "2026-11-30", 405000, "a1")]
        self.assertEqual(one(schedule.check(flipped, [row("Accrued Expenses", "4050.00")], DAY))["kind"], "tied")
        self.assertEqual(one(schedule.check(flipped, [row("Accrued Expenses", "4050.00")], DAY))["side"], "debit")


class Days(unittest.TestCase):
    def test_lines_after_the_day_are_left_out_and_counted(self):
        books = [*PREPAID, line("Prepaid Insurance", "2026-12-31", -100000, "p3")]
        a = one(schedule.check(books, [row("Prepaid Insurance", "1000.00")], DAY))
        self.assertEqual((a["kind"], a["later_lines"], a["later_minor"]), ("tied", 1, -100000))
        self.assertIn("1 ledger line(s) dated after 2026-11-30", a["why"])
        self.assertEqual(one(schedule.check(books, [row("Prepaid Insurance", "0")], "2026-12-31"))["kind"], "tied")

    def test_a_line_with_no_date_stays_in_the_balance_and_is_counted(self):
        books = [*PREPAID, line("Prepaid Insurance", "", 5000, "p9")]
        r = schedule.check(books, [row("Prepaid Insurance", "1050.00")], DAY)
        self.assertEqual((one(r)["kind"], r["undated_lines"]), ("tied", 1))
        self.assertIn("1 ledger line(s) with no date", schedule.summary(r))

    def test_an_opening_balance_is_where_the_ledger_starts(self):
        books = [line("Equipment", "2026-03-01", 500000, "e1")]
        with_open = schedule.check(books, [row("Equipment", "25000.00")], DAY, [opening("Equipment", 2000000)])
        self.assertEqual(
            (one(with_open)["kind"], one(with_open)["ledger_minor"], with_open["opening"]),
            ("tied", 2500000, "2025-12-31"),
        )
        without = schedule.check(books, [row("Equipment", "25000.00")], DAY)
        self.assertEqual(one(without)["kind"], "differs")
        self.assertIn("No opening trial balance", schedule.summary(without))

    def test_lines_on_or_before_the_opening_day_are_already_in_it(self):
        books = [line("Equipment", "2025-06-01", 2000000, "e0"), line("Equipment", "2026-03-01", 500000, "e1")]
        r = schedule.check(books, [row("Equipment", "25000.00")], DAY, [opening("Equipment", 2000000)])
        self.assertEqual(one(r)["ledger_minor"], 2500000)

    def test_an_account_only_in_the_opening_balance_is_in_the_ledger(self):
        r = schedule.check(PREPAID, [row("Land", "90000.00")], DAY, [opening("Land", 9000000)])
        self.assertEqual((one(r)["kind"], one(r)["ledger_lines"]), ("tied", 0))


class Accounts(unittest.TestCase):
    def test_an_account_the_ledger_does_not_have_is_never_a_zero_balance(self):
        a = one(schedule.check(PREPAID, [row("Prepaid Rent", "0")], DAY))
        self.assertEqual((a["kind"], a["ledger_minor"], a["difference_minor"]), ("not_in_ledger", None, None))

    def test_a_name_that_differs_only_by_case_is_the_same_account(self):
        a = one(schedule.check(PREPAID, [row("prepaid insurance ", "1000.00")], DAY))
        self.assertEqual((a["kind"], a["account"]), ("tied", "Prepaid Insurance"))

    def test_two_ledger_accounts_that_fold_to_one_name_are_not_guessed_between(self):
        books = [line("Prepaid", "2026-01-05", 100, "a"), line("PREPAID", "2026-01-05", 100, "b")]
        self.assertEqual(one(schedule.check(books, [row("prepaid", "1.00")], DAY))["kind"], "not_in_ledger")
        self.assertEqual(one(schedule.check(books, [row("Prepaid", "1.00")], DAY))["kind"], "tied")

    def test_an_account_in_two_currencies_is_not_tied(self):
        books = [line("Deposits", "2026-01-05", 100, "a"), line("Deposits", "2026-01-06", 100, "b", currency="EUR")]
        a = one(schedule.check(books, [row("Deposits", "2.00")], DAY))
        self.assertEqual(a["kind"], "not_in_ledger")
        self.assertIn("EUR, USD", a["why"])

    def test_the_worst_difference_comes_first_and_order_in_does_not_matter(self):
        rows = [row("Prepaid Insurance", "1000.00", 2), row("Accrued Expenses", "5000.00", 3), row("Nowhere", "1", 4)]
        r = schedule.check(PREPAID + ACCRUED, rows, DAY)
        self.assertEqual([a["kind"] for a in r["answers"]], ["differs", "not_in_ledger", "tied"])
        self.assertEqual(r["counts"], {"differs": 1, "not_in_ledger": 1, "tied": 1})
        again = schedule.check(list(reversed(PREPAID + ACCRUED)), list(reversed(rows)), DAY)
        self.assertEqual(
            [(a["kind"], a["account"], a["difference_minor"]) for a in again["answers"]],
            [(a["kind"], a["account"], a["difference_minor"]) for a in r["answers"]],
        )


class Refusals(unittest.TestCase):
    def test_empty_books_an_empty_schedule_and_a_late_opening_balance(self):
        with self.assertRaisesRegex(ValueError, "no ledger lines"):
            schedule.check([], [row("A", "1")], DAY)
        with self.assertRaisesRegex(ValueError, "no rows"):
            schedule.check(PREPAID, [], DAY)
        with self.assertRaisesRegex(ValueError, "not before"):
            schedule.check(PREPAID, [row("A", "1")], DAY, [opening("A", 1, as_of=DAY)])

    def test_the_schedule_file_reads_amounts_as_people_write_them_and_names_a_bad_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            good, bad, none = (Path(tmp) / n for n in ("good.csv", "bad.csv", "none.csv"))
            good.write_text('Account,Item,Balance\nPrepaid,"a","$1,200.50"\nAccrued,b,(300.00)\n,,\n', encoding="utf-8")
            bad.write_text("account,amount\nPrepaid,twelve\n", encoding="utf-8")
            none.write_text("name,total\nPrepaid,1\n", encoding="utf-8")
            self.assertEqual(
                proofs._schedule_rows(good),
                [
                    {"account": "Prepaid", "amount": Decimal("1200.50"), "line": 2},
                    {"account": "Accrued", "amount": Decimal("-300.00"), "line": 3},
                ],
            )
            with self.assertRaisesRegex(proofs.Refused, "bad.csv line 2"):
                proofs._schedule_rows(bad)
            with self.assertRaisesRegex(proofs.Refused, "`account` column"):
                proofs._schedule_rows(none)

    def test_the_command_needs_a_schedule_and_a_real_day(self):
        for args in (
            ["b.csv", "--as-of", DAY],
            ["b.csv", "--schedule", "s.csv"],
            ["b.csv", "--schedule", "s.csv", "--as-of", "2026-11-31"],
            ["b.csv", "--schedule", "s.csv", "--as-of", "20261130"],
        ):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(proofs.main(["schedule", *args]), 2, args)


if __name__ == "__main__":
    unittest.main()
