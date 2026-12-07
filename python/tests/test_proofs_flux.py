# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs flux`: each account's activity this month against another month. Every name is made up."""

import contextlib
import io
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_proofs_books_bank import ledger

from quarter import proofs
from quarter.nickel import flux


def line(account, day, minor, entry, file="books.csv", currency="USD"):
    item = ledger(day, minor, entry, account=account, file=file)
    item["record"]["currency"] = currency
    return item


def by_account(result):
    return {(a["account"], a["currency"]): a for a in result["answers"]}


OCT_NOV = [
    line("Software", "2026-10-03", 120000, "s1"),
    line("Software", "2026-11-03", 120000, "s2"),
    line("Software", "2026-11-12", 144000, "s3"),
    line("Contractors", "2026-10-15", 400000, "c1"),
    line("Contractors", "2026-11-15", 200000, "c2"),
    line("Travel", "2026-11-18", 185000, "t1"),
    line("Advertising", "2026-10-20", 90000, "a1"),
    line("Rent", "2026-10-01", 350000, "r1"),
    line("Rent", "2026-11-01", 350000, "r2"),
    line("Office", "2026-10-22", 8420, "o1"),
    line("Office", "2026-11-22", 12000, "o2"),
]


class Kinds(unittest.TestCase):
    def test_each_kind_past_the_thresholds(self):
        got = {k[0]: a["kind"] for k, a in by_account(flux.check(OCT_NOV)).items()}
        self.assertEqual(
            got,
            {
                "Software": "up",
                "Contractors": "down",
                "Travel": "new",
                "Advertising": "stopped",
                "Rent": "steady",
                "Office": "steady",  # 35.80 more is under 500
            },
        )

    def test_the_numbers_behind_an_up(self):
        a = by_account(flux.check(OCT_NOV))[("Software", "USD")]
        self.assertEqual((a["amount_minor"], a["prior_amount_minor"], a["change_minor"]), (264000, 120000, 144000))
        self.assertEqual(a["change_pct"], 120.0)
        self.assertEqual((a["count"], a["prior_count"]), (2, 1))
        self.assertEqual(a["lines"], ["books.csv entry s3", "books.csv entry s2"])  # largest first
        self.assertIn("+1,440.00 USD", a["why"])

    def test_more_revenue_is_up_although_it_is_a_credit(self):
        r = flux.check([line("Sales", "2026-10-01", -1000000, "x"), line("Sales", "2026-11-01", -1300000, "y")])
        a = by_account(r)[("Sales", "USD")]
        self.assertEqual((a["kind"], a["change_minor"], a["change_pct"]), ("up", -300000, 30.0))

    def test_a_change_of_sign_is_flipped_even_at_the_same_size(self):
        r = flux.check([line("Clearing", "2026-10-09", 500000, "a"), line("Clearing", "2026-11-09", -500000, "b")])
        a = by_account(r)[("Clearing", "USD")]
        self.assertEqual((a["kind"], a["change_minor"]), ("flipped", -1000000))
        self.assertIn("changed sign", a["why"])
        self.assertEqual(a["lines"], ["books.csv entry b"])

    def test_a_flip_of_a_different_size_is_flipped_not_down(self):
        r = flux.check([line("Clearing", "2026-10-09", 500000, "a"), line("Clearing", "2026-11-09", -300000, "b")])
        self.assertEqual(by_account(r)[("Clearing", "USD")]["kind"], "flipped")

    def test_a_small_flip_under_the_amount_threshold_is_steady(self):
        r = flux.check([line("Clearing", "2026-10-09", 10000, "a"), line("Clearing", "2026-11-09", -10000, "b")])
        self.assertEqual(by_account(r)[("Clearing", "USD")]["kind"], "steady")  # a change of 200.00, under 500

    def test_under_either_threshold_is_steady(self):
        small_pct = [line("Rent", "2026-10-01", 1000000, "a"), line("Rent", "2026-11-01", 1090000, "b")]  # +9%
        small_amt = [line("Pens", "2026-10-01", 1000, "a"), line("Pens", "2026-11-01", 9000, "b")]  # +800%, 80.00
        self.assertEqual(flux.check(small_pct)["counts"]["steady"], 1)
        self.assertEqual(flux.check(small_amt)["counts"]["steady"], 1)
        self.assertEqual(flux.check(small_amt, min_major=Decimal(50))["counts"]["up"], 1)

    def test_a_month_whose_lines_cancel_out_is_not_called_empty(self):
        # Before: "stopped: Consulting: nothing in 2026-11" beside its own two November lines of +8,000 and -8,000.
        items = [
            line("Consulting", "2026-10-10", 600000, "k1"),
            line("Consulting", "2026-11-20", 800000, "k2"),
            line("Consulting", "2026-11-21", -800000, "k3"),
            line("Rent", "2026-10-01", 350000, "r1"),
            line("Rent", "2026-11-01", 350000, "r2"),
        ]
        a = by_account(flux.check(items))[("Consulting", "USD")]
        self.assertEqual((a["kind"], a["amount_minor"], a["count"]), ("stopped", 0, 2))
        self.assertTrue(
            a["why"].startswith("Consulting: 0.00 USD net in 2026-11 (2 line(s) that cancel out), 6,000.00")
        )
        self.assertNotIn("nothing in", a["why"])
        back = [line("Rent", "2026-10-01", 350000, "r1"), line("Rent", "2026-11-01", 350000, "r2")]
        back += [line("Fees", "2026-10-03", 70000, "f1"), line("Fees", "2026-10-04", -70000, "f2")]
        back += [line("Fees", "2026-11-03", 90000, "f3")]
        b = by_account(flux.check(back))[("Fees", "USD")]
        self.assertEqual(b["kind"], "new")
        self.assertIn("0.00 USD net in 2026-10 (2 line(s) that cancel out)", b["why"])
        self.assertIn("nothing in 2026-10", by_account(flux.check(OCT_NOV))[("Travel", "USD")]["why"])

    def test_steady_answers_cite_nothing(self):
        a = by_account(flux.check(OCT_NOV))[("Rent", "USD")]
        self.assertEqual(a["lines"], [])


