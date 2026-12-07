# SPDX-License-Identifier: Apache-2.0
"""aging and ap-aging use the ledger's own opening balance (opening_balance_line), as tie-out does.

The opening balance names no customer or vendor, so the total can tie to the cent while no party is ever tied: each
party whose amounts match is `unproved`, and the answers say the account ties only with the ledger's opening balance,
which names no party. Invented rows in CI; the real Xero demo-company exports only when QUARTER_REAL_EXPORTS names
their folder (and QUARTER_INGEST_BIN the reader)."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_proofs_aging import booked, owed
from test_proofs_ap_aging import due

from quarter import files
from quarter.nickel import aging

ONLY = "ties only with the ledger's opening balance, which names no party"


def opening(account, minor, as_of="2026-09-30"):
    return {
        "file": "books.xlsx",
        "kind": "books",
        "line": 4,
        "record": {
            "type": "opening_balance_line",
            "account": account,
            "balance_minor": minor,
            "as_of": as_of,
            "currency": "USD",
        },
    }


class Receivables(unittest.TestCase):
    def setUp(self):
        # 800.00 owed by Alder from before October sits in the opening; Birch's 200.00 invoice is in October.
        books = [opening("Accounts Receivable", 80000), booked("2026-10-05", 20000, "Birch Studio", 9)]
        self.r = aging.check(
            books, [owed("Alder Pottery", 80000, 7), owed("Birch Studio", 20000, 8)], "Accounts Receivable"
        )

    def test_the_total_ties_only_with_the_ledgers_opening_and_says_so(self):
        t = next(a for a in self.r["answers"] if a["kind"].startswith("total"))
        self.assertEqual((t["ledger_minor"], t["aging_minor"], t["difference_minor"]), (100000, 100000, 0))
        self.assertIn("opening from the ledger at 2026-09-30", t["why"])
        self.assertIn(f"The total {ONLY}.", t["why"])
        self.assertEqual((self.r["opening"], self.r["opening_from"]), ("2026-09-30", "ledger"))

    def test_no_customer_is_tied_or_given_the_opening(self):
        kinds = {a["customer"]: a["kind"] for a in self.r["answers"] if a["customer"]}
        self.assertEqual(kinds, {"Alder Pottery": "aging_only", "Birch Studio": "unproved"})
        birch = next(a for a in self.r["answers"] if a["customer"] == "Birch Studio")
        self.assertIn(ONLY, birch["why"])
        loose = next(a for a in self.r["answers"] if a["kind"] == "unassigned")
        self.assertEqual(loose["ledger_minor"], 80000)
        self.assertIn("names no customer either (opening from the ledger at 2026-09-30)", loose["why"])


class Payables(unittest.TestCase):
    def test_the_payables_total_ties_only_with_the_opening_and_no_vendor_ties(self):
        books = [
            opening("Accounts Payable", -50000),
            booked("2026-10-07", -12000, "Corner Lumber", 9, account="Accounts Payable"),
        ]
        r = aging.check(
            books,
            [due("Delta Power", 50000, 7), due("Corner Lumber", 12000, 8)],
            "Accounts Payable",
            book=aging.PAYABLES,
        )
        t = next(a for a in r["answers"] if a["kind"].startswith("total"))
        self.assertEqual((t["ledger_minor"], t["ledger_side"], t["difference_minor"]), (-62000, "credit", 0))
        self.assertIn(f"The total {ONLY}.", t["why"])
        kinds = {a["vendor"]: a["kind"] for a in r["answers"] if a["vendor"]}
        self.assertEqual(kinds, {"Corner Lumber": "unproved", "Delta Power": "aging_only"})
        self.assertNotIn("tied", kinds.values())


REAL = os.environ.get("QUARTER_REAL_EXPORTS")


@unittest.skipUnless(REAL and os.environ.get("QUARTER_INGEST_BIN"), "set QUARTER_REAL_EXPORTS and QUARTER_INGEST_BIN")
class RealXero(unittest.TestCase):
    def check(self, aging_file, account, book):
        folder = Path(REAL)
        _h, books = files.run(folder / "xero-demo-us-account-transactions-2026-10-01-to-2026-12-31.xlsx")
        _h, aged = files.run(folder / aging_file)
        r = aging.check(books, aged, account, book=book)
        total = next(a for a in r["answers"] if a["kind"].startswith("total"))
        parties = [a for a in r["answers"] if a[book["who"]] is not None]
        return r, total, parties

    def test_the_receivables_total_ties_to_the_cent_and_no_customer_is_tied(self):
        r, total, parties = self.check(
            "xero-demo-us-ar-aging-summary-2026-12-31.xlsx", "Accounts Receivable", aging.RECEIVABLES
        )
        self.assertEqual((total["aging_minor"], total["ledger_minor"], total["difference_minor"]), (917263, 917263, 0))
        self.assertIn(f"The total {ONLY}.", total["why"])
        self.assertEqual(r["opening_from"], "ledger")
        self.assertNotIn("tied", {a["kind"] for a in parties})
        self.assertEqual(r["counts"]["unproved"], 4)

    def test_the_payables_total_ties_to_the_cent_and_no_vendor_is_tied(self):
        r, total, parties = self.check(
            "xero-demo-us-ap-aging-summary-2026-12-31.xlsx", "Accounts Payable", aging.PAYABLES
        )
        self.assertEqual(
            (total["aging_minor"], total["ledger_minor"], total["difference_minor"]), (1029184, -1029184, 0)
        )
        self.assertIn(f"The total {ONLY}.", total["why"])
        self.assertNotIn("tied", {a["kind"] for a in parties})
        self.assertEqual(r["counts"]["unproved"], 8)


if __name__ == "__main__":
    unittest.main()
