# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs ap-aging`: a payables aging summary against the A/P control account. Every name is made up.

A/P is a credit account. The aging writes what is owed to each vendor in positive numbers, so a 1,200.00 bill is a
1,200.00 credit balance; a vendor's debit balance (a credit the vendor owes back) is negative in the aging, a debit in
the ledger, and stays on its own row."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stand_in import CONTRACT, StandIn, lines
from test_proofs_aging import booked

from quarter import proofs
from quarter.nickel import aging

AP = "Accounts Payable"
DAY = "2026-11-30"


def due(vendor, minor, line, parent=None, currency="USD", as_of=DAY):
    """One payable_aging_line, as Quarter Ingest writes it."""
    return {
        "file": "ap-aging.csv",
        "kind": "books",
        "line": line,
        "record": {
            "type": "payable_aging_line",
            "vendor": vendor,
            "parent": parent,
            "buckets": [{"label": "Current", "amount_minor": minor}],
            "total_minor": minor,
            "as_of": as_of,
            "currency": currency,
        },
    }


def bill(day, minor, party, line):
    """A ledger line on A/P: a bill is a credit (negative), a payment a debit (positive)."""
    return booked(day, minor, party, line, account=AP)


def run(books, aged, **kw):
    return aging.check(books, aged, AP, book=aging.PAYABLES, **kw)


def by(result):
    return {a["vendor"]: a for a in result["answers"] if a["vendor"] is not None}


def total(result, cur="USD"):
    return next(
        a for a in result["answers"] if a["vendor"] is None and a["kind"].startswith("total") and a["currency"] == cur
    )


class Payables(unittest.TestCase):
    def test_bills_owed_tie_as_a_credit_balance(self):
        books = [bill("2026-11-02", -120000, "Corner Lumber", 5), bill("2026-11-10", -30000, "Delta Power", 6)]
        r = run(books, [due("Corner Lumber", 120000, 7), due("Delta Power", 30000, 8)])
        self.assertEqual(r["format"], "quarter-proofs-ap-aging/1")
        self.assertEqual({k: a["kind"] for k, a in by(r).items()}, {"Corner Lumber": "tied", "Delta Power": "tied"})
        t = total(r)
        self.assertEqual(
            (t["kind"], t["ledger_minor"], t["ledger_side"], t["aging_minor"]),
            ("total_tied", -150000, "credit", 150000),
        )

    def test_a_vendor_debit_balance_stays_on_its_own_row(self):
        # Birch Supply owes us 50.00 back: -50.00 in the aging, a 50.00 debit in the ledger. It never offsets Corner.
        books = [bill("2026-11-02", -120000, "Corner Lumber", 5), bill("2026-11-04", 5000, "Birch Supply", 6)]
        r = run(books, [due("Corner Lumber", 120000, 7), due("Birch Supply", -5000, 8)])
        birch = by(r)["Birch Supply"]
        self.assertEqual(
            (birch["kind"], birch["aging_minor"], birch["ledger_minor"], birch["ledger_side"]),
            ("tied", -5000, 5000, "debit"),
        )
        self.assertEqual(total(r)["kind"], "total_tied")

    def test_a_debit_balance_netted_into_another_vendor_never_ties(self):
        # The aging nets Birch's 50.00 into Corner (1,150.00) and leaves Birch out: equal totals, two answers that differ.
        books = [bill("2026-11-02", -120000, "Corner Lumber", 5), bill("2026-11-04", 5000, "Birch Supply", 6)]
        r = run(books, [due("Corner Lumber", 115000, 7)])
        self.assertEqual(by(r)["Corner Lumber"]["kind"], "differs")
        self.assertEqual(by(r)["Birch Supply"]["kind"], "ledger_only")
        self.assertEqual(total(r)["kind"], "total_offset")

    def test_a_debit_balance_against_an_aging_of_money_owed_is_on_the_wrong_side(self):
        r = run([bill("2026-11-02", 120000, "Corner Lumber", 5)], [due("Corner Lumber", 120000, 7)])
        t = total(r)
        self.assertEqual(t["kind"], "total_wrong_side")
        self.assertIn("A/P is a credit account", t["why"])

    def test_the_words_name_vendors(self):
        r = run([bill("2026-11-02", -120000, "Corner Lumber", 5)], [due("Alder Studio", 120000, 7)])
        self.assertEqual(by(r)["Alder Studio"]["kind"], "aging_only")
        self.assertIn("no ledger line on Accounts Payable names this vendor", by(r)["Alder Studio"]["why"])
        self.assertIn("Vendors: 0 tie", aging.summary(r))
        self.assertNotIn("customer", aging.summary(r))

    def test_a_receivables_aging_is_refused(self):
        receivable = due("Corner Lumber", 120000, 7)
        receivable["record"]["type"] = "aging_line"
        with self.assertRaisesRegex(ValueError, "not a payables aging summary"):
            run([bill("2026-11-02", -120000, "Corner Lumber", 5)], [receivable])


class Command(unittest.TestCase):
    def test_the_command_writes_a_vendor_table(self):
        books = lines(CONTRACT, bill("2026-11-02", -120000, "Corner Lumber", 5))
        aged = lines(CONTRACT, due("Corner Lumber", 120000, 7))
        with tempfile.TemporaryDirectory() as tmp, StandIn(outputs={"gl.csv": books, "ap.csv": aged}):
            folder = Path(tmp)
            for n in ("gl.csv", "ap.csv"):
                (folder / n).write_text("x\n")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = proofs.main(
                    ["ap-aging", str(folder / "gl.csv"), "--aging", str(folder / "ap.csv"), "--account", AP, "--json"]
                )
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out.getvalue())["book"], "vendor")
            head = (folder / "ap-aging" / "answers.csv").read_text().splitlines()[0]
        self.assertTrue(head.startswith("kind,vendor,currency"), head)


if __name__ == "__main__":
    unittest.main()
