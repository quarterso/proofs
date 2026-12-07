# SPDX-License-Identifier: Apache-2.0
"""tie-out reports what the trial balance says about itself: debits and credits that differ, and how it was read.

Quarter Ingest 0.3.8 puts both on every trial_balance_line: `out_of_balance_minor` (debits less credits, 0 when they
agree) and `notes` (such as "no total row; totals checked by sum"). Every name and amount is made up."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_proofs_tie_out import BOOKS, gl, tb

from quarter.nickel import tie_out


def said(item, out_of_balance=0, notes=()):
    item["record"]["out_of_balance_minor"] = out_of_balance
    item["record"]["notes"] = list(notes)
    return item


class Findings(unittest.TestCase):
    def test_debits_over_credits_is_reported_plainly(self):
        closing = [said(tb("Checking", 50000, 6), 100), said(tb("Sales", -49900, 7), 100)]
        r = tie_out.check(BOOKS, closing)
        self.assertEqual(r["trial_balance"]["out_of_balance_minor"], 100)
        self.assertIn("- The trial balance's debits exceed its credits by 1.00 USD.", tie_out.summary(r))
        self.assertFalse(r["ties"])

    def test_credits_over_debits_is_said_the_other_way(self):
        closing = [said(tb("Checking", 49900, 6), -100), said(tb("Sales", -50000, 7), -100)]
        r = tie_out.check(BOOKS, closing)
        self.assertIn("- The trial balance's credits exceed its debits by 1.00 USD.", tie_out.summary(r))

    def test_the_no_total_row_note_is_reported_once(self):
        note = "no total row; totals checked by sum"
        closing = [said(tb("Checking", 50000, 6), notes=[note]), said(tb("Sales", -50000, 7), notes=[note])]
        r = tie_out.check(BOOKS, closing)
        self.assertEqual(r["trial_balance"]["notes"], [note])
        self.assertTrue(r["ties"])
        self.assertEqual(tie_out.summary(r).count(note), 1)
        self.assertIn("- The trial balance: no total row; totals checked by sum.", tie_out.summary(r))

    def test_the_opening_trial_balance_says_its_own(self):
        books = BOOKS + [gl("Checking", "2025-12-15", 1000, "x", 3), gl("Sales", "2025-12-15", -1000, "x", 4)]
        start = [said(tb("Checking", 1000, 2, "2025-12-31"), 200), said(tb("Sales", -800, 3, "2025-12-31"), 200)]
        r = tie_out.check(books, [tb("Checking", 51000, 6), tb("Sales", -50800, 7)], start)
        self.assertEqual(r["opening_trial_balance"]["out_of_balance_minor"], 200)
        self.assertIn("- The opening trial balance's debits exceed its credits by 2.00 USD.", tie_out.summary(r))

    def test_a_trial_balance_that_says_nothing_adds_nothing(self):
        r = tie_out.check(BOOKS, [tb("Checking", 50000, 6), tb("Sales", -50000, 7)])
        self.assertEqual(r["trial_balance"], {"out_of_balance_minor": 0, "currency": "USD", "notes": []})
        self.assertEqual(len(tie_out.summary(r).splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
