# SPDX-License-Identifier: Apache-2.0
"""proofs close: every check that applies, and a check with a missing input is not run, never clear."""

import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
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
    def test_files_that_stop_before_the_month_never_make_it_ready(self):
        # Before: November's ledger, trial balance and bank statement made March 2027 "Ready to close".
        for month in ("2026-12", "2027-03", "2026-09"):
            p = pack(f("gl.csv", LEDGER), f("tb.csv", BALANCE), f("bank.csv", BANK), month=month)
            self.assertFalse(p["ready"], month)
            self.assertEqual({k: states(p)[k] for k in close.BLOCKING}, dict.fromkeys(close.BLOCKING, "not_run"))
            reasons = {c["check"]: c["reason"] for c in p["checks"]}
            self.assertIn("the closing trial balance stands at 2026-11-30, not at ", reasons["tie-out"])
            self.assertIn(
                f"the bank files have no line in {month} (they run 2026-10-06 to 2026-11-03)", reasons["feed"]
            )

    def test_a_trial_balance_dated_inside_the_month_is_not_its_closing_one(self):
        mid = [tb("Checking", 101200, 6, as_of="2026-11-10"), tb("Sales", -101200, 7, as_of="2026-11-10")]
        p = pack(f("gl.csv", LEDGER), f("tb.csv", mid), f("bank.csv", BANK))
        reason = {c["check"]: c["reason"] for c in p["checks"]}["tie-out"]
        self.assertEqual(states(p)["tie-out"], "not_run")
        self.assertIn("stands at 2026-11-10, not at 2026-11-30, the last day of 2026-11", reason)
        self.assertFalse(p["ready"])
        self.assertEqual(close._last_day("2026-02"), "2026-02-28")
        self.assertEqual(close._last_day("2028-02"), "2028-02-29")
        self.assertEqual(close._last_day("2026-12"), "2026-12-31")

    def test_a_bank_statement_for_another_month_leaves_books_bank_not_run(self):
        october = [i for i in BANK if i["record"]["occurred_at"].startswith("2026-10")]
        p = pack(f("gl.csv", LEDGER), f("tb.csv", BALANCE), f("bank.csv", october))
        self.assertEqual(
            (states(p)["tie-out"], states(p)["books-bank"], states(p)["feed"]), ("clear", "not_run", "not_run")
        )
        self.assertFalse(p["ready"])

    def test_a_clean_month_is_ready_and_every_check_is_clear(self):
        p = pack(f("gl.csv", LEDGER), f("tb.csv", BALANCE), f("bank.csv", BANK))
        self.assertEqual({k: states(p)[k] for k in close.LEDGER_CHECKS}, dict.fromkeys(close.LEDGER_CHECKS, "clear"))
        self.assertEqual((states(p)["payouts"], states(p)["gross-to-net"]), ("not_run", "not_run"))
        self.assertTrue(p["ready"])
        self.assertIn(" Ready to close, 2 advisory check(s) not run.", close.summary(p))
        self.assertEqual([c["blocking"] for c in p["checks"]], [True, True, True, False, False, False, False])
        self.assertEqual([c["to_review"] for c in p["checks"]], [0, 0, 0, 0, 0, None, None])

    def test_a_statement_that_stops_before_the_month_does_is_not_a_reconciled_month(self):
        # the bank file ends on the 3rd; a 700.00 payment is booked on the 25th, where no bank line was looked for
        late = [gl("Checking", "2026-11-25", -70000, "pay-9", 9), gl("Rent", "2026-11-25", 70000, "pay-9", 30)]
        balance = [tb("Checking", 31200, 6), tb("Sales", -101200, 7), tb("Rent", 70000, 8)]
        p = pack(f("gl.csv", LEDGER + late), f("tb.csv", balance), f("bank.csv", BANK))
        by = {c["check"]: c for c in p["checks"]}
        self.assertEqual(
            (by["tie-out"]["state"], by["books-bank"]["state"], by["feed"]["state"]), ("clear", "review", "review")
        )
        self.assertEqual((by["books-bank"]["to_review"], by["feed"]["to_review"]), (1, 1))
        self.assertFalse(p["ready"])
        self.assertIn("were not checked", by["books-bank"]["headline"])

    def test_a_books_line_of_another_month_outside_the_statement_does_not_hold_this_month_up(self):
        november_only = [item("TRANSFER", "2026-11-03", 51200, 3)]
        p = pack(f("gl.csv", LEDGER), f("tb.csv", BALANCE), f("bank.csv", november_only))
        self.assertEqual((states(p)["books-bank"], states(p)["feed"]), ("clear", "clear"))
        self.assertTrue(p["ready"])

    def test_an_undated_line_in_the_bank_account_is_never_a_clear_month(self):
        loose = [gl("Checking", "", -100, "x-1", 9), gl("Rent", "", 100, "x-1", 30)]
        p = pack(f("gl.csv", LEDGER + loose), f("tb.csv", BALANCE), f("bank.csv", BANK))
        self.assertEqual((states(p)["books-bank"], states(p)["feed"]), ("review", "review"))
        self.assertFalse(p["ready"])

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
            self.assertIn(f"- {check} (blocking): not run: {reason}", close.summary(p))
            self.assertNotIn(f"- {check} (blocking): clear", close.summary(p))
            self.assertIn("Not ready to close", close.summary(p))

    def test_advisory_answers_never_block_but_are_always_counted_in_the_headline(self):
        weekend = [gl("Checking", "2026-11-07", 9000, "sat", 9), gl("Sales", "2026-11-07", -9000, "sat", 22)]
        balance = [tb("Checking", 110200, 6), tb("Sales", -110200, 7)]
        bank = [*BANK, item("TRANSFER", "2026-11-09", 9000, 4)]
        p = pack(f("gl.csv", LEDGER + weekend), f("tb.csv", balance), f("bank.csv", bank))
        rows = {c["check"]: c for c in p["checks"]}
        self.assertEqual([rows[c]["state"] for c in close.BLOCKING], ["clear", "clear", "clear"])
        self.assertEqual((rows["anomalies"]["state"], rows["anomalies"]["blocking"]), ("review", False))
        self.assertTrue(p["ready"])
        self.assertGreaterEqual(p["advisory_to_review"], 1)
        head = close.summary(p).split("\n")[0]
        self.assertIn(f"Ready to close, {p['advisory_to_review']} advisory item(s) to look at and 2 advisory", head)
        self.assertNotIn("Ready to close.", head)

    def test_an_advisory_check_not_run_is_listed_with_its_reason_and_does_not_block(self):
        only_november = LEDGER[2:]
        balance = [tb("Checking", 51200, 6), tb("Sales", -51200, 7)]
        p = pack(f("gl.csv", only_november), f("tb.csv", balance), f("bank.csv", BANK[1:]))
        self.assertTrue(p["ready"])
        self.assertEqual(p["advisory_not_run"], 3)
        text = close.summary(p)
        self.assertIn("Ready to close, 3 advisory check(s) not run.", text)
        self.assertIn("- flux (advisory): not run: ", text)

    def test_a_blocking_check_not_run_is_never_ready_whatever_the_advisory_checks_say(self):
        p = pack(f("gl.csv", LEDGER), f("bank.csv", BANK))
        self.assertEqual(
            (states(p)["flux"], states(p)["anomalies"], states(p)["tie-out"]), ("clear", "clear", "not_run")
        )
        self.assertFalse(p["ready"])

    def test_no_ledger_means_nothing_runs(self):
        p = pack(f("tb.csv", BALANCE), f("bank.csv", BANK))
        self.assertEqual(set(states(p).values()), {"not_run"})
        self.assertEqual(
            {c["reason"] for c in p["checks"] if c["check"] in close.LEDGER_CHECKS},
            {"no general ledger export in the folder"},
        )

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


