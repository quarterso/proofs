# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs 1099`: vendors paid at or over a threshold in a year, and the W-9 list. Every name is made up."""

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
from quarter.nickel import vendors


def pay(day, minor, eid, party, kind="Check", account="Contractors", other="Operating Checking", **kw):
    """Both sides of one payment, as a general ledger lists them, each naming who it was with."""
    out = [line(account, day, minor, eid, **kw), line(other, day, -minor, eid, **kw)]
    for n, item in enumerate(out):
        item["line"] = int(eid.split("-")[1]) * 10 + n
        item["record"]["party"] = party
        item["record"]["transaction_type"] = kind
    return out


def by_vendor(result):
    return {a["vendor"]: a for a in result["answers"]}


def run(items, year="2026", threshold="600", **kw):
    return vendors.check(items, year, Decimal(threshold), **kw)


class Totals(unittest.TestCase):
    def test_payments_in_the_year_add_up_and_cite_their_rows(self):
        items = pay("2026-03-01", 40000, "e-1", "Alder Design") + pay("2026-09-01", 25000, "e-2", "Alder Design")
        a = by_vendor(run(items))["Alder Design"]
        self.assertEqual((a["kind"], a["paid_minor"], a["payments"], a["threshold_minor"]), ("over", 65000, 2, 60000))
        self.assertEqual(a["lines"], ["books.csv:10", "books.csv:20"])
        self.assertEqual(a["w9"], "not_checked")

    def test_exactly_the_threshold_is_over_and_a_cent_less_is_under(self):
        at = by_vendor(run(pay("2026-03-01", 60000, "e-1", "Alder Design")))["Alder Design"]
        less = by_vendor(run(pay("2026-03-01", 59999, "e-1", "Alder Design")))["Alder Design"]
        self.assertEqual((at["kind"], less["kind"]), ("over", "under"))

    def test_another_year_is_not_counted(self):
        items = pay("2025-12-31", 90000, "e-1", "Alder Design") + pay("2027-01-01", 90000, "e-2", "Alder Design")
        items += pay("2026-06-01", 10000, "e-3", "Alder Design")
        a = by_vendor(run(items))["Alder Design"]
        self.assertEqual((a["kind"], a["paid_minor"], a["lines"]), ("under", 10000, ["books.csv:30"]))

    def test_a_bill_or_a_journal_entry_is_not_a_payment_and_is_named(self):
        items = pay("2026-03-01", 90000, "e-1", "Alder Design", kind="Bill", other="Accounts Payable (A/P)")
        items += pay(
            "2026-03-09", 90000, "e-2", "Alder Design", kind="Bill Payment (Check)", account="Accounts Payable (A/P)"
        )
        r = run(items)
        self.assertEqual(by_vendor(r)["Alder Design"]["paid_minor"], 90000)
        self.assertEqual(r["types_not_counted"], {"Bill": 1})

    def test_one_vendor_spelled_two_ways_is_one_answer(self):
        items = pay("2026-03-01", 40000, "e-1", "Alder Design, LLC") + pay(
            "2026-09-01", 25000, "e-2", "ALDER DESIGN LLC"
        )
        r = run(items)
        self.assertEqual(len(r["answers"]), 1)
        self.assertEqual(r["answers"][0]["paid_minor"], 65000)

    def test_each_currency_has_its_own_total_and_threshold_in_its_minor_units(self):
        items = pay("2026-03-01", 70000, "e-1", "Alder Design") + pay(
            "2026-04-01", 70000, "e-2", "Alder Design", currency="JPY"
        )
        got = {a["currency"]: (a["kind"], a["threshold_minor"]) for a in run(items)["answers"]}
        self.assertEqual(got, {"USD": ("over", 60000), "JPY": ("mixed_currency", 600)})

    def test_a_vendor_paid_in_two_currencies_under_in_each_is_mixed_never_under(self):
        items = pay("2026-03-01", 40000, "e-1", "Alder Design") + pay(
            "2026-04-01", 30000, "e-2", "Alder Design", currency="CAD"
        )
        r = run(items)
        got = {a["currency"]: (a["kind"], a["paid_minor"]) for a in r["answers"]}
        self.assertEqual(got, {"USD": ("mixed_currency", 40000), "CAD": ("mixed_currency", 30000)})
        usd = next(a for a in r["answers"] if a["currency"] == "USD")
        self.assertIn("Also paid 300.00 CAD in 2026. The threshold is in US dollars", usd["why"])
        self.assertEqual(r["counts"]["under"], 0)
        self.assertIn("2 paid in more than one currency", vendors.summary(r))

    def test_a_card_only_currency_does_not_make_a_vendor_mixed(self):
        items = pay("2026-03-01", 40000, "e-1", "Alder Design") + pay(
            "2026-04-01", 30000, "e-2", "Alder Design", currency="CAD", kind="Credit Card Expense"
        )
        got = {a["currency"]: a["kind"] for a in run(items)["answers"]}
        self.assertEqual(got, {"USD": "under", "CAD": "card_only"})

    def test_a_payment_with_no_date_is_counted_apart_never_dropped_silently(self):
        r = run(pay("", 90000, "e-1", "Alder Design") + pay("2026-03-01", 10000, "e-2", "Alder Design"))
        self.assertEqual(r["undated_payments"], 1)
        self.assertIn("1 payment(s) with no date", vendors.summary(r))

    def test_a_payment_that_names_no_one_is_listed_with_its_row_never_dropped(self):
        items = pay("2026-11-02", 500000, "e-1", None) + pay("2026-03-01", 10000, "e-2", "Alder Design")
        items += pay("2026-04-01", 70000, "e-3", "", kind="Credit Card Expense", other="Company Credit Card")
        r = run(items)
        self.assertEqual(
            r["unnamed_payments"], [{"day": "2026-11-02", "where": "books.csv:10", "currency": "USD", "minor": 500000}]
        )
        self.assertIn(
            "1 payment(s) of 5,000.00 USD name no one, so no vendor's total holds them: books.csv:10.",
            vendors.summary(r),
        )
        self.assertEqual(run(pay("2025-11-02", 500000, "e-1", None))["unnamed_payments"], [])

    def test_a_vendor_under_on_dated_payments_with_undated_ones_that_reach_it_is_not_proved_under(self):
        r = run(pay("", 55000, "e-1", "Alder Design") + pay("2026-03-01", 10000, "e-2", "Alder Design"))
        a = by_vendor(r)["Alder Design"]
        self.assertEqual(
            (a["kind"], a["paid_minor"], a["undated_payments"], a["undated_minor"]), ("undated", 10000, 1, 55000)
        )
        self.assertEqual(a["undated_lines"], ["books.csv:10"])
        self.assertIn("could bring it to the threshold", a["why"])
        self.assertIn("1 not proved under (payments with no date)", vendors.summary(r))
        small = by_vendor(run(pay("", 100, "e-1", "Alder Design") + pay("2026-03-01", 10000, "e-2", "Alder Design")))
        self.assertEqual(small["Alder Design"]["kind"], "under")
        only = by_vendor(run(pay("", 90000, "e-1", "Alder Design")))["Alder Design"]
        self.assertEqual((only["kind"], only["payments"]), ("undated", 0))

    def test_the_same_line_in_two_exports_counts_once(self):
        items = pay("2026-03-01", 70000, "e-1", "Alder Design") + pay(
            "2026-03-01", 70000, "e-1", "Alder Design", file="again.csv"
        )
        self.assertEqual(by_vendor(run(items))["Alder Design"]["paid_minor"], 70000)


