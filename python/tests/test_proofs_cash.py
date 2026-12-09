# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs cash`: the five hand-made scenarios in tests/fixtures/cash, read against their answer keys.

Written from the spec and the answer keys only. The keys come from fixtures/cash/make.py (plain sums, checked by hand in
the fixtures README); nothing here generates a key from Proofs.

Week 1: every fixture input reads in the pinned Quarter Ingest (QUARTER_INGEST_BIN) with 0 refusals. Skipped when it is unset.
Week 2: `cash` on each scenario equals its answer-key.csv (amounts in integer minor units, never float).

Known gap (decided): Ingest 0.3.8 does not read OFX statement balances (LEDGERBAL). The s4 and s5 OFX roll-forward rows
therefore cannot match their keys today. They are pinned as strict failures, not skipped and not marked expectedFailure:
each must differ from the key, be `not proved`, and say "statement balance not read". When Ingest exposes the balances
these tests FAIL on purpose, so someone flips the assertions and the keys take over.
"""

import contextlib
import csv
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quarter import files, proofs

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "cash"
ACCOUNT = "Operating Checking"
GAP_REASON = "Ingest does not read OFX statement balances yet"
NOTICE = "Prepared from files supplied by the seller. Not confirmed with the bank."
BANNED = re.compile(r"\b(proves|seal|verified|QoE|audit|assurance|safe|fraud|observability)\b", re.IGNORECASE)
EM_DASH = "—"
COLUMNS = ["period", "measure", "first", "second", "difference", "note", "state"]
HAVE_INGEST = bool(os.environ.get("QUARTER_INGEST_BIN"))


def minor(text):
    """'1234.56' to 123456, '-58.60' to -5860, '' to None. Decimal only, no float."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        text = str(text)
    text = text.strip()
    if text == "":
        return None
    return int((Decimal(text) * 100).to_integral_exact())


def normalise(row):
    out = {c: row.get(c) for c in COLUMNS}
    for c in ("first", "second", "difference"):
        out[c] = minor(out[c])
    for c in ("period", "measure", "note", "state"):
        out[c] = "" if out[c] is None else str(out[c])
    return out


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == COLUMNS, reader.fieldnames
        return [normalise(r) for r in reader]


def scenario_args(name, to=None):
    """The README's arguments for each scenario, with absolute paths. Returns (argv, scenario dir)."""
    d = FIXTURES / name
    common = [
        "--account", ACCOUNT, "--map", str(d / "map.csv"), "--classify", str(d / "classify.toml"),
        "--opening", "1000.00",
    ]  # fmt: skip
    if name.startswith("s4"):
        bank = sorted(str(p) for p in (d / "bank").glob("*.ofx"))
        extra = ["--bank", *bank, "--from", "2025-01", "--to", to or "2026-12", "--tax", str(d / "tax.csv")]
    elif name.startswith("s5"):
        bank = sorted(str(p) for p in (d / "bank").glob("*.ofx"))
        extra = ["--bank", *bank, "--from", "2026-10", "--to", "2026-11"]
    else:
        extra = ["--bank", str(d / "bank.csv"), "--from", "2026-10", "--to", "2026-12"]
        if name.startswith("s1"):
            extra += ["--tax", str(d / "tax.csv")]
    return [str(d / "books.csv"), *common, *extra], d


