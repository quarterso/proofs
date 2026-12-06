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


def row(account, amount, n=2, side="debit"):
    return {"account": account, "amount": Decimal(amount), "side": side, "line": n}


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


def kind(books, rows, **kw):
    return one(schedule.check(books, rows, DAY, **kw))["kind"]


PREPAID = [
    line("Prepaid Insurance", "2026-01-05", 1200000, "p1"),
    line("Prepaid Insurance", "2026-11-30", -1100000, "p2"),
]
ACCRUED = [
    line("Accrued Expenses", "2026-11-30", -340000, "a1"),
    line("Accrued Expenses", "2026-11-30", -65000, "a2"),
]
FLAT = [line("Prepaid Insurance", "2026-01-05", 100, "a"), line("Prepaid Insurance", "2026-02-05", -100, "b")]


class Ties(unittest.TestCase):
    def test_a_debit_schedule_ties_to_a_debit_balance(self):
        a = one(schedule.check(PREPAID, [row("Prepaid Insurance", "1000.00")], DAY))
        self.assertEqual(
            (a["kind"], a["schedule_side"], a["schedule_minor"], a["ledger_side"], a["ledger_minor"]),
            ("tied", "debit", 100000, "debit", 100000),
        )
        self.assertEqual((a["difference_minor"], a["items"], a["ledger_lines"]), (0, 1, 2))
        self.assertEqual(a["schedule_rows"], ["schedule.csv:2"])

    def test_a_credit_schedule_in_positive_numbers_ties_to_a_credit_balance(self):
        rows = [row("Accrued Expenses", "3400.00", 2, "credit"), row("Accrued Expenses", "650.00", 3, "credit")]
        a = one(schedule.check(ACCRUED, rows, DAY))
        self.assertEqual(
            (a["kind"], a["schedule_side"], a["schedule_minor"], a["ledger_side"], a["ledger_minor"]),
            ("tied", "credit", 405000, "credit", -405000),
        )
        self.assertEqual(a["schedule_rows"], ["schedule.csv:2", "schedule.csv:3"])

    def test_a_cent_apart_differs_and_the_difference_is_shown_whole(self):
        a = one(schedule.check(PREPAID, [row("Prepaid Insurance", "1000.01")], DAY))
        self.assertEqual((a["kind"], a["difference_minor"]), ("differs", -1))
        self.assertIn("0.01 USD under the schedule", a["why"])
        over = one(schedule.check(ACCRUED, [row("Accrued Expenses", "4000.00", side="credit")], DAY))
        self.assertEqual((over["kind"], over["difference_minor"]), ("differs", 5000))
        self.assertIn("50.00 USD over the schedule", over["why"])

    def test_zero_against_zero_ties_on_either_side(self):
        for side in schedule.SIDES:
            a = one(schedule.check(FLAT, [row("Prepaid Insurance", "0", side=side)], DAY))
            self.assertEqual((a["kind"], a["ledger_side"], a["difference_minor"]), ("tied", "zero", 0))

    def test_zero_against_a_balance_and_a_balance_against_zero_both_differ(self):
        self.assertEqual(kind(PREPAID, [row("Prepaid Insurance", "0")]), "differs")
        self.assertEqual(kind(FLAT, [row("Prepaid Insurance", "5")]), "differs")


