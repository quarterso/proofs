# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs payroll`: the payroll register against the ledger, each component on its own. Names are made up."""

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
from quarter.nickel import payroll

START, END = "2026-11-01", "2026-11-30"
WAGES, TAX, HELD, OWED, BANK = "Wages Expense", "Payroll Tax Expense", "Withholding", "Employer Taxes Due", "Checking"
MAP = [
    {"component": "gross", "account": WAGES, "side": "debit"},
    {"component": "employer_taxes", "account": TAX, "side": "debit"},
    {"component": "employee_taxes", "account": HELD, "side": "credit"},
    {"component": "net", "account": BANK, "side": "credit"},
]


def run(pay_date, n=2, period_end=None, **amounts):
    amounts = {"gross": "1000.00", "employee_taxes": "220.00", "employer_taxes": "76.50", "net": "780.00", **amounts}
    return {
        "line": n,
        "pay_date": pay_date,
        "period_end": period_end,
        "amounts": {k: Decimal(v) for k, v in amounts.items()},
    }


def posted(day, eid, gross=100000, held=22000, employer=7650, net=78000):
    """One pay run as the ledger books it: wages and employer tax debited; withholding, tax due and cash credited."""
    return [
        line(WAGES, day, gross, eid),
        line(TAX, day, employer, eid),
        line(HELD, day, -held, eid),
        line(OWED, day, -employer, eid),
        line(BANK, day, -net, eid),
    ]


def by(result):
    return {a["component"]: a for a in result["answers"]}


def check(books, runs, mapping=MAP, **kw):
    return payroll.check(books, runs, mapping, START, END, **kw)


class EachOnItsOwn(unittest.TestCase):
    def test_a_clean_month_ties_every_component(self):
        r = check(posted("2026-11-13", "a") + posted("2026-11-27", "b"), [run("2026-11-13"), run("2026-11-27", 3)])
        self.assertEqual({c: a["kind"] for c, a in by(r).items()}, dict.fromkeys(MAP_NAMES, "tied"))
        gross = by(r)["gross"]
        self.assertEqual((gross["register_minor"], gross["ledger_minor"], gross["runs"]), (200000, 200000, 2))
        self.assertEqual(gross["register_rows"], ["register.csv:2", "register.csv:3"])
        self.assertEqual(gross["cited_lines"], [])

    def test_an_amount_booked_to_the_wrong_account_shows_as_two_differences_never_netted(self):
        # 9.00 of employer tax booked as wages: the two totals together are right, each alone is wrong.
        books = posted("2026-11-13", "a", gross=100900, employer=7650)
        books[1]["record"]["amount_minor"] = 6750
        r = check(books, [run("2026-11-13")])
        self.assertEqual((by(r)["gross"]["kind"], by(r)["gross"]["difference_minor"]), ("differs", 900))
        self.assertEqual(
            (by(r)["employer_taxes"]["kind"], by(r)["employer_taxes"]["difference_minor"]), ("differs", -900)
        )
        self.assertEqual(r["counts"]["tied"], 2)
        self.assertTrue(by(r)["gross"]["cited_lines"])

    def test_a_reversal_on_the_other_side_is_shown_and_not_netted_in(self):
        # wages posted 1,100.00 and 100.00 reversed: the net is the register's 1,000.00, and it still does not tie.
        books = [*posted("2026-11-13", "a", gross=110000), line(WAGES, "2026-11-14", -10000, "rev")]
        a = by(check(books, [run("2026-11-13")]))["gross"]
        self.assertEqual((a["kind"], a["ledger_minor"], a["difference_minor"]), ("differs", 110000, 10000))
        self.assertEqual((a["other_side_lines"], a["other_side_minor"]), (1, 10000))
        self.assertIn("not netted in", a["why"])

    def test_a_component_on_the_wrong_side_of_its_account_does_not_tie(self):
        books = posted("2026-11-13", "a")
        books[2]["record"]["amount_minor"] = 22000  # withholding debited where it should be credited
        a = by(check(books, [run("2026-11-13")]))["employee_taxes"]
        self.assertEqual((a["kind"], a["ledger_minor"], a["other_side_minor"]), ("differs", 0, 22000))


