# SPDX-License-Identifier: Apache-2.0
"""The ledger's own opening balances (opening_balance_line) in tie-out and schedule, and the periods_differ guard.

Xero's Account Transactions report states each balance sheet account's opening balance on the day before its period,
and none for income and expense accounts. Against a year-to-date trial balance, a ledger of October to December can
tie a balance sheet account as opening plus lines, but an income or expense account holds only those months: it is
`periods_differ`, never tied, even when the amounts happen to match. Invented lines in CI; the real Xero demo-company
exports only when QUARTER_REAL_EXPORTS names their folder (and QUARTER_INGEST_BIN the reader).
"""

import os
import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_proofs_tie_out import gl, tb

from quarter import files
from quarter.nickel import schedule, tie_out


def opening(account, minor, line, as_of="2026-09-30", file="books.csv"):
    return {
        "file": file,
        "kind": "books",
        "line": line,
        "record": {
            "type": "opening_balance_line",
            "account": account,
            "balance_minor": minor,
            "as_of": as_of,
            "currency": "USD",
        },
    }


def by(result):
    return {a["account"]: a for a in result["answers"]}


# October to December: Checking opens at 1,000.00; Wages has no opening balance (an expense account).
LEDGER = [
    opening("Checking", 100000, 3),
    gl("Checking", "2026-10-15", -40000, "pair-5-9", 5),
    gl("Wages", "2026-10-15", 40000, "pair-5-9", 9),
    gl("Sales", "2026-11-02", -25000, "row-12", 12),
]
YTD = [
    tb("Checking", 60000, 4, "2026-12-31"),
    tb("Wages", 40000, 5, "2026-12-31"),
    tb("Sales", -90000, 6, "2026-12-31"),
]


class TieOut(unittest.TestCase):
    def test_a_balance_sheet_account_compares_as_opening_plus_lines(self):
        r = tie_out.check(LEDGER, YTD)
        self.assertEqual((r["opening"], r["opening_from"]), ("2026-09-30", "ledger"))
        self.assertEqual((by(r)["Checking"]["kind"], by(r)["Checking"]["ledger_minor"]), ("tied", 60000))
        self.assertIn("Opening balances are the ledger's own, at 2026-09-30.", tie_out.summary(r))

    def test_an_income_or_expense_account_is_never_tied_when_the_periods_differ(self):
        r = tie_out.check(LEDGER, YTD)
        wages, sales = by(r)["Wages"], by(r)["Sales"]
        # Wages matches the year to date by coincidence: still periods_differ, not tied.
        self.assertEqual(
            (wages["kind"], wages["ledger_minor"], wages["trial_balance_minor"]), ("periods_differ", 40000, 40000)
        )
        self.assertEqual(sales["kind"], "periods_differ")
        self.assertIn("cover different periods and are not compared", wages["why"])
        self.assertFalse(r["ties"])
        self.assertEqual(r["counts"]["periods_differ"], 2)

    def test_a_ledger_that_opens_on_the_last_day_of_last_year_compares_every_account(self):
        whole = [opening("Checking", 100000, 3, "2025-12-31")] + LEDGER[1:]
        r = tie_out.check(whole, YTD)
        self.assertEqual(by(r)["Wages"]["kind"], "tied")
        self.assertEqual(by(r)["Sales"]["kind"], "differs")

    def test_an_opening_trial_balance_wins_over_the_ledgers_own(self):
        start = [
            tb("Checking", 100000, 2, "2026-09-30"),
            tb("Wages", 0, 3, "2026-09-30"),
            tb("Sales", -65000, 4, "2026-09-30"),
        ]
        r = tie_out.check(LEDGER, YTD, start)
        self.assertEqual(r["opening_from"], "trial balance")
        self.assertEqual(
            {a["account"]: a["kind"] for a in r["answers"]}, {"Checking": "tied", "Wages": "tied", "Sales": "tied"}
        )

    def test_a_ledger_with_no_opening_lines_reads_as_before(self):
        r = tie_out.check(LEDGER[1:], YTD)
        self.assertEqual((r["opening"], r["opening_from"]), (None, None))
        self.assertNotIn("periods_differ", {a["kind"] for a in r["answers"]})


class Schedule(unittest.TestCase):
    def test_the_ledgers_own_opening_balance_is_used_and_said(self):
        rows = [{"account": "Checking", "amount": Decimal("600.00"), "side": "debit", "line": 2}]
        r = schedule.check(LEDGER, rows, "2026-12-31")
        self.assertEqual((r["opening"], r["opening_from"]), ("2026-09-30", "ledger"))
        self.assertEqual((r["answers"][0]["kind"], r["answers"][0]["ledger_minor"]), ("tied", 60000))
        self.assertIn("Opening balances are the ledger's own, at 2026-09-30.", schedule.summary(r))


class Close(unittest.TestCase):
    def test_a_ledger_with_opening_balance_lines_is_the_packs_ledger(self):
        from quarter.nickel import close

        found = close.sort([("at.xlsx", "0" * 64, LEDGER, None), ("tb.xlsx", "0" * 64, YTD, None)])
        self.assertEqual([x["file"] for x in found["ledger"]], ["at.xlsx"])
        self.assertEqual(found["unused"], [])

    def test_accounts_whose_periods_differ_keep_the_month_from_closing(self):
        from quarter.nickel import close

        p = close.run([("at.xlsx", "0" * 64, LEDGER, None), ("tb.xlsx", "0" * 64, YTD, None)], "2026-12", None, list)
        tie = next(c for c in p["checks"] if c["check"] == "tie-out")
        self.assertEqual((tie["state"], tie["to_review"]), ("review", 2))
        self.assertFalse(p["ready"])


REAL = os.environ.get("QUARTER_REAL_EXPORTS")


@unittest.skipUnless(REAL and os.environ.get("QUARTER_INGEST_BIN"), "set QUARTER_REAL_EXPORTS and QUARTER_INGEST_BIN")
class RealXero(unittest.TestCase):
    def test_the_real_xero_ledger_ties_its_balance_sheet_and_never_its_income_and_expense(self):
        folder = Path(REAL)
        _h, books = files.run(folder / "xero-demo-us-account-transactions-2026-10-01-to-2026-12-31.xlsx")
        _h, closing = files.run(folder / "xero-demo-us-trial-balance-2026-12-31.xlsx")
        r = tie_out.check(books, closing)
        kinds = {a["account"]: a["kind"] for a in r["answers"]}
        self.assertEqual(r["opening_from"], "ledger")
        # The four income and expense accounts whose October-December lines equal the year to date by coincidence.
        for name in ("Cost of Goods Sold", "Payroll Tax Expense", "Postage & Delivery", "Wages and Salaries"):
            a = next(x for x in r["answers"] if x["account"] == name)
            self.assertEqual(a["kind"], "periods_differ", name)
            self.assertEqual(a["ledger_minor"], a["trial_balance_minor"], name)
        self.assertEqual(sum(k == "tied" for k in kinds.values()), 12)
        self.assertEqual(sum(k == "periods_differ" for k in kinds.values()), 20)
        self.assertEqual(sum(k in ("differs", "explained") for k in kinds.values()), 0)


if __name__ == "__main__":
    unittest.main()
