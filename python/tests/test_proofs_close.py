# SPDX-License-Identifier: Apache-2.0
"""proofs close: every check that applies, and a check with a missing input is not run, never clear."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_proofs_recurring import item
from test_proofs_tie_out import gl, tb

from quarter import files, proofs
from quarter.nickel import close

ACCOUNT = "Checking"
# October and November sales, each booked and banked on a weekday, so every check has what it needs.
LEDGER = [
    gl("Checking", "2026-10-06", 50000, "dep-1", 7),
    gl("Sales", "2026-10-06", -50000, "dep-1", 20),
    gl("Checking", "2026-11-03", 51200, "dep-2", 8),
    gl("Sales", "2026-11-03", -51200, "dep-2", 21),
]
BALANCE = [tb("Checking", 101200, 6), tb("Sales", -101200, 7)]
BANK = [item("TRANSFER", "2026-10-06", 50000, 2), item("TRANSFER", "2026-11-03", 51200, 3)]


def records(items):
    return [files.to_record(i) for i in items]


def pack(*given, month="2026-11", account=ACCOUNT):
    return close.run(list(given), month, account, records)


def f(name, items, why=None):
    return (name, "0" * 64, items, why)


def states(p):
    return {c["check"]: c["state"] for c in p["checks"]}


class Pack(unittest.TestCase):
    def test_a_clean_month_is_ready_and_every_check_is_clear(self):
        p = pack(f("gl.csv", LEDGER), f("tb.csv", BALANCE), f("bank.csv", BANK))
        self.assertEqual(states(p), dict.fromkeys(close.CHECKS, "clear"))
        self.assertTrue(p["ready"])
        self.assertIn("Ready to close.", close.summary(p))
        self.assertEqual([c["to_review"] for c in p["checks"]], [0, 0, 0, 0, 0])

    def test_a_check_with_a_missing_input_is_not_run_and_the_month_is_not_ready(self):
        cases = (
            ((f("gl.csv", LEDGER), f("bank.csv", BANK)), "tie-out", "no trial balance in the folder"),
            ((f("gl.csv", LEDGER), f("tb.csv", BALANCE)), "books-bank", "no bank statement in the folder"),
            ((f("gl.csv", LEDGER), f("tb.csv", BALANCE)), "feed", "no bank statement in the folder"),
        )
        for given, check, reason in cases:
            p = pack(*given)
            row = next(c for c in p["checks"] if c["check"] == check)
            self.assertEqual(
                (row["state"], row["reason"], row["to_review"], row["answers"]), ("not_run", reason, None, None)
            )
            self.assertFalse(p["ready"])
            self.assertIn(f"- {check}: not run: {reason}", close.summary(p))
            self.assertNotIn(f"- {check}: clear", close.summary(p))

    def test_no_ledger_means_nothing_runs(self):
        p = pack(f("tb.csv", BALANCE), f("bank.csv", BANK))
        self.assertEqual(set(states(p).values()), {"not_run"})
        self.assertEqual({c["reason"] for c in p["checks"]}, {"no general ledger export in the folder"})

    def test_the_bank_checks_need_the_account_named_and_known(self):
        both = (f("gl.csv", LEDGER), f("tb.csv", BALANCE), f("bank.csv", BANK))
        for account, reason in (
            (None, "name the bank account with --account"),
            ("Cash", "the ledger has no account of that name"),
        ):
            p = pack(*both, account=account)
            self.assertEqual(
                (states(p)["books-bank"], states(p)["feed"], states(p)["tie-out"]), ("not_run", "not_run", "clear")
            )
            self.assertEqual(p["checks"][1]["reason"], reason)

    def test_a_job_that_refuses_its_input_is_not_run_with_the_jobs_reason(self):
        p = pack(f("gl.csv", LEDGER[2:]), f("tb.csv", [tb("Checking", 51200, 6), tb("Sales", -51200, 7)]))
        flux = p["checks"][3]
        self.assertEqual(flux["state"], "not_run")
        self.assertIn("2026-10", flux["reason"])
        p = pack(f("gl.csv", LEDGER), f("tb.csv", BALANCE), month="2026-12")
        self.assertEqual(p["checks"][4]["reason"], "the ledger has no line in 2026-12")

    def test_findings_make_a_check_review_with_its_count(self):
        off = [tb("Checking", 101200, 6), tb("Sales", -101571, 7), tb("Suspense", 371, 8)]
        p = pack(f("gl.csv", LEDGER), f("tb.csv", off), f("bank.csv", [*BANK, item("FEE", "2026-11-20", -1200, 4)]))
        rows = {c["check"]: c for c in p["checks"]}
        self.assertEqual((rows["tie-out"]["state"], rows["tie-out"]["to_review"]), ("review", 2))
        self.assertEqual((rows["books-bank"]["state"], rows["books-bank"]["to_review"]), ("review", 1))
        self.assertEqual(rows["tie-out"]["answers"], "tie-out/answers.csv")
        self.assertFalse(p["ready"])

    def test_an_opening_and_a_closing_trial_balance_are_told_apart_by_their_days(self):
        opening = [
            tb("Checking", 50000, 6, as_of="2026-10-31", file="a.csv"),
            tb("Sales", -50000, 7, as_of="2026-10-31", file="a.csv"),
        ]
        p = pack(f("gl.csv", LEDGER), f("z-open.csv", opening), f("tb.csv", BALANCE))
        self.assertEqual(states(p)["tie-out"], "clear")
        self.assertEqual(p["checks"][0]["result"]["opening"], "2026-10-31")
        three = pack(f("gl.csv", LEDGER), f("a.csv", opening), f("b.csv", BALANCE), f("c.csv", BALANCE))
        self.assertEqual(states(three)["tie-out"], "not_run")

    def test_every_file_is_in_the_log_with_its_role_and_a_file_no_check_uses_says_why(self):
        nacha = [item("VENDOR", "2026-11-05", -900, 2, file="pay.ach", kind="bank-file", ctype="bill_payment")]
        p = pack(
            f("gl.csv", LEDGER),
            f("tb.csv", BALANCE),
            f("bank.csv", BANK),
            f("notes.txt", None, "not a file Quarter reads"),
            f("pay.ach", nacha),
        )
        roles = {x["file"]: x["role"] for x in p["files"]}
        self.assertEqual(
            roles,
            {
                "gl.csv": "ledger",
                "tb.csv": "trial_balance",
                "bank.csv": "bank",
                "notes.txt": "unused",
                "pay.ach": "unused",
            },
        )
        whys = {x["file"]: x.get("why") for x in p["files"] if x["role"] == "unused"}
        self.assertEqual(whys["notes.txt"], "not a file Quarter reads")
        self.assertIn("- not used: pay.ach:", close.summary(p))
        self.assertTrue(p["ready"])

    def test_the_same_files_give_the_same_pack_in_any_order(self):
        given = [f("gl.csv", LEDGER), f("tb.csv", BALANCE), f("bank.csv", BANK)]
        dump = lambda p: json.dumps(p, sort_keys=True, default=str)
        self.assertEqual(dump(pack(*given)), dump(pack(*given[::-1])))


class Command(unittest.TestCase):
    def test_bad_arguments_are_refused_before_any_file_is_read(self):
        for args, said in (
            (["nowhere", "--month", "2026-13"], "YYYY-MM"),
            (["nowhere", "--month", "2026-11"], "not a folder"),
        ):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = proofs.main(["close", *args])
            self.assertEqual(code, 2, args)
            self.assertIn(said, err.getvalue())


if __name__ == "__main__":
    unittest.main()
