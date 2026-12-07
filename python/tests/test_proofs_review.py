# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs review`: balances that should be empty by close. Every name and amount is made up."""

import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_proofs_tie_out import tb

from quarter import proofs
from quarter.nickel import review


def kinds(result):
    return [(a["kind"], a["account"], a["balance_minor"]) for a in result["answers"]]


class Review(unittest.TestCase):
    def test_each_kind_is_found_by_its_default_name_and_cites_its_line(self):
        r = review.check(
            [
                tb("Checking", 120100, 6),
                tb("Undeposited Funds", 206252, 10),
                tb("Opening Balance Equity", 933750, 18),
                tb("Uncategorized Expense", 4500, 30),
                tb("Historical Adjustment", -413088, 31),
                tb("Ask My Accountant", 0, 32),
            ]
        )
        self.assertEqual(
            kinds(r),
            [
                ("suspense", "Uncategorized Expense", 4500),
                ("undeposited", "Undeposited Funds", 206252),
                ("opening_balance", "Opening Balance Equity", 933750),
                ("opening_balance", "Historical Adjustment", -413088),
                ("clear", "Ask My Accountant", 0),
            ],
        )
        a = r["answers"][1]
        self.assertEqual((a["side"], a["line"], a["as_of"]), ("debit", "tb.csv line 10", "2026-11-30"))
        self.assertIn("Undeposited Funds holds 2,062.52 USD debit on 2026-11-30", a["why"])
        self.assertTrue(
            review.summary(r).startswith("Review of the trial balance at 2026-11-30: 4 account(s) to look at")
        )

    def test_a_sub_account_matches_by_its_last_part_and_case_is_ignored(self):
        r = review.check([tb("Expenses:UNCATEGORIZED EXPENSE", 100, 2), tb("Payments to deposit", 500, 3)])
        self.assertEqual([a["kind"] for a in r["answers"]], ["suspense", "undeposited"])

    def test_a_name_that_only_contains_the_words_is_not_matched(self):
        r = review.check(
            [tb("Funds held for clients, undeposited funds later", 100, 2), tb("Suspense items 2025", 5, 3)]
        )
        self.assertEqual(r["answers"], [])

    def test_no_such_accounts_is_said_and_never_read_as_clear(self):
        r = review.check([tb("Checking", 100, 2), tb("Sales", -100, 3)])
        self.assertEqual(r["accounts_found"], 0)
        self.assertIn("Not read as clear", review.summary(r))

    def test_a_renamed_account_can_be_named(self):
        r = review.check([tb("Clearing - to sort", 700, 2)], extra={"suspense": ["Clearing - to sort"]})
        self.assertEqual(kinds(r), [("suspense", "Clearing - to sort", 700)])


class Command(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = proofs.main(["review", *args])
        return code, out.getvalue(), err.getvalue()

    def test_a_bad_account_flag_is_refused_before_anything_is_read(self):
        for bad in ("clear=Checking", "suspense=", "nope=Checking", "suspense=-x"):
            code, _, err = self.run_cli("tb.csv", "--account", bad)
            self.assertEqual(code, 2, bad)
            self.assertIn("give KIND=NAME", err)


if __name__ == "__main__":
    unittest.main()
