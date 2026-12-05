# SPDX-License-Identifier: Apache-2.0
"""`quarter proofs payouts` refuses a Stripe file whose rows are not payout ids (po_...).

Closes the gap where a charges export (ch_... ids) was read as payouts and every row came back
"missing" (false alerts). The whole file is refused, never part-answered, and the refusal names the
file, the first offending line, and what to download instead.
"""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stand_in import CONTRACT, StandIn, lines

from quarter import proofs


def row(pid, minor, day, line):
    return {
        "line": line,
        "kind": "stripe",
        "file": "payouts.csv",
        "record": {
            "type": "payout",
            "external_id": pid,
            "occurred_at": day,
            "amount_minor": minor,
            "currency": "USD",
            "status": "posted",
        },
    }


def credit(day, minor, line):
    return {
        "line": line,
        "kind": "csv",
        "file": "bank.csv",
        "record": {
            "type": "bank_line",
            "external_id": f"b{line}",
            "occurred_at": day,
            "amount_minor": minor,
            "currency": "USD",
            "counterparty": {"name": "PROCESSOR TRANSFER"},
        },
    }


ALL_PO = lines(
    CONTRACT,
    row("po_A", 174860, "2026-11-02", 2),
    row("po_B", 92015, "2026-11-03", 3),
)
ALL_CH = lines(
    CONTRACT,
    row("ch_A", 174860, "2026-11-02", 2),
    row("ch_B", 92015, "2026-11-03", 3),
)
MIXED = lines(
    CONTRACT,
    row("po_A", 174860, "2026-11-02", 2),
    row("ch_B", 92015, "2026-11-03", 3),
    row("txn_C", 31040, "2026-11-04", 4),
)
BANK = lines(CONTRACT, credit("2026-11-02", 174860, 2), credit("2026-11-03", 92015, 3))

EXACT = (
    "quarter: payouts.csv line 3: id 'ch_B' is not a payout id (po_...); "
    "this looks like a charges or balance export: download the Payouts report"
)


class PayoutIds(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        (self.dir / "payouts.csv").write_text("payouts report bytes")
        (self.dir / "bank.csv").write_text("bank statement bytes")

    def run_cli(self, payouts, bank=BANK):
        out, err = io.StringIO(), io.StringIO()
        with (
            StandIn(outputs={"payouts.csv": payouts, "bank.csv": bank}),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = proofs.main(["payouts", str(self.dir / "payouts.csv"), str(self.dir / "bank.csv")])
        return code, out.getvalue(), err.getvalue()

    def test_all_po_answers_normally(self):
        code, out, err = self.run_cli(ALL_PO)
        self.assertIn(code, (0, 1))  # a real answer, not a refusal
        self.assertEqual(err, "")
        self.assertIn("payouts against the bank", out)
        self.assertTrue((self.dir / "proofs" / "answers.csv").is_file())

    def test_all_charges_export_is_refused(self):
        code, out, err = self.run_cli(ALL_CH)
        self.assertEqual(code, 2)
        self.assertIn("payouts.csv", err)
        self.assertIn("line 2", err)  # first offending line
        self.assertIn("ch_A", err)
        self.assertIn("download the Payouts report", err)
        self.assertIn("charges or balance export", err)
        self.assertEqual(out, "")
        self.assertFalse((self.dir / "proofs").exists())

    def test_mixed_file_is_refused_as_a_whole_not_part_answered(self):
        code, out, err = self.run_cli(MIXED)
        self.assertEqual(code, 2)
        self.assertIn("line 3", err)  # names the first offending row (ch_B)
        self.assertIn("ch_B", err)
        # Never part-answers the po_ rows:
        self.assertEqual(out, "")
        self.assertNotIn("landed", out)
        self.assertFalse((self.dir / "proofs").exists())

    def test_exact_wording(self):
        _, _, err = self.run_cli(MIXED)
        self.assertEqual(err.strip(), EXACT)

    def test_blank_id_is_refused(self):
        blank = lines(
            CONTRACT,
            {
                **row("", 1000, "2026-11-02", 2),
                "record": dict(row("", 1000, "2026-11-02", 2)["record"], external_id=""),
            },
        )
        code, _, err = self.run_cli(blank)
        self.assertEqual(code, 2)
        self.assertIn("download the Payouts report", err)

    def test_payout_prefix_word_is_refused(self):
        # `payout_...` is not a payout id; only `po_...` is.
        notpo = lines(CONTRACT, row("payout_A", 1000, "2026-11-02", 2))
        code, _, err = self.run_cli(notpo)
        self.assertEqual(code, 2)
        self.assertIn("payout_A", err)
        self.assertIn("download the Payouts report", err)


if __name__ == "__main__":
    unittest.main()
