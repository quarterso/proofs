# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs anomalies`: ledger entries an auditor would ask about. Every name is made up."""

import contextlib
import io
import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_proofs_flux import line

from quarter import proofs
from quarter.nickel import anomalies


def kinds(result):
    return [a["kind"] for a in result["answers"]]


def entry(day, minor, eid, account="Contractors", other="Operating Checking", **kw):
    """Both sides of one transaction, as a general ledger lists them."""
    return [line(account, day, minor, eid, **kw), line(other, day, -minor, eid, **kw)]


class Duplicates(unittest.TestCase):
    def test_the_same_amount_to_the_same_account_within_the_window_is_one_answer(self):
        r = anomalies.check(entry("2026-11-03", 240000, "bl-1") + entry("2026-11-05", 240000, "bl-2"))
        dup = [a for a in r["answers"] if a["kind"] == "duplicate"]
        self.assertEqual(len(dup), 1)  # both sides of the pair, reported once
        self.assertEqual((dup[0]["entry"], dup[0]["other"]), ("books.csv entry bl-2", "books.csv entry bl-1"))
        self.assertEqual(dup[0]["account"], "Contractors, Operating Checking")
        self.assertIn("2 day(s) apart", dup[0]["why"])

    def test_outside_the_window_or_a_cent_apart_is_not_a_duplicate(self):
        far = entry("2026-11-03", 240000, "a") + entry("2026-11-10", 240000, "b")
        cent = entry("2026-11-03", 240000, "a") + entry("2026-11-04", 240001, "b")
        self.assertNotIn("duplicate", kinds(anomalies.check(far)))
        self.assertNotIn("duplicate", kinds(anomalies.check(cent)))
        self.assertIn("duplicate", kinds(anomalies.check(far, days=7)))

    def test_a_repeated_smaller_line_inside_larger_entries_is_found(self):
        # Two journal entries whose largest lines differ, each carrying the same 1,200.00 software line.
        je1 = [
            line("Payroll", "2026-11-10", 900000, "je-1"),
            line("Software", "2026-11-10", 120000, "je-1"),
            line("Cash", "2026-11-10", -1020000, "je-1"),
        ]
        je2 = [
            line("Rent", "2026-11-11", 350000, "je-2"),
            line("Software", "2026-11-11", 120000, "je-2"),
            line("Cash", "2026-11-11", -470000, "je-2"),
        ]
        dup = [a for a in anomalies.check(je1 + je2)["answers"] if a["kind"] == "duplicate"]
        self.assertEqual([(a["account"], a["amount_minor"]) for a in dup], [("Software", 120000)])

    def test_round_is_listed_last(self):
        r = anomalies.check(entry("2026-11-14", 1000000, "sat"), limit_major=Decimal(10100))
        self.assertEqual(kinds(r), ["under_limit", "weekend", "round"])

    def test_lines_of_one_entry_are_never_a_duplicate_of_each_other(self):
        split = [
            line("Rent", "2026-11-03", 50000, "je"),
            line("Rent", "2026-11-03", 50000, "je"),
            line("Cash", "2026-11-03", -100000, "je"),
        ]
        self.assertNotIn("duplicate", kinds(anomalies.check(split)))


class EntryPatterns(unittest.TestCase):
    def test_just_under_the_limit_is_flagged_and_at_or_well_under_it_is_not(self):
        r = anomalies.check(
            entry("2026-11-09", 495000, "a") + entry("2026-11-10", 500000, "b") + entry("2026-11-11", 480000, "c"),
            limit_major=Decimal(5000),
        )
        under = [a for a in r["answers"] if a["kind"] == "under_limit"]
        self.assertEqual([a["entry"] for a in under], ["books.csv entry a"])
        self.assertIn("50.00 USD under", under[0]["why"])
        self.assertNotIn("under_limit", kinds(anomalies.check(entry("2026-11-09", 495000, "a"))))  # no limit given

    def test_round_thousands_at_or_over_the_threshold(self):
        r = anomalies.check(
            entry("2026-11-10", 1000000, "big")
            + entry("2026-11-11", 50000, "small")
            + entry("2026-11-12", 1000050, "cents")
        )
        self.assertEqual([a["entry"] for a in r["answers"] if a["kind"] == "round"], ["books.csv entry big"])

    def test_weekend_dates_are_named(self):
        r = anomalies.check(entry("2026-11-14", 12000, "sat") + entry("2026-11-16", 12000, "mon"))
        wk = [a for a in r["answers"] if a["kind"] == "weekend"]
        self.assertEqual([a["entry"] for a in wk], ["books.csv entry sat"])
        self.assertIn("a Saturday", wk[0]["why"])


class RareAccounts(unittest.TestCase):
    def test_off_by_default_and_on_when_asked(self):
        ledger = entry("2026-11-10", 90000, "a", account="Consulting") + [
            line("Operating Checking", f"2026-11-{d:02d}", -1000, f"x{d}") for d in range(2, 8)
        ]
        self.assertNotIn("rare_account", kinds(anomalies.check(ledger)))
        r = anomalies.check(ledger, rare=1)
        rare = [a for a in r["answers"] if a["kind"] == "rare_account"]
        self.assertEqual([a["account"] for a in rare], ["Consulting"])

    def test_a_small_line_to_a_rare_account_is_not_flagged(self):
        r = anomalies.check(entry("2026-11-10", 1000, "a", account="Postage"), rare=1)
        self.assertNotIn("rare_account", kinds(r))


class Whole(unittest.TestCase):
    def test_a_clean_ledger_has_nothing_to_ask(self):
        r = anomalies.check(entry("2026-11-10", 12345, "a") + entry("2026-11-17", 54321, "b"))
        self.assertEqual(r["answers"], [])
        self.assertIn("nothing to ask about", anomalies.summary(r))

    def test_no_ledger_lines_is_refused(self):
        with self.assertRaises(ValueError):
            anomalies.check([])

    def test_bad_flags_are_refused_before_any_file_is_read(self):
        for flags in (["--limit", "lots"], ["--round", "-1"], ["--days", "-2"]):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = proofs.main(["anomalies", "missing.csv", *flags])
            self.assertEqual(code, 2, flags)


if __name__ == "__main__":
    unittest.main()