def payout(pid, line, file="payouts.csv"):
    return {
        "file": file,
        "kind": "stripe",
        "line": line,
        "record": {
            "type": "payout",
            "external_id": pid,
            "occurred_at": "2026-11-03",
            "amount_minor": 51200,
            "currency": "USD",
        },
    }


class Processor(unittest.TestCase):
    def test_the_processor_checks_are_advisory_and_say_why_they_did_not_run(self):
        base = (f("gl.csv", LEDGER), f("tb.csv", BALANCE), f("bank.csv", BANK))
        cases = (
            (
                base,
                "no processor payouts report in the folder",
                "no itemized payout reconciliation report in the folder",
            ),
            (
                (f("gl.csv", LEDGER), f("payouts.csv", [payout("po_1Example", 2)])),
                "no bank statement in the folder",
                None,
            ),
            (
                (*base, f("payouts.csv", [payout("ch_1NotAPayout", 2)])),
                "a payouts report holds a row whose id is not a payout id (po_...)",
                None,
            ),
        )
        for given, payouts_reason, gtn_reason in cases:
            p = pack(*given)
            rows = {c["check"]: c for c in p["checks"]}
            self.assertEqual(
                (rows["payouts"]["state"], rows["payouts"]["reason"], rows["payouts"]["blocking"]),
                ("not_run", payouts_reason, False),
            )
            self.assertEqual(rows["gross-to-net"]["state"], "not_run")
            if gtn_reason:
                self.assertEqual(rows["gross-to-net"]["reason"], gtn_reason)
            self.assertIn(f"- payouts (advisory): not run: {payouts_reason}", close.summary(p))
        self.assertTrue(pack(*base)["ready"])

    def test_a_payouts_report_is_logged_by_its_role(self):
        p = pack(f("gl.csv", LEDGER), f("payouts.csv", [payout("po_1Example", 2)]))
        self.assertEqual({x["file"]: x["role"] for x in p["files"]}, {"gl.csv": "ledger", "payouts.csv": "payouts"})


