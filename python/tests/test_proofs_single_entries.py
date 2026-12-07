# SPDX-License-Identifier: Apache-2.0
"""Lines Quarter Ingest marks entry_basis "single": a real line whose partner is unknown, never a complete entry.

Xero's Account Transactions report has no transaction id, so Quarter Ingest pairs two rows into one entry only when
they pair exactly; every other row is its own entry, marked "single". No job may read such a line as a whole entry:
anomalies never makes it half of a duplicate, 1099 never reads it as a payment, and flux cites it as partner unknown.
Every name and amount is made up.
"""

import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_proofs_1099 import pay
from test_proofs_anomalies import entry
from test_proofs_flux import line

from quarter.nickel import anomalies, flux, vendors


def single(item):
    item["record"]["entry_basis"] = "single"
    return item


def half(day, minor, eid, account="Contractors"):
    """One row of a transaction whose other rows Quarter Ingest could not pair."""
    return single(line(account, day, minor, eid))


class Anomalies(unittest.TestCase):
    def test_two_single_lines_of_one_amount_are_never_a_duplicate(self):
        r = anomalies.check([half("2026-11-03", 240000, "row-9"), half("2026-11-04", 240000, "row-12")])
        self.assertNotIn("duplicate", [a["kind"] for a in r["answers"]])
        self.assertEqual(r["single_lines"], 2)
        self.assertIn(
            "2 line(s) have no known partner (entry_basis single): not compared as duplicates", anomalies.summary(r)
        )

    def test_a_single_line_is_not_half_of_a_duplicate_with_a_whole_entry(self):
        r = anomalies.check(entry("2026-11-03", 240000, "bl-1") + [half("2026-11-04", 240000, "row-12")])
        self.assertNotIn("duplicate", [a["kind"] for a in r["answers"]])

    def test_whole_entries_still_pair_as_duplicates(self):
        r = anomalies.check(entry("2026-11-03", 240000, "bl-1") + entry("2026-11-04", 240000, "bl-2"))
        self.assertIn("duplicate", [a["kind"] for a in r["answers"]])
        self.assertEqual(r["single_lines"], 0)

    def test_a_single_line_is_judged_alone_and_says_so(self):
        # 2026-11-07 is a Saturday, and 5,000.00 is whole thousands.
        r = anomalies.check([half("2026-11-07", 500000, "row-4")])
        got = {a["kind"]: a for a in r["answers"]}
        self.assertEqual(set(got), {"weekend", "round"})
        for a in got.values():
            self.assertEqual(a["entry"], "books.csv entry row-4 (partner unknown)")
            self.assertTrue(a["why"].endswith("(one line; the rest of its entry is unknown)"), a["why"])


class Payments1099(unittest.TestCase):
    def test_a_single_line_of_a_paying_type_is_never_a_payment(self):
        items = pay("2026-03-01", 70000, "e-1", "Alder Design")
        items[0] = single(items[0])  # the debit, its partner unknown: half an entry at most
        items = items[:1] + pay("2026-04-01", 10000, "e-2", "Birch Supply")
        r = vendors.check(items, "2026", Decimal(600))
        self.assertNotIn("Alder Design", {a["vendor"] for a in r["answers"]})
        self.assertEqual(r["single_lines"], ["books.csv:10"])
        self.assertIn(
            "1 line(s) have no known partner (entry_basis single), so none is read as a payment", vendors.summary(r)
        )

    def test_whole_payments_are_counted_as_before(self):
        r = vendors.check(pay("2026-03-01", 70000, "e-1", "Alder Design"), "2026", Decimal(600))
        self.assertEqual([(a["vendor"], a["paid_minor"]) for a in r["answers"]], [("Alder Design", 70000)])
        self.assertEqual(r["single_lines"], [])


class Flux(unittest.TestCase):
    def test_a_single_line_counts_in_its_account_and_is_cited_as_partner_unknown(self):
        items = [line("Rent", "2026-10-01", 350000, "pair-1-2"), half("2026-11-01", 420000, "row-7", "Rent")]
        r = flux.check(items, "2026-11")
        rent = next(a for a in r["answers"] if a["account"] == "Rent")
        self.assertEqual(rent["amount_minor"], 420000)
        self.assertEqual(rent["lines"], ["books.csv entry row-7 (partner unknown)"])
        self.assertIn("books.csv entry row-7 (partner unknown)", rent["why"])


if __name__ == "__main__":
    unittest.main()