class Lines(unittest.TestCase):
    def test_a_line_in_two_exports_counts_once_and_a_repeat_in_one_counts_twice(self):
        both = [
            line("Fees", "2026-11-05", 50000, "f", file="nov.csv"),
            line("Fees", "2026-11-05", 50000, "f", file="all.csv"),
        ]
        twice = [line("Fees", "2026-11-05", 50000, "f"), line("Fees", "2026-11-05", 50000, "f")]
        before = [line("Fees", "2026-10-05", 1, "z")]
        self.assertEqual(by_account(flux.check(both + before))[("Fees", "USD")]["amount_minor"], 50000)
        self.assertEqual(by_account(flux.check(twice + before))[("Fees", "USD")]["amount_minor"], 100000)

    def test_currencies_are_never_mixed(self):
        r = flux.check(
            [
                line("Cloud", "2026-10-01", 10000, "a"),
                line("Cloud", "2026-11-01", 10000, "b"),
                line("Cloud", "2026-11-02", 500000, "c", currency="EUR"),
            ]
        )
        got = by_account(r)
        self.assertEqual(got[("Cloud", "USD")]["kind"], "steady")
        self.assertEqual(got[("Cloud", "EUR")]["kind"], "new")


class Months(unittest.TestCase):
    def test_defaults_are_the_latest_month_against_the_one_before(self):
        r = flux.check(OCT_NOV)
        self.assertEqual((r["month"], r["against"]), ("2026-11", "2026-10"))

    def test_january_is_compared_with_december_of_the_year_before(self):
        self.assertEqual(flux.prior_month("2027-01"), "2026-12")

    def test_a_month_with_no_lines_is_refused_never_read_as_zero(self):
        with self.assertRaises(ValueError) as e:
            flux.check([line("Rent", "2026-11-01", 350000, "r")])
        self.assertIn("no lines in 2026-10", str(e.exception))
        with self.assertRaises(ValueError):
            flux.check(OCT_NOV, month="2026-09")

    def test_any_two_months_can_be_compared(self):
        r = flux.check(OCT_NOV, month="2026-10", against="2026-11")
        self.assertEqual(by_account(r)[("Travel", "USD")]["kind"], "stopped")