MAP_NAMES = [m["component"] for m in MAP]


SHARED = [
    {"component": "employee_taxes", "account": "Payroll Liabilities", "side": "credit"},
    {"component": "employer_taxes", "account": "Payroll Liabilities", "side": "credit"},
]
RUNS = [run("2026-11-13", 2, "2026-11-08"), run("2026-12-04", 3, "2026-11-29"), run("2026-11-02", 4, "2026-10-28")]


class EmployerAndEmployeeTaxes(unittest.TestCase):
    def books(self, held, employer):
        return [
            line("Payroll Liabilities", "2026-11-13", -held, "a"),
            line("Payroll Liabilities", "2026-11-13", -employer, "a2"),
        ]

    def test_two_components_in_one_account_are_never_tied_even_when_the_sum_agrees(self):
        r = check(self.books(22000, 7650), [run("2026-11-13")], SHARED)
        a = by(r)["employee_taxes + employer_taxes"]
        self.assertEqual(
            (a["kind"], a["register_minor"], a["ledger_minor"], a["difference_minor"]),
            ("not_separable", 29650, 29650, 0),
        )
        self.assertIn("cannot tie each on its own", a["why"])
        self.assertEqual(r["counts"]["tied"], 0)

    def test_one_over_and_the_other_under_by_the_same_amount_is_not_hidden(self):
        r = check(self.books(22100, 7550), [run("2026-11-13")], SHARED)
        self.assertEqual(by(r)["employee_taxes + employer_taxes"]["kind"], "not_separable")

    def test_separate_accounts_tie_separately_and_an_error_in_one_stays_in_one(self):
        books = posted("2026-11-13", "a", held=22100)
        mapping = [*MAP, {"component": "employer_due", "account": OWED, "side": "credit"}]
        r = check(books, [run("2026-11-13", employer_due="76.50")], mapping)
        self.assertEqual(
            (by(r)["employee_taxes"]["kind"], by(r)["employee_taxes"]["difference_minor"]), ("differs", 100)
        )
        self.assertEqual(by(r)["employer_due"]["kind"], "tied")

    def test_the_same_account_on_two_sides_is_two_answers(self):
        mapping = [
            {"component": "gross", "account": "Clearing", "side": "debit"},
            {"component": "net", "account": "Clearing", "side": "credit"},
        ]
        books = [line("Clearing", "2026-11-13", 100000, "a"), line("Clearing", "2026-11-13", -78000, "b")]
        r = check(books, [run("2026-11-13")], mapping)
        # each side has the other component on its other side, so neither can be called tied
        self.assertEqual((by(r)["gross"]["kind"], by(r)["net"]["kind"]), ("tied_on_side", "tied_on_side"))