def run_cash(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = proofs.main(["cash", *argv])
        except SystemExit as stop:  # argparse exits for --help and for usage errors
            code = stop.code if isinstance(stop.code, int) else (0 if stop.code is None else 2)
    return code, out.getvalue(), err.getvalue()


def is_gap_row(scenario, key_row):
    """An OFX roll-forward row the key decides from a statement balance (state ties or differs)."""
    return scenario.startswith(("s4", "s5")) and key_row["measure"] == "bank roll-forward" and key_row["state"] in (
        "ties",
        "differs",
    )


def json_rows(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = next(v for v in data.values() if isinstance(v, list) and v and isinstance(v[0], dict))
    return [normalise(r) for r in data]


class CashCase(unittest.TestCase):
    def tmpdir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name).resolve()


@unittest.skipUnless(HAVE_INGEST, "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class Week1Reads(CashCase):
    def inputs(self):
        found = []
        for d in sorted(p for p in FIXTURES.iterdir() if p.is_dir()):
            for name in ("books.csv", "bank.csv"):
                if (d / name).is_file():
                    found.append(d / name)
            found += sorted((d / "bank").glob("*.ofx"))
        return found

    def test_there_are_five_scenarios_and_inputs_to_read(self):
        self.assertEqual(len([p for p in FIXTURES.iterdir() if p.is_dir()]), 5)
        self.assertGreater(len(self.inputs()), 30)

    def test_every_input_file_reads_with_no_refusal(self):
        for path in self.inputs():
            with self.subTest(file=str(path.relative_to(FIXTURES))):
                try:
                    _, items = files.run(path)
                except files.ReadRefused as refused:
                    self.fail(f"refused: {refused}")
                self.assertGreater(len(items), 0)

    def test_ofx_gives_bank_lines_and_no_statement_balance_today(self):
        # PIN THE GAP. Quarter Ingest 0.3.8 reads only the OFX transaction lines (bank_line) and not LEDGERBAL.
        # When Ingest exposes statement balances this test must FAIL, so the gap cannot silently change: flip the
        # assertions, drop the "statement balance not read" expectations below, and let the answer keys take over.
        def balance_keys(value, path=""):
            hits = []
            if isinstance(value, dict):
                for k, v in value.items():
                    here = f"{path}.{k}"
                    if "balance" in k.lower() and v not in (None, "", 0):
                        hits.append(here)
                    hits += balance_keys(v, here)
            elif isinstance(value, list):
                for v in value:
                    hits += balance_keys(v, path)
            return hits

        for path in sorted((FIXTURES / "s4-two-years" / "bank").glob("*.ofx")) + sorted(
            (FIXTURES / "s5-balance-break" / "bank").glob("*.ofx")
        ):
            with self.subTest(file=path.name):
                _, items = files.run(path)
                self.assertGreater(len(items), 0)
                types = {i["record"].get("type") for i in items}
                self.assertEqual(types, {"bank_line"}, GAP_REASON)
                for item in items:
                    self.assertEqual(balance_keys(item), [], GAP_REASON)


@unittest.skipUnless(HAVE_INGEST, "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class Week2Keys(CashCase):
    def run_scenario(self, name, key="answer-key.csv", to=None):
        argv, d = scenario_args(name, to)
        out = self.tmpdir() / "out"
        code, stdout, stderr = run_cash([*argv, "--out", str(out)])
        return code, stdout, stderr, out, read_rows(d / key)

    def check_rows(self, scenario, got, want):
        self.assertEqual(len(got), len(want), "same number of rows")
        for i, (g, w) in enumerate(zip(got, want)):
            with self.subTest(row=i, period=w["period"], measure=w["measure"]):
                if is_gap_row(scenario, w):
                    continue  # pinned separately, strictly, in Week2IngestGap
                self.assertEqual(g, w)
        # Order and identity of every row, gap rows included (their amounts and state are pinned elsewhere).
        self.assertEqual([(r["period"], r["measure"]) for r in got], [(r["period"], r["measure"]) for r in want])

    def check_scenario(self, scenario, key="answer-key.csv", to=None):
        code, _, stderr, out, want = self.run_scenario(scenario, key, to)
        self.assertEqual(code, 1, stderr)  # not proved rows are in every scenario
        self.check_rows(scenario, read_rows(out / "answers.csv"), want)
        self.check_rows(scenario, json_rows(out / "answers.json"), want)
        self.assertTrue((out / "lines.csv").is_file())
        self.assertTrue((out / "receipts.jsonl").is_file())
        self.assertGreater((out / "receipts.jsonl").stat().st_size, 0)

    def test_s1_clean(self):
        self.check_scenario("s1-clean")

    def test_s2_unrecorded_deposit(self):
        self.check_scenario("s2-unrecorded-deposit")

    def test_s3_fees_not_recorded(self):
        self.check_scenario("s3-fees-not-recorded")

    def test_s4_two_years(self):
        self.check_scenario("s4-two-years")

    def test_s4_to_2026_11(self):
        self.check_scenario("s4-two-years", "answer-key-to-2026-11.csv", to="2026-11")

    def test_s5_balance_break(self):
        self.check_scenario("s5-balance-break")


@unittest.skipUnless(HAVE_INGEST, "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class Week2IngestGap(CashCase):
    """STRICT pin of the OFX roll-forward rows: Ingest does not read OFX statement balances yet.

    These are not skipped and not expectedFailure. The row must differ from the key, be `not proved`, and carry the note
    `statement balance not read`. The day a row starts matching its key (Ingest exposes LEDGERBAL), the test fails and the
    keys are flipped on purpose.
    """

    def gap_rows(self, scenario, key="answer-key.csv", to=None):
        argv, d = scenario_args(scenario, to)
        out = self.tmpdir() / "out"
        run_cash([*argv, "--out", str(out)])
        got = read_rows(out / "answers.csv")
        by_id = {}
        for r in got:
            by_id.setdefault((r["period"], r["measure"]), r)
        want = [w for w in read_rows(d / key) if is_gap_row(scenario, w)]
        self.assertGreater(len(want), 0)
        return [(w, by_id.get((w["period"], w["measure"]))) for w in want]

    def check_gap(self, scenario, key="answer-key.csv", to=None):
        for want, got in self.gap_rows(scenario, key, to):
            with self.subTest(reason=GAP_REASON, period=want["period"]):
                self.assertIsNotNone(got, "the row is present")
                self.assertNotEqual(got, want, "matches its key: Ingest now reads balances, flip this test")
                self.assertEqual(got["state"], "not proved")
                self.assertIn("statement balance not read", got["note"])

    def test_s4_ofx_roll_forward_rows_not_proved_because_ingest_does_not_read_ofx_statement_balances_yet(self):
        self.check_gap("s4-two-years")

    def test_s4_to_2026_11_ofx_roll_forward_rows_not_proved_because_ingest_does_not_read_ofx_statement_balances_yet(self):
        self.check_gap("s4-two-years", "answer-key-to-2026-11.csv", to="2026-11")

    def test_s5_ofx_roll_forward_rows_not_proved_because_ingest_does_not_read_ofx_statement_balances_yet(self):
        self.check_gap("s5-balance-break")


@unittest.skipUnless(HAVE_INGEST, "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class Refusals(CashCase):
    def setup_copy(self):
        d = self.tmpdir() / "s1"
        shutil.copytree(FIXTURES / "s1-clean", d)
        return d

    def refuse(self, d, replace=None, expect=()):
        argv, _ = scenario_args("s1-clean")
        src = str(FIXTURES / "s1-clean")
        argv = [a.replace(src, str(d)) for a in argv]
        for flag, value in (replace or {}).items():
            argv[argv.index(flag) + 1] = value
        argv += ["--out", str(self.tmpdir() / "out")]
        code, out, err = run_cash(argv)
        text = out + err
        self.assertEqual(code, 2, text)
        self.assertTrue(any(e.lower() in text.lower() for e in expect), f"none of {expect} in: {text}")

    def test_a_books_account_missing_from_the_map_is_refused_by_name(self):
        d = self.setup_copy()
        lines = (d / "map.csv").read_text().splitlines()
        (d / "map.csv").write_text("\n".join(l for l in lines if not l.startswith("Rent,")) + "\n")
        self.refuse(d, expect=["Rent"])

    def test_an_unknown_account_kind_is_refused_by_name(self):
        d = self.setup_copy()
        text = (d / "map.csv").read_text().replace("Rent,expense", "Rent,widget")
        (d / "map.csv").write_text(text)
        self.refuse(d, expect=["widget", "Rent"])

    def test_a_classify_class_that_does_not_fit_the_sign_is_refused_by_name(self):
        d = self.setup_copy()
        # CUSTOMER PAYMENT lines are deposits; `expense` is a withdrawal class.
        (d / "classify.toml").write_text('[[rule]]\nmatch = "CUSTOMER PAYMENT"\nclass = "expense"\n')
        self.refuse(d, expect=["expense", "CUSTOMER PAYMENT"])

    def test_from_after_to_is_refused(self):
        self.refuse(self.setup_copy(), {"--from": "2026-12", "--to": "2026-10"}, expect=["2026-12", "--from", "from"])

    def test_more_than_36_months_is_refused(self):
        self.refuse(self.setup_copy(), {"--from": "2023-01", "--to": "2026-12"}, expect=["36"])


@unittest.skipUnless(HAVE_INGEST, "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class Copy(CashCase):
    def check_words(self, text):
        found = BANNED.search(text)
        self.assertIsNone(found, found and found.group(0))
        self.assertNotIn(EM_DASH, text)

    def test_help_uses_none_of_the_banned_words(self):
        code, out, err = run_cash(["--help"])
        self.assertEqual(code, 0, err)
        self.assertTrue(out.strip())
        self.check_words(out + err)

    def test_text_output_uses_none_of_the_banned_words_and_carries_the_notice(self):
        argv, _ = scenario_args("s1-clean")
        code, out, err = run_cash([*argv, "--out", str(self.tmpdir() / "out")])
        self.assertEqual(code, 1, err)
        self.check_words(out + err)
        self.assertIn(NOTICE, out)


if __name__ == "__main__":
    unittest.main()
