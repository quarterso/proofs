# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs ap`: a vendor paid twice, or paid into a new account, from bank payment files. Every name is made up."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stand_in import CONTRACT, StandIn, lines
from test_proofs_recurring import item

from quarter import files, proofs
from quarter.nickel import ap


def pay(vendor, day, minor, line, account="bafp_one", file="week-1.ach"):
    raw = item(vendor, day, minor, line, file=file, kind="bank-file", ctype="bill_payment")
    raw["record"]["counterparty"] = {"external_id": "ach_" + vendor.lower().replace(" ", ""), "name": vendor}
    if account:
        raw["record"]["refs"] = [{"external_id": account, "type": "account"}]
    return raw


def recs(*raws):
    return [files.to_record(r) for r in raws]


def kinds(result, kind):
    return [a for a in result["answers"] if a["kind"] == kind]


class Ap(unittest.TestCase):
    def test_a_new_account_after_earlier_payments_is_bank_changed(self):
        r = ap.check(
            recs(
                pay("Northpeak", "2026-11-06", 412500, 3),
                pay("Northpeak", "2026-11-13", 231000, 4, account="bafp_two", file="week-2.ach"),
            )
        )
        changed = kinds(r, "bank_changed")[0]
        self.assertEqual(
            (changed["account"], changed["lines"]), ("bafp_two", ["week-2.ach line 4", "week-1.ach line 3"])
        )

    def test_a_first_payment_is_never_a_change_and_no_fingerprint_is_never_a_change(self):
        r = ap.check(recs(pay("Quill", "2026-11-06", 100, 3), pay("Quill", "2026-11-13", 200, 4, account=None)))
        self.assertEqual(r["counts"], {"bank_changed": 0, "duplicate": 0, "paid": 2})

    def test_the_same_amount_again_within_the_window_is_a_duplicate(self):
        r = ap.check(
            recs(pay("Quill", "2026-11-06", 98000, 4), pay("Quill", "2026-11-13", 98000, 3, file="week-2.ach"))
        )
        self.assertEqual(kinds(r, "duplicate")[0]["lines"], ["week-2.ach line 3", "week-1.ach line 4"])
        later = ap.check(recs(pay("Quill", "2026-10-01", 98000, 4), pay("Quill", "2026-11-13", 98000, 3, file="b.ach")))
        self.assertEqual(later["counts"]["duplicate"], 0)

    def test_different_vendors_or_amounts_are_not_duplicates(self):
        r = ap.check(
            recs(
                pay("Quill", "2026-11-06", 98000, 3),
                pay("Iron", "2026-11-06", 98000, 4),
                pay("Quill", "2026-11-07", 98001, 5),
            )
        )
        self.assertEqual(r["counts"]["duplicate"], 0)

    def test_the_same_file_read_twice_counts_once(self):
        one = pay("Quill", "2026-11-06", 98000, 4)
        r = ap.check(recs(one, one))
        self.assertEqual(r["counts"], {"bank_changed": 0, "duplicate": 0, "paid": 1})

    def test_only_bill_payments_are_read(self):
        other = item("REFUND", "2026-11-06", 5000, 9, kind="bank-file", ctype="payment")
        self.assertEqual(ap.payments(recs(other)), [])


class Command(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        for name in ("week-1.ach", "week-2.ach", "bank.csv"):
            (self.dir / name).write_text(f"{name} bytes")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        canned = {
            "week-1.ach": lines(CONTRACT, pay("Northpeak", "2026-11-06", 412500, 3)),
            "week-2.ach": lines(
                CONTRACT, pay("Northpeak", "2026-11-13", 231000, 4, account="bafp_two", file="week-2.ach")
            ),
            "bank.csv": lines(CONTRACT, item("COFFEE", "2026-11-06", -500, 2)),
        }
        with StandIn(outputs=canned), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = proofs.main(["ap", *[str(a) for a in args]])
        return code, out.getvalue(), err.getvalue()

    def test_writes_answers_and_exits_1_on_a_bank_change(self):
        code, out, _ = self.run_cli(self.dir / "week-1.ach", self.dir / "week-2.ach", "--out", self.dir / "ans")
        self.assertEqual(code, 1, out)
        rows = [json.loads(x) for x in (self.dir / "ans/answers.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sorted(r["kind"] for r in rows), ["bank_changed", "paid"])
        self.assertIn("1 to a new account", out)

    def test_two_files_that_share_a_name_are_both_read(self):
        # oct/payments.ach and nov/payments.ach: before, the second file's lines were taken for the first's and dropped,
        # with the bank change in them.
        for month in ("oct", "nov"):
            (self.dir / month).mkdir()
            (self.dir / month / "payments.ach").write_text(f"{month} bytes")
        canned = {
            "oct/payments.ach": lines(CONTRACT, pay("Northpeak", "2026-10-06", 412500, 3, file="payments.ach")),
            "nov/payments.ach": lines(
                CONTRACT, pay("Northpeak", "2026-11-13", 231000, 3, account="bafp_two", file="payments.ach")
            ),
        }
        out = io.StringIO()
        with StandIn(outputs=canned), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = proofs.main(
                [
                    "ap",
                    str(self.dir / "oct/payments.ach"),
                    str(self.dir / "nov/payments.ach"),
                    "--out",
                    str(self.dir / "a"),
                ]
            )
        self.assertEqual(code, 1, out.getvalue())
        self.assertIn("2 payment(s), 6,435.00 USD in all: 1 to a new account", out.getvalue())
        self.assertIn(f"{self.dir / 'nov/payments.ach'} line 3", out.getvalue())

    def test_the_same_bytes_given_twice_are_read_once_and_said(self):
        code, out, _ = self.run_cli(self.dir / "week-1.ach", self.dir / "week-1.ach", "--out", self.dir / "ans")
        self.assertEqual(code, 0, out)
        self.assertIn("1 payment(s)", out)
        self.assertIn("read once: " + str(self.dir / "week-1.ach"), out)

    def test_a_file_with_no_vendor_payments_is_refused(self):
        code, _, err = self.run_cli(self.dir / "bank.csv")
        self.assertEqual(code, 2)
        self.assertIn("no vendor payments in it", err)


if __name__ == "__main__":
    unittest.main()