class WhichMonth(unittest.TestCase):
    def test_by_pay_date_a_run_paid_next_month_is_left_out_and_counted(self):
        r = check(posted("2026-11-13", "a") + posted("2026-11-02", "c"), RUNS)
        self.assertEqual(
            (r["by"], r["runs"], r["runs_outside"]), ("pay_date", 2, [{"line": 3, "pay_date": "2026-12-04"}])
        )
        self.assertEqual(by(r)["gross"]["kind"], "tied")
        self.assertIn("1 pay run(s) with a pay date outside the period were left out.", payroll.summary(r))

    def test_by_period_end_the_same_register_picks_other_runs(self):
        r = check(posted("2026-11-08", "a") + posted("2026-11-29", "b"), RUNS, by="period_end")
        self.assertEqual((r["runs"], r["runs_outside"]), (2, [{"line": 4, "period_end": "2026-10-28"}]))
        self.assertEqual(by(r)["gross"]["register_rows"], ["register.csv:2", "register.csv:3"])
        self.assertEqual(by(r)["gross"]["kind"], "tied")

    def test_the_first_and_last_day_are_inside(self):
        r = check(posted(START, "a") + posted(END, "b"), [run(START), run(END, 3)])
        self.assertEqual((r["runs"], by(r)["net"]["kind"]), (2, "tied"))

    def test_a_run_with_no_deciding_date_is_refused_not_dropped(self):
        with self.assertRaisesRegex(ValueError, "line 2: no period_end"):
            check(posted("2026-11-13", "a"), [run("2026-11-13")], by="period_end")
        with self.assertRaisesRegex(ValueError, "no pay run with a pay_date"):
            check(posted("2026-11-13", "a"), [run("2026-12-13")])

    def test_a_ledger_line_outside_the_period_is_not_counted(self):
        books = posted("2026-11-13", "a") + posted("2026-12-11", "b")
        self.assertEqual(by(check(books, [run("2026-11-13")]))["gross"]["ledger_minor"], 100000)

    def test_an_undated_line_on_the_components_side_stops_the_tie_and_says_so(self):
        books = [*posted("2026-11-13", "a"), line(WAGES, "", 500, "x")]
        a = by(check(books, [run("2026-11-13")]))["gross"]
        self.assertEqual((a["kind"], a["difference_minor"], a["undated_lines"]), ("differs", 0, 1))
        self.assertIn("no date", a["why"])


class Mapping(unittest.TestCase):
    def test_a_component_with_no_account_is_never_assumed_to_tie(self):
        r = check(posted("2026-11-13", "a"), [run("2026-11-13", benefits="40.00")])
        a = by(r)["benefits"]
        self.assertEqual(
            (a["kind"], a["register_minor"], a["ledger_minor"], a["account"]), ("not_mapped", 4000, None, None)
        )

    def test_an_account_the_ledger_does_not_have_is_never_zero(self):
        mapping = [{"component": "gross", "account": "Salaries", "side": "debit"}]
        a = by(check(posted("2026-11-13", "a"), [run("2026-11-13", gross="0")], mapping))["gross"]
        self.assertEqual((a["kind"], a["ledger_minor"]), ("not_in_ledger", None))

    def test_a_bad_map_is_refused(self):
        books, runs = posted("2026-11-13", "a"), [run("2026-11-13")]
        for mapping, said in (
            ([{"component": "gross", "account": WAGES, "side": "left"}], "no side"),
            ([MAP[0], MAP[0]], "twice"),
            ([{"component": "bonus", "account": WAGES, "side": "debit"}], "not a column of the register"),
        ):
            with self.assertRaisesRegex(ValueError, said):
                check(books, runs, mapping)

    def test_empty_books_and_a_backwards_period(self):
        with self.assertRaisesRegex(ValueError, "no ledger lines"):
            check([], [run("2026-11-13")])
        with self.assertRaisesRegex(ValueError, "starts"):
            payroll.check(posted("2026-11-13", "a"), [run("2026-11-13")], MAP, END, START)

    def test_the_order_of_the_inputs_does_not_matter(self):
        books = posted("2026-11-13", "a", gross=100100) + posted("2026-11-27", "b")
        runs = [run("2026-11-13"), run("2026-11-27", 3)]
        first, again = check(books, runs), check(list(reversed(books)), list(reversed(runs)), list(reversed(MAP)))
        key = lambda r: [(a["kind"], a["component"], a["difference_minor"]) for a in r["answers"]]
        self.assertEqual(key(first), key(again))