class Command(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = proofs.main(["flux", *map(str, args)])
        return code, out.getvalue(), err.getvalue()

    def test_a_bad_month_or_threshold_is_refused_before_any_file_is_read(self):
        for flags, said in (
            (["--month", "2026-13"], "YYYY-MM"),
            (["--pct", "-1"], "zero or more"),
            (["--min", "lots"], "zero or more"),
        ):
            code, _, err = self.run_cli("missing.csv", *flags)
            self.assertEqual(code, 2)
            self.assertIn(said, err)

    def test_a_trial_balance_is_refused_by_every_ledger_job(self):
        balance = {
            "line": 6,
            "kind": "books",
            "file": "tb.csv",
            "record": {
                "type": "trial_balance_line",
                "account": "Checking",
                "balance_minor": 100,
                "side": "debit",
                "as_of": "2026-11-30",
                "currency": "USD",
            },
        }
        mixed = [ledger("2026-11-03", 500, "a"), balance]
        for items in ([balance], mixed):
            for job in (
                ["flux", "tb.csv"],
                ["anomalies", "tb.csv"],
                ["books-bank", "tb.csv", "bank.csv", "--account", "Checking"],
                ["feed", "tb.csv", "bank.csv", "--account", "Checking"],
            ):
                err = io.StringIO()
                with (
                    mock.patch.object(proofs, "_run", return_value=(items, "0" * 64)),
                    contextlib.redirect_stderr(err),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    code = proofs.main(job)
                self.assertEqual(code, 2, job)
                self.assertIn("tb.csv: a trial balance, not a general ledger", err.getvalue(), job)

    def test_the_usage_names_the_job(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = proofs.main([])
        self.assertEqual(code, 2)
        self.assertIn("quarter proofs flux BOOKS...", err.getvalue())


if __name__ == "__main__":
    unittest.main()


class Movers(unittest.TestCase):
    def test_movers_rank_by_change_with_shares_and_entries(self):
        result = flux.check(OCT_NOV, "2026-11", "2026-10", 10.0, Decimal(500), top=3)
        movers = result["movers"]
        ranked = sorted(
            (a for a in result["answers"] if a["change_minor"]),
            key=lambda a: (-abs(a["change_minor"]), a["account"], a["currency"]),
        )
        self.assertEqual([m["account"] for m in movers], [a["account"] for a in ranked[:3]])
        self.assertEqual([m["rank"] for m in movers], [1, 2, 3])
        total = sum(abs(a["change_minor"]) for a in result["answers"])
        for m in movers:
            self.assertEqual(m["share_bp"], abs(m["change_minor"]) * 10000 // total)
            self.assertLessEqual(len(m["lines"]), flux.DRIVERS)
            self.assertEqual(m["change_minor"], m["amount_minor"] - m["prior_amount_minor"])
        self.assertEqual(flux.check(OCT_NOV, "2026-11", "2026-10", 10.0, Decimal(500), top=0)["movers"], [])

    def test_answers_are_unchanged_by_movers_and_two_runs_agree(self):
        a = flux.check(OCT_NOV, "2026-11", "2026-10", 10.0, Decimal(500))
        b = flux.check(list(reversed(OCT_NOV)), "2026-11", "2026-10", 10.0, Decimal(500))
        self.assertEqual(a["movers"], b["movers"])
        self.assertEqual(a["answers"], b["answers"])
        self.assertEqual(set(a["answers"][0]), set(flux.COLUMNS))
