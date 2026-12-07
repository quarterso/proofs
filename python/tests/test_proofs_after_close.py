# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs after-close`: what moved in a closed month after close. Every name and amount is made up."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_proofs_tie_out import tb

from quarter import proofs
from quarter.nickel import after_close


def kinds(result):
    return [(a["kind"], a["account"], a["change_minor"]) for a in result["answers"]]


CLOSED = [tb("Checking", 842000, 6, file="closed.csv"), tb("Office", 31000, 7, file="closed.csv")]
CLOSED += [tb("Rent or Lease", 200000, 8, file="closed.csv"), tb("Sales", -1073000, 9, file="closed.csv")]
LATER = [tb("Checking", 827000, 6, file="later.csv"), tb("Office", 43500, 7, file="later.csv")]
LATER += [tb("Rent", 200000, 8, file="later.csv"), tb("Bank Fees", 2500, 9, file="later.csv")]
LATER += [tb("Sales", -1073000, 10, file="later.csv")]


class AfterClose(unittest.TestCase):
    def test_each_kind_with_both_lines_and_the_change(self):
        r = after_close.check(CLOSED, LATER)
        self.assertEqual(
            kinds(r),
            [
                ("changed", "Checking", -15000),
                ("changed", "Office", 12500),
                ("new", "Rent", 200000),
                ("new", "Bank Fees", 2500),
                ("gone", "Rent or Lease", -200000),
                ("same", "Sales", 0),
            ],
        )
        a = r["answers"][0]
        self.assertEqual((a["closed_line"], a["now_line"]), ("closed.csv line 6", "later.csv line 6"))
        self.assertEqual((a["closed_minor"], a["now_minor"]), (842000, 827000))
        self.assertIn("Checking was 8,420.00 USD debit when closed and is 8,270.00 USD debit now", a["why"])
        self.assertIn("now: a net change of 150.00 USD credit since close.", a["why"])
        self.assertEqual(r["answers"][4]["now_line"], "")
        self.assertIn("renamed, merged, or its lines moved", r["answers"][4]["why"])
        self.assertEqual(r["counts"], {"changed": 2, "new": 2, "gone": 1, "same": 1})
        text = after_close.summary(r)
        self.assertTrue(
            text.startswith(
                "After close, trial balance at 2026-11-30: 5 account(s) moved (2 changed, 2 new, 1 gone), 1 the same."
            )
        )
        self.assertIn("- gone: Rent or Lease was 2,000.00 USD debit when closed", text)
        self.assertIn("(closed.csv line 8)", text)
        self.assertIn(after_close.SAME_BASIS, text.splitlines())

    def test_nothing_moved_is_said(self):
        later = [dict(i, file="later.csv") for i in CLOSED]
        r = after_close.check(CLOSED, later)
        self.assertEqual(r["counts"], {"changed": 0, "new": 0, "gone": 0, "same": 4})
        self.assertEqual(
            after_close.summary(r).splitlines()[0],
            "After close, trial balance at 2026-11-30: no account moved. All 4 stand as they were closed.",
        )
        self.assertNotIn(after_close.SAME_BASIS, after_close.summary(r))

    def test_an_account_at_zero_on_one_side_and_absent_on_the_other_is_the_same(self):
        r = after_close.check(CLOSED + [tb("Ask My Accountant", 0, 10)], LATER)
        self.assertIn(("same", "Ask My Accountant", 0), kinds(r))

    def test_an_account_emptied_after_close_is_changed_not_gone(self):
        r = after_close.check(CLOSED, [*LATER, tb("Rent or Lease", 0, 11)])
        self.assertIn(("changed", "Rent or Lease", -200000), kinds(r))

    def test_trial_balances_at_different_days_are_refused(self):
        later = [tb("Checking", 1, 2, as_of="2026-12-31")]
        with self.assertRaises(ValueError) as caught:
            after_close.check(CLOSED, later)
        self.assertIn("different days (2026-11-30 and 2026-12-31)", str(caught.exception))

    def test_an_out_of_balance_trial_balance_is_said(self):
        later = [dict(i, record=dict(i["record"], out_of_balance_minor=500)) for i in LATER]
        r = after_close.check(CLOSED, later)
        self.assertIn("The later trial balance's debits exceed its credits by 5.00 USD.", r["said"])


class Command(unittest.TestCase):
    def run_cli(self, files, *args):
        out, err = io.StringIO(), io.StringIO()
        folder = Path(tempfile.mkdtemp()) / "out"
        tb_read = mock.patch.object(proofs, "_trial_balance", lambda path: files[path.name])
        to_folder = mock.patch.object(proofs, "_folder", lambda *x: folder)
        with tb_read, to_folder, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = proofs.main(["after-close", *args])
        return code, out.getvalue(), err.getvalue(), folder

    def test_moved_exits_1_and_writes_every_account(self):
        files = {"closed.csv": (CLOSED, "a" * 64), "later.csv": (LATER, "b" * 64)}
        code, out, _, folder = self.run_cli(files, "closed.csv", "later.csv", "--json")
        self.assertEqual(code, 1)
        r = json.loads(out)
        self.assertEqual(r["inputs"], {"files_sha256": ["a" * 64, "b" * 64]})
        rows = (folder / "answers.csv").read_text().splitlines()
        self.assertEqual(rows[0], ",".join(after_close.COLUMNS))
        self.assertEqual(len(rows), 7)
        self.assertEqual(len((folder / "answers.jsonl").read_text().splitlines()), 6)

    def test_nothing_moved_exits_0(self):
        later = [dict(i, file="later.csv") for i in CLOSED]
        files = {"closed.csv": (CLOSED, "a" * 64), "later.csv": (later, "b" * 64)}
        code, out, _, _ = self.run_cli(files, "closed.csv", "later.csv")
        self.assertEqual(code, 0)
        self.assertIn("no account moved", out)

    def test_the_same_file_twice_is_refused(self):
        files = {"closed.csv": (CLOSED, "a" * 64), "copy.csv": (CLOSED, "a" * 64)}
        code, _, err, _ = self.run_cli(files, "closed.csv", "copy.csv")
        self.assertEqual(code, 2)
        self.assertIn("the same export", err)

    def test_different_days_are_refused_with_exit_2(self):
        files = {"closed.csv": (CLOSED, "a" * 64), "dec.csv": ([tb("Checking", 1, 2, as_of="2026-12-31")], "c" * 64)}
        code, _, err, _ = self.run_cli(files, "closed.csv", "dec.csv")
        self.assertEqual(code, 2)
        self.assertIn("different days", err)

    def test_one_file_is_a_usage_error(self):
        code, _, _, _ = self.run_cli({}, "closed.csv")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