class Cards(unittest.TestCase):
    def test_a_card_payment_is_left_out_with_its_row(self):
        items = pay("2026-03-01", 70000, "e-1", "Alder Design")
        items += pay("2026-04-01", 500000, "e-2", "Alder Design", kind="Credit Card Expense", other="Company Card")
        a = by_vendor(run(items))["Alder Design"]
        self.assertEqual((a["paid_minor"], a["excluded_minor"], a["excluded_payments"]), (70000, 500000, 1))
        self.assertEqual(a["excluded_lines"], ["books.csv:20"])
        self.assertIn("left out", a["why"])

    def test_an_account_named_like_a_credit_card_or_named_by_the_caller_is_a_card(self):
        named = pay("2026-04-01", 90000, "e-1", "Alder Design", kind="Expense", other="Business Credit Card")
        told = pay("2026-04-01", 90000, "e-1", "Alder Design", kind="Expense", other="Processor Balance")
        self.assertEqual(by_vendor(run(named))["Alder Design"]["kind"], "card_only")
        self.assertEqual(by_vendor(run(told))["Alder Design"]["kind"], "over")
        self.assertEqual(by_vendor(run(told, card_accounts=["processor balance"]))["Alder Design"]["kind"], "card_only")

    def test_card_only_is_never_over_whatever_the_amount(self):
        r = run(pay("2026-04-01", 9000000, "e-1", "Alder Design", kind="Credit Card Expense"))
        self.assertEqual(
            r["counts"],
            {"no_w9": 0, "over": 0, "mixed_currency": 0, "undated": 0, "unproved": 0, "under": 0, "card_only": 1},
        )