@unittest.skipUnless(os.environ.get("QUARTER_INGEST_BIN"), "set QUARTER_INGEST_BIN to run the real reader")
class RealFiles(unittest.TestCase):
    def test_payouts_and_gross_to_net_run_on_real_exports_and_never_block(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as tmp:
            month = Path(tmp) / "month"
            month.mkdir()
            for src in (root / "examples/proofs/exports").iterdir():
                shutil.copy(src, month / src.name)
            shutil.copy(root / "fixtures/processor/gross-to-net/payout-reconciliation.csv", month / "recon.csv")
            packs = []
            for n in ("one", "two"):
                out = Path(tmp) / n
                with contextlib.redirect_stdout(io.StringIO()):
                    code = proofs.main(["close", str(month), "--month", "2026-11", "--out", str(out)])
                self.assertEqual(code, 1)
                packs.append(
                    {p.relative_to(out).as_posix(): p.read_bytes() for p in sorted(out.rglob("*")) if p.is_file()}
                )
            self.assertEqual(packs[0], packs[1])
            index = json.loads(packs[0]["index.json"])
            rows = {c["check"]: c for c in index["checks"]}
            self.assertEqual((rows["payouts"]["state"], rows["payouts"]["to_review"]), ("review", 2))
            self.assertEqual(rows["gross-to-net"]["state"], "review")
            self.assertEqual(rows["tie-out"]["reason"], "no general ledger export in the folder")
            self.assertIn("payouts/answers.csv", packs[0])
            self.assertIn("gross-to-net/receipts.jsonl", packs[0])
            roles = {x["file"]: x["role"] for x in index["files"]}
            self.assertEqual(roles, {"bank.csv": "bank", "payouts.csv": "payouts", "recon.csv": "recon"})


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


SEAL_PACK = {
    "month": "2026-11",
    "ready": False,
    "counts": {"clear": 1, "review": 2, "not_run": 4},
    "files": [{"sha256": "b" * 64}, {"sha256": "a" * 64}, {"sha256": "b" * 64}],
}
SEAL_SUMS = b"1111  index.csv\n2222  index.json\n3333  tie-out/answers.csv\n"


class Seal(unittest.TestCase):
    def test_the_seal_names_sha256sums_by_hash_and_carries_the_verdict(self):
        sealed = close.seal(SEAL_PACK, SEAL_SUMS)
        self.assertEqual(sealed["sha256sums"], hashlib.sha256(SEAL_SUMS).hexdigest())
        self.assertEqual(
            {k: sealed[k] for k in ("format", "month", "ready", "counts", "files")},
            {
                "format": "quarter-proofs-close-seal/1",
                "month": "2026-11",
                "ready": False,
                "counts": {"clear": 1, "review": 2, "not_run": 4},
                "files": 3,
            },
        )
        self.assertEqual(sealed["inputs"], ["a" * 64, "b" * 64])  # each input once, in order

    def test_one_changed_byte_of_any_pack_file_changes_the_seal(self):
        changed = SEAL_SUMS.replace(b"3333", b"3334")
        self.assertNotEqual(
            close.seal(SEAL_PACK, changed)["sha256sums"], close.seal(SEAL_PACK, SEAL_SUMS)["sha256sums"]
        )

    def test_the_same_pack_gives_the_same_seal_bytes_and_the_seal_holds_no_time_host_or_path(self):
        once = json.dumps(close.seal(SEAL_PACK, SEAL_SUMS), sort_keys=True, separators=(",", ":"))
        files = list(reversed(SEAL_PACK["files"]))
        again = json.dumps(close.seal({**SEAL_PACK, "files": files}, SEAL_SUMS), sort_keys=True, separators=(",", ":"))
        self.assertEqual(once, again)
        self.assertEqual(
            sorted(close.seal(SEAL_PACK, SEAL_SUMS)),
            ["counts", "files", "format", "inputs", "month", "ready", "sha256sums"],
        )

    def test_the_verdict_is_in_the_seal_so_a_signature_covers_it(self):
        ready = close.seal({**SEAL_PACK, "ready": True}, SEAL_SUMS)
        self.assertNotEqual(ready, close.seal(SEAL_PACK, SEAL_SUMS))
        self.assertTrue(ready["ready"])


def whole_pack(**change):
    """A small pack as it sits on disk: files by path, with its SHA256SUMS and seal. `change` edits the index."""
    checks = [
        {"check": "tie-out", "blocking": True, "state": "clear"},
        {"check": "books-bank", "blocking": True, "state": "review"},
        {"check": "feed", "blocking": True, "state": "clear"},
        {"check": "flux", "blocking": False, "state": "not_run"},
    ]
    index = {
        "month": "2026-11",
        "ready": False,
        "counts": {"clear": 2, "review": 1, "not_run": 1},
        "files": [{"sha256": "a" * 64}],
        "checks": checks,
        **change,
    }
    files = {"index.json": json.dumps(index).encode(), "summary.txt": b"summary\n", "tie-out/answers.csv": b"k,v\n"}
    sums = "".join(f"{hashlib.sha256(files[n]).hexdigest()}  {n}\n" for n in sorted(files)).encode()
    sealed = close.seal(index, sums)
    files["SHA256SUMS"], files["seal.json"] = sums, json.dumps(sealed).encode()
    return files, sums, sealed


class VerifyPack(unittest.TestCase):
    def test_a_pack_as_written_is_whole(self):
        files, sums, sealed = whole_pack()
        self.assertEqual(close.verify(files, sums, sealed), [])

    def test_a_changed_a_missing_and_an_added_file_are_each_named(self):
        files, sums, sealed = whole_pack()
        files["tie-out/answers.csv"] += b"x"
        del files["summary.txt"]
        files["feed/note.txt"] = b"slipped in"
        self.assertEqual(
            close.verify(files, sums, sealed),
            [
                "summary.txt: listed in SHA256SUMS and missing from the pack",
                "tie-out/answers.csv: changed since the pack was made",
                "feed/note.txt: in the pack folder and not listed in SHA256SUMS",
            ],
        )

    def test_a_seal_with_the_right_hash_and_a_flipped_verdict_is_caught(self):
        files, sums, sealed = whole_pack()
        for change in ({"ready": True}, {"month": "2026-12"}, {"counts": {"clear": 2, "review": 0, "not_run": 0}}):
            got = close.verify(files, sums, {**sealed, **change})
            self.assertEqual(got, ["seal.json states another month, verdict or count than index.json"], change)
        self.assertEqual(
            close.verify(files, sums, {**sealed, "inputs": ["b" * 64]}),
            ["seal.json lists other input files than index.json"],
        )

    def test_a_rewritten_sha256sums_no_longer_matches_the_seal(self):
        files, _, sealed = whole_pack()
        files["tie-out/answers.csv"] = b"k,v\nforged,1\n"
        forged = "".join(
            f"{hashlib.sha256(files[n]).hexdigest()}  {n}\n" for n in sorted(files) if n not in close.OUTSIDE_SUMS
        ).encode()
        self.assertEqual(
            close.verify(files, forged, sealed), ["seal.json names another SHA256SUMS than the one in the pack"]
        )

    def test_no_seal_no_sums_and_a_seal_of_another_kind(self):
        files, sums, sealed = whole_pack()
        self.assertEqual(close.verify(files, None, sealed), ["no SHA256SUMS: this is not a close pack"])
        self.assertEqual(
            close.verify(files, sums, None), ["no seal.json: the pack was made before seals, or its seal was removed"]
        )
        self.assertEqual(close.verify(files, sums, {"format": "other"}), ["seal.json is not a close pack seal"])
        self.assertEqual(close.verify(files, sums, []), ["seal.json is not a close pack seal"])

    def test_a_sums_file_that_lists_itself_a_path_outside_or_a_line_twice_is_refused(self):
        files, sums, sealed = whole_pack()
        line = sums.splitlines(keepends=True)[0]
        digest = line.split(b"  ")[0]
        for extra, said in (
            (digest + b"  seal.json\n", "names a path a pack never holds"),
            (digest + b"  ../outside.csv\n", "names a path a pack never holds"),
            (digest + b"  /etc/hosts\n", "names a path a pack never holds"),
            (line, "is not one hash and one new file name"),
            (b"nothash  x.csv\n", "is not one hash and one new file name"),
        ):
            got = close.verify(files, sums + extra, sealed)
            self.assertTrue(any(said in p for p in got), (extra, got))

    def test_the_command_reads_a_real_pack_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            files, _, _ = whole_pack()
            for name, data in files.items():
                path = Path(tmp) / "pack" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(proofs.main(["verify-pack", str(Path(tmp) / "pack")]), 0)
            self.assertIn("whole", out.getvalue())
            (Path(tmp) / "pack" / "summary.txt").write_bytes(b"edited\n")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(proofs.main(["verify-pack", str(Path(tmp) / "pack")]), 1)
            self.assertIn("summary.txt: changed since the pack was made", out.getvalue())
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(proofs.main(["verify-pack", str(Path(tmp) / "nowhere")]), 2)


class IndexAgreesWithItself(unittest.TestCase):
    """A forger who rewrites index.json, SHA256SUMS and the seal together still has to write an index that adds up."""

    def problems(self, **change):
        files, sums, sealed = whole_pack(**change)
        return close.verify(files, sums, sealed)

    def checks(self, **edits):
        rows = json.loads(whole_pack()[0]["index.json"])["checks"]
        return [{**r, **edits.get(r["check"], {})} for r in rows]

    def test_a_blocking_check_marked_advisory_fails(self):
        got = self.problems(checks=self.checks(**{"books-bank": {"blocking": False}}))
        self.assertEqual(got, ["index.json marks books-bank as not blocking; it always blocks"])

    def test_ready_with_a_blocking_check_not_run_fails(self):
        got = self.problems(
            ready=True,
            checks=self.checks(feed={"state": "not_run"}),
            counts={"clear": 1, "review": 1, "not_run": 2},
        )
        self.assertEqual(got, ["index.json's verdict is not what its blocking checks add up to"])

    def test_a_blocking_check_missing_or_listed_twice_fails(self):
        rows = self.checks()
        gone = [r for r in rows if r["check"] != "tie-out"]
        got = self.problems(checks=gone, counts={"clear": 1, "review": 1, "not_run": 1})
        self.assertEqual(got, ["index.json holds the blocking check tie-out 0 time(s), not once"])
        twice = [*rows, rows[0]]
        got = self.problems(checks=twice, counts={"clear": 3, "review": 1, "not_run": 1})
        self.assertEqual(got, ["index.json holds the blocking check tie-out 2 time(s), not once"])

    def test_counts_that_do_not_add_up_fail(self):
        got = self.problems(counts={"clear": 3, "review": 0, "not_run": 1})
        self.assertEqual(got, ["index.json's counts are not what its checks add up to"])

    def test_a_ready_month_whose_checks_are_all_clear_is_whole(self):
        clear = self.checks(**{"books-bank": {"state": "clear"}})
        self.assertEqual(self.problems(ready=True, checks=clear, counts={"clear": 3, "review": 0, "not_run": 1}), [])

    def test_not_ready_while_every_blocking_check_is_clear_also_fails(self):
        clear = self.checks(**{"books-bank": {"state": "clear"}})
        got = self.problems(ready=False, checks=clear, counts={"clear": 3, "review": 0, "not_run": 1})
        self.assertEqual(got, ["index.json's verdict is not what its blocking checks add up to"])

    def test_an_index_with_no_checks_or_not_listed_in_sha256sums_fails(self):
        self.assertEqual(self.problems(checks="none"), ["index.json holds no list of checks"])
        files, sums, _ = whole_pack()
        unlisted = b"".join(ln for ln in sums.splitlines(keepends=True) if not ln.endswith(b"  index.json\n"))
        sealed = close.seal(json.loads(files["index.json"]), unlisted)
        got = close.verify(files, unlisted, sealed)
        self.assertIn("index.json is not listed in SHA256SUMS, so nothing holds the verdict in place", got)


if __name__ == "__main__":
    unittest.main()