class Files(unittest.TestCase):
    def test_the_register_and_map_read_as_people_write_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg, mp = Path(tmp) / "register.csv", Path(tmp) / "map.csv"
            reg.write_text(
                'Pay_Date,Period_End,Gross,Net\n11/13/2026,2026-11-08,"$1,000.00",(5.00)\n,,,\n', encoding="utf-8"
            )
            mp.write_text(
                "Component,Account,Side,Other_Side\nGross,Wages Expense,Debit,\nNet,Clearing,Credit,Payments\nTax,Due,credit\n",
                encoding="utf-8",
            )
            self.assertEqual(
                proofs._payroll_register(reg),
                [
                    {
                        "line": 2,
                        "pay_date": "2026-11-13",
                        "period_end": "2026-11-08",
                        "amounts": {"gross": Decimal("1000.00"), "net": Decimal("-5.00")},
                    }
                ],
            )
            self.assertEqual(
                proofs._payroll_map(mp),
                [
                    {"component": "gross", "account": "Wages Expense", "side": "debit", "other_side": None},
                    {"component": "net", "account": "Clearing", "side": "credit", "other_side": "payments"},
                    {"component": "tax", "account": "Due", "side": "credit", "other_side": None},
                ],
            )

    def test_bad_files_are_refused_with_the_line(self):
        cases = {
            "nodate.csv": ("gross,net\n1,1\n", "`pay_date` column", proofs._payroll_register),
            "baddate.csv": ("pay_date,gross\n13/45/2026,1\n", "baddate.csv line 2: pay_date", proofs._payroll_register),
            "badamount.csv": (
                "pay_date,gross\n2026-11-13,lots\n",
                "badamount.csv line 2: the gross amount",
                proofs._payroll_register,
            ),
            "twice.csv": ("pay_date,gross,gross\n2026-11-13,1,1\n", "each named once", proofs._payroll_register),
            "blank.csv": (
                "pay_date,gross,net\n2026-11-13,,5\n",
                "line 2: the gross amount is blank",
                proofs._payroll_register,
            ),
            "noside.csv": (
                "component,account\ngross,Wages\n",
                "`component`, `account` and `side`",
                proofs._payroll_map,
            ),
            "badside.csv": ("component,account,side\ngross,Wages,up\n", "badside.csv line 2", proofs._payroll_map),
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, (text, said, reader) in cases.items():
                path = Path(tmp) / name
                path.write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(proofs.Refused, said):
                    reader(path)

    def test_the_command_needs_its_files_and_real_days(self):
        ok = ["b.csv", "--register", "r.csv", "--map", "m.csv", "--from", START, "--to", END]
        for args in (ok[:5], ok[:3] + ok[5:], [*ok[:7], "--to", "2026-11-31"], [*ok, "--by", "week"]):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(proofs.main(["payroll", *args]), 2, args)


def waive(component, waiver="payments"):
    return [dict(m, other_side=waiver) if m["component"] == component else m for m in MAP]


class OtherSide(unittest.TestCase):
    def test_a_posting_reversed_in_full_is_tied_on_side_never_tied(self):
        # wages debited 1,000.00 and credited 1,000.00: the debit side equals the register and the books carry zero.
        books = [*posted("2026-11-13", "a"), line(WAGES, "2026-11-20", -100000, "rev")]
        r = check(books, [run("2026-11-13")])
        a = by(r)["gross"]
        self.assertEqual(
            (a["kind"], a["ledger_minor"], a["other_side_minor"], a["difference_minor"]),
            ("tied_on_side", 100000, 100000, 0),
        )
        self.assertIn("not a tie", a["why"])
        self.assertEqual((r["counts"]["tied_on_side"], r["counts"]["tied"]), (1, 3))
        self.assertTrue(a["cited_lines"])
        self.assertIn("1 tie on one side only", payroll.summary(r))

    def test_a_partial_reversal_that_leaves_the_side_equal_is_tied_on_side(self):
        books = [*posted("2026-11-13", "a"), line(WAGES, "2026-11-20", -1, "rev")]
        self.assertEqual(by(check(books, [run("2026-11-13")]))["gross"]["kind"], "tied_on_side")

    def test_a_liability_paid_down_is_tied_on_side_until_the_map_says_payments_are_expected(self):
        books = [*posted("2026-11-13", "a"), line(HELD, "2026-11-20", 22000, "dep")]
        a = by(check(books, [run("2026-11-13")]))["employee_taxes"]
        self.assertEqual((a["kind"], a["ledger_minor"], a["other_side_minor"]), ("tied_on_side", 22000, 22000))
        a = by(check(books, [run("2026-11-13")], waive("employee_taxes")))["employee_taxes"]
        self.assertEqual((a["kind"], a["other_side_lines"], a["other_side_minor"]), ("tied", 1, 22000))
        self.assertIn("payments out of this account are expected", a["why"])

    def test_the_waiver_never_hides_a_difference(self):
        books = [*posted("2026-11-13", "a", held=22100), line(HELD, "2026-11-20", 22000, "dep")]
        a = by(check(books, [run("2026-11-13")], waive("employee_taxes")))["employee_taxes"]
        self.assertEqual((a["kind"], a["difference_minor"]), ("differs", 100))

    def test_the_waiver_on_an_expense_or_an_unknown_waiver_is_refused(self):
        books, runs = posted("2026-11-13", "a"), [run("2026-11-13")]
        for mapping in (waive("gross"), waive("employer_taxes"), waive("employee_taxes", "any")):
            with self.assertRaisesRegex(ValueError, "an expense is never waived"):
                check(books, runs, mapping)

    def test_only_tied_counts_as_tied_for_the_exit(self):
        books = [*posted("2026-11-13", "a"), line(WAGES, "2026-11-20", -100000, "rev")]
        r = check(books, [run("2026-11-13")])
        self.assertLess(r["counts"]["tied"], len(r["answers"]))


class Amounts(unittest.TestCase):
    def test_more_decimals_than_the_currency_has_are_refused_not_rounded_to_a_tie(self):
        with self.assertRaisesRegex(ValueError, "line 2: the gross amount 1000.004 has more than 2 decimal"):
            check(posted("2026-11-13", "a"), [run("2026-11-13", gross="1000.004")])
        same = by(check(posted("2026-11-13", "a"), [run("2026-11-13", gross="1000.0000")]))
        self.assertEqual(same["gross"]["kind"], "tied")

    def test_a_currency_with_no_decimals_refuses_cents(self):
        mapping = [{"component": "gross", "account": WAGES, "side": "debit"}]
        books = [line(WAGES, "2026-11-13", 1000, "a", currency="JPY")]
        one = {"line": 2, "pay_date": "2026-11-13", "period_end": None, "amounts": {"gross": Decimal(1000)}}
        self.assertEqual(by(check(books, [one], mapping))["gross"]["kind"], "tied")
        half = {**one, "amounts": {"gross": Decimal("1000.5")}}
        with self.assertRaisesRegex(ValueError, "more than 0 decimal"):
            check(books, [half], mapping)

    def test_a_run_missing_a_component_is_refused_a_blank_is_not_a_zero(self):
        short = run("2026-11-27", 3)
        del short["amounts"]["gross"]
        with self.assertRaisesRegex(ValueError, "line 3: no gross amount; a blank is not a zero"):
            check(posted("2026-11-13", "a"), [run("2026-11-13"), short])

    def test_a_component_written_as_zero_with_nothing_on_its_side_ties_at_zero(self):
        mapping = [*MAP, {"component": "bonus", "account": "Bonus Expense", "side": "debit"}]
        books = [*posted("2026-11-13", "a"), line("Bonus Expense", "2026-10-13", 500, "old")]
        a = by(check(books, [run("2026-11-13", bonus="0")], mapping))["bonus"]
        self.assertEqual((a["kind"], a["register_minor"], a["ledger_minor"]), ("tied", 0, 0))


if __name__ == "__main__":
    unittest.main()