class W9(unittest.TestCase):
    ITEMS = pay("2026-03-01", 70000, "e-1", "Alder Design, LLC") + pay("2026-03-02", 70000, "e-2", "Birch Staffing")

    def test_a_vendor_over_the_threshold_and_off_the_list_is_first(self):
        r = run(self.ITEMS, w9=["alder design llc"])
        self.assertEqual(
            [(a["kind"], a["vendor"], a["w9"]) for a in r["answers"]],
            [("no_w9", "Birch Staffing", "missing"), ("over", "Alder Design, LLC", "on_file")],
        )

    def test_under_the_threshold_is_never_no_w9(self):
        r = run(self.ITEMS, threshold="2000", w9=[])
        self.assertEqual({a["kind"] for a in r["answers"]}, {"under"})


class Refusals(unittest.TestCase):
    def test_books_with_no_transaction_types_are_refused_not_read_as_no_vendors(self):
        with self.assertRaisesRegex(ValueError, "0.3.6"):
            run([line("Rent", "2026-03-01", 100, "r1"), line("Bank", "2026-03-01", -100, "r1")])

    def test_no_ledger_lines(self):
        with self.assertRaisesRegex(ValueError, "no ledger lines"):
            run([])

    def test_the_command_needs_a_year_and_a_threshold_above_zero(self):
        for args in (
            ["b.csv", "--threshold", "600"],
            ["b.csv", "--year", "2026"],
            ["b.csv", "--year", "26", "--threshold", "600"],
            ["b.csv", "--year", "2026", "--threshold", "0"],
            ["b.csv", "--year", "2026", "--threshold", "nan"],
            ["b.csv", "--year", "2026", "--threshold", "x"],
        ):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(proofs.main(["1099", *args]), 2, args)

    def test_a_w9_list_needs_a_vendor_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            good, bad = Path(tmp) / "good.csv", Path(tmp) / "bad.csv"
            good.write_text("Name,received\nAlder Design,2026-01-02\n,\n", encoding="utf-8")
            bad.write_text("payee\nAlder Design\n", encoding="utf-8")
            self.assertEqual(proofs._w9_names(good), ["Alder Design"])
            with self.assertRaisesRegex(proofs.Refused, "vendor"):
                proofs._w9_names(bad)


class Deterministic(unittest.TestCase):
    def test_the_same_books_in_another_order_give_the_same_answers(self):
        items = pay("2026-03-01", 70000, "e-1", "Alder Design") + pay("2026-03-02", 70000, "e-2", "Birch Staffing")
        items += pay("2026-05-02", 1000, "e-3", "Cedar Print")
        self.assertEqual(run(items)["answers"], run(list(reversed(items)))["answers"])


if __name__ == "__main__":
    unittest.main()