class WrongSide(unittest.TestCase):
    def test_a_prepaid_at_a_credit_balance_of_the_same_size_is_wrong_side_never_tied(self):
        books = [line("Prepaid Insurance", "2026-11-30", -100000, "p1")]
        a = one(schedule.check(books, [row("Prepaid Insurance", "1000.00")], DAY))
        self.assertEqual(
            (a["kind"], a["schedule_side"], a["ledger_side"], a["schedule_minor"], a["ledger_minor"]),
            ("wrong_side", "debit", "credit", 100000, -100000),
        )
        self.assertEqual(a["difference_minor"], -200000)
        for text in ("1,000.00 USD debit", "1,000.00 USD credit", "other side"):
            self.assertIn(text, a["why"])

    def test_deferred_revenue_at_a_debit_balance_is_wrong_side(self):
        books = [line("Deferred Revenue", "2026-11-30", 405000, "d1")]
        a = one(schedule.check(books, [row("Deferred Revenue", "4050.00", side="credit")], DAY))
        self.assertEqual((a["kind"], a["ledger_side"], a["difference_minor"]), ("wrong_side", "debit", -810000))

    def test_wrong_side_whatever_the_amounts_and_listed_first(self):
        books = [*PREPAID, line("Deferred Revenue", "2026-11-30", 1, "d1")]
        rows = [row("Prepaid Insurance", "999.00", 2), row("Deferred Revenue", "4050.00", 3, "credit")]
        r = schedule.check(books, rows, DAY)
        self.assertEqual([a["kind"] for a in r["answers"]], ["wrong_side", "differs"])
        self.assertEqual(r["counts"], {"wrong_side": 1, "differs": 1, "not_in_ledger": 0, "tied": 0})
        self.assertIn("1 on the wrong side", schedule.summary(r))

    def test_both_on_the_right_side_tie(self):
        rows = [row("Prepaid Insurance", "1000.00", 2), row("Accrued Expenses", "4050.00", 3, "credit")]
        self.assertEqual([a["kind"] for a in schedule.check(PREPAID + ACCRUED, rows, DAY)["answers"]], ["tied"] * 2)

    def test_a_negative_schedule_total_against_a_balance_on_its_own_side_is_wrong_side(self):
        self.assertEqual(kind(PREPAID, [row("Prepaid Insurance", "-1000.00")]), "wrong_side")

    def test_a_row_with_no_side_or_an_account_on_both_sides_is_refused(self):
        with self.assertRaisesRegex(ValueError, "line 2: the side must be debit or credit"):
            schedule.check(PREPAID, [{"account": "Prepaid Insurance", "amount": Decimal(1), "line": 2}], DAY)
        both = [row("Prepaid Insurance", "1", 2), row("Prepaid Insurance", "1", 3, "credit")]
        with self.assertRaisesRegex(ValueError, "both sides"):
            schedule.check(PREPAID, both, DAY)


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
        self.assertEqual(kind(books, [row("prepaid", "1.00")]), "not_in_ledger")
        self.assertEqual(kind(books, [row("Prepaid", "1.00")]), "tied")

    def test_an_account_in_two_currencies_is_not_tied(self):
        books = [line("Deposits", "2026-01-05", 100, "a"), line("Deposits", "2026-01-06", 100, "b", currency="EUR")]
        a = one(schedule.check(books, [row("Deposits", "2.00")], DAY))
        self.assertEqual(a["kind"], "not_in_ledger")
        self.assertIn("EUR, USD", a["why"])

    def test_the_order_of_the_inputs_does_not_matter(self):
        rows = [
            row("Prepaid Insurance", "1000.00", 2),
            row("Accrued Expenses", "5000.00", 3, "credit"),
            row("Nowhere", "1", 4),
        ]
        r = schedule.check(PREPAID + ACCRUED, rows, DAY)
        self.assertEqual([a["kind"] for a in r["answers"]], ["differs", "not_in_ledger", "tied"])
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

    def test_the_schedule_file_reads_sides_types_and_amounts_as_people_write_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            good, bad, none = (Path(tmp) / n for n in ("good.csv", "bad.csv", "none.csv"))
            good.write_text(
                'Account,Type,Side,Balance\nPrepaid,prepaid,,"$1,200.50"\nAccrued,,Credit,(300.00)\n'
                "Odd,prepaid,credit,5\n,,,\n",
                encoding="utf-8",
            )
            bad.write_text("account,side,amount\nPrepaid,debit,twelve\n", encoding="utf-8")
            none.write_text("name,total\nPrepaid,1\n", encoding="utf-8")
            self.assertEqual(
                proofs._schedule_rows(good),
                [
                    {"account": "Prepaid", "amount": Decimal("1200.50"), "side": "debit", "line": 2},
                    {"account": "Accrued", "amount": Decimal("-300.00"), "side": "credit", "line": 3},
                    {"account": "Odd", "amount": Decimal(5), "side": "credit", "line": 4},
                ],
            )
            with self.assertRaisesRegex(proofs.Refused, "bad.csv line 2"):
                proofs._schedule_rows(bad)
            with self.assertRaisesRegex(proofs.Refused, "`account` column"):
                proofs._schedule_rows(none)

    def test_a_schedule_that_does_not_say_the_side_is_refused_and_told_which_column_to_add(self):
        cases = {
            "bare.csv": ("account,amount\nPrepaid,1\n", "add a `side` column"),
            "blank.csv": ("account,type,amount\nPrepaid,prepaid,1\nAccrued,,2\n", "blank.csv line 3: no side"),
            "unknown.csv": ("account,type,amount\nPrepaid,goodwill,1\n", "unknown.csv line 2: no side"),
            "sideways.csv": ("account,side,type,amount\nPrepaid,left,prepaid,1\n", "sideways.csv line 2: no side"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, (text, said) in cases.items():
                path = Path(tmp) / name
                path.write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(proofs.Refused, said):
                    proofs._schedule_rows(path)

    def test_every_type_maps_to_a_side(self):
        self.assertEqual(set(schedule.TYPES.values()), set(schedule.SIDES))
        self.assertEqual((schedule.TYPES["prepaid"], schedule.TYPES["fixed asset"]), ("debit", "debit"))
        self.assertEqual((schedule.TYPES["accrual"], schedule.TYPES["deferred revenue"]), ("credit", "credit"))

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
