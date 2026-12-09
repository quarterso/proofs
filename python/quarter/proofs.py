# SPDX-License-Identifier: Apache-2.0
"""Quarter Proofs on the command line: did every payout reach the bank? Two files in, one answer per payout.

    quarter proofs payouts PAYOUTS.csv BANK [--out DIR]

PAYOUTS is the processor's Payouts report (one row per payout); BANK is the bank's statement (CSV, OFX, BAI2,
camt.053). Both are read once through quarter-ingest. The answers go into a new folder next to the bank file (or
--out, which must be new or empty): answers.csv, every payout with the lines it rests on, and receipts.jsonl,
hash-chained. Nothing is written over an input, and nothing leaves the machine.

Exit 0 when every payout due landed on time, 1 when any needs a look (late, short, over, missing, not proved, or
failed, which usually means the processor could not pay into the bank account),
2 when a file cannot be read.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import hashlib
import io
import json
import re
import subprocess
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from quarter import VERSION, files
from quarter.nickel import after_close as after_close_job
from quarter.nickel import aging as aging_job
from quarter.nickel import anomalies as anomalies_job
from quarter.nickel import ap as ap_job
from quarter.nickel import books_bank as books_job
from quarter.nickel import cash as cash_job
from quarter.nickel import cash_read, ledger_head, table, webhooks
from quarter.nickel import close as close_job
from quarter.nickel import feed as feed_job
from quarter.nickel import flux as flux_job
from quarter.nickel import gross_to_net as gtn
from quarter.nickel import journal as journal_job
from quarter.nickel import payouts as nickel
from quarter.nickel import payroll as payroll_job
from quarter.nickel import recurring as recurring_job
from quarter.nickel import review as review_job
from quarter.nickel import schedule as schedule_job
from quarter.nickel import spend as spend_job
from quarter.nickel import tie_out as tie_job
from quarter.nickel import vendors as vendors_job

NEEDS_A_LOOK = ("late", "short", "over", "missing", "not_proved", "failed")
HINT_PAYOUTS = (
    "Export the Payouts report: one row per payout, with its expected arrival date (in the Dashboard, under Reports)."
)
# A Stripe payout id is po_ followed by base-62 characters. A charges (ch_), balance-transaction (txn_) or other
# export carries other prefixes; reading one as payouts made every row come back "missing" (false alerts), so a
# payouts file with any non-payout id is refused whole, before any answer.
PAYOUT_ID = re.compile(r"^po_[A-Za-z0-9]+$")
NOT_A_PAYOUTS_REPORT = "this looks like a charges or balance export: download the Payouts report"
# The gross-to-net answer, column by column, for answers.csv (bank columns are added only when a bank file is given).
GTN_COLUMNS = (
    "payout_id",
    "currency",
    "payout_minor",
    "charges_minor",
    "refunds_minor",
    "disputes_minor",
    "fees_minor",
    "other_minor",
    "rows_net_minor",
    "difference_minor",
    "rows",
    "status",
    "lines",
)
GTN_BANK_COLUMNS = ("bank_date", "bank_amount_minor", "bank_where")


class Refused(Exception):
    """A file cannot be used; the message says which and why."""


def _read(path: Path, kind: str | None) -> tuple[list, str]:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise Refused(f"{path}: no such file") from None
    try:
        return files.read(path, kind), hashlib.sha256(data).hexdigest()
    except (files.ReadRefused, files.ContractUnknown, files.BinaryMissing) as e:
        raise Refused(f"{path.name}: {e}") from None


def _read_bank_file(path: Path) -> tuple[cash_read.BankFile, str]:
    """A bank file of the cash path: its records, Ingest's header statements (balances, coverage) and the file's hash."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise Refused(f"{path}: no such file") from None
    try:
        bank, _head = cash_read.read(path)
    except (files.ReadRefused, files.ContractUnknown, files.BinaryMissing) as e:
        raise Refused(f"{path.name}: {e}") from None
    return bank, hashlib.sha256(data).hexdigest()


def _cited(got: list, name, names: list) -> list:
    """Records (or raw items) of one of several files, cited by the path as given when two of the files share a base
    name.

    Files are told apart by their name in every answer and in the overlap merge (recurring.dedupe, ap). Two different
    files called payments.ach or transactions.csv, one per month folder, would otherwise be taken for one file and
    their lines merged or dropped."""
    base = [Path(n).name for n in names]
    if len(set(base)) == len(base):
        return got
    # Records from the readers module, or the readers' raw items (general ledgers): both carry the file's name.
    return [{**r, "file": str(name)} if isinstance(r, dict) else dataclasses.replace(r, file=str(name)) for r in got]


class _Items(list):
    """The reader's raw records, carrying the header line of the read as `head` (a list of records from anywhere else
    has none: _head_of gives {})."""

    head: dict | None = None


def _head_of(items) -> dict:
    return getattr(items, "head", None) or {}


def _run(path: Path, kind: str | None, accounts: str | None = None) -> tuple[list[dict], str]:
    """The reader's raw records for one file (as the readers print them), and the file's hash.

    A ledger Quarter Ingest reads only with its Account List is read again with --accounts when one was given; without
    one, Quarter Ingest's own refusal, which names the export to run, is the answer."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise Refused(f"{path.name}: no such file") from None
    if accounts and not Path(accounts).is_file():
        raise Refused(f"--accounts {accounts}: no such file")
    try:
        try:
            head, items = files.run(path, kind)
        except files.ReadRefused:
            if kind not in (None, "books"):
                raise
            head, items = _with_accounts(path, accounts)
    except (files.ReadRefused, files.ContractUnknown, files.BinaryMissing) as e:
        raise Refused(f"{path.name}: {str(e).removeprefix('quarter-files: ')}") from None
    got = _Items(items)
    got.head = head
    return got, hashlib.sha256(data).hexdigest()


# The start of Quarter Ingest's refusal of a ledger it reads only with its Account List (--accounts).
NEEDS_ACCOUNTS = "import the account list first"


def _books_with(path: Path, accounts: str) -> tuple[dict, list[dict]]:
    """A general ledger read as books with its QuickBooks Account List, as quarter.files.run reads any file.

    quarter.files is Quarter Ingest's vendored client and is never edited here, so this one call is made beside it,
    with the same binary, the same contract check and the same refusal in Quarter Ingest's own words."""
    args = [files.binary(), "read", "--format", "jsonl", "--schema-version", "--as", "books"]
    args += ["--accounts", str(accounts), "--", str(path)]
    done = subprocess.run(args, capture_output=True, text=True, timeout=files.TIMEOUT_SECONDS, check=False)
    if done.returncode != 0:
        raise files.ReadRefused(
            done.stderr.strip().removeprefix("quarter-ingest: ") or f"exit status {done.returncode}"
        )
    lines = done.stdout.splitlines()
    head = json.loads(lines[0]) if lines else {}
    if head.get("contract") not in files.CONTRACTS:
        raise files.ContractUnknown(
            f"unknown record contract {head.get('contract')!r}; this reader knows {sorted(files.CONTRACTS)}"
        )
    return head, [json.loads(line) for line in lines[1:]]


def _with_accounts(path: Path, accounts: str | None) -> tuple[dict, list[dict]]:
    """A file refused as a whole, read as books: with the Account List when Quarter Ingest asks for one and it was
    given. Any other refusal is raised as Quarter Ingest words it for books."""
    try:
        return files.run(path, "books")
    except files.ReadRefused as e:
        if not accounts or NEEDS_ACCOUNTS not in str(e):
            raise
    return _books_with(path, accounts)


def _ledger(path: Path, accounts: str | None = None) -> tuple[list[dict], str]:
    """A general ledger export's items and hash. A trial balance holds balances, not entries, so it is refused."""
    items, sha = _run(path, None, accounts)
    if any((i.get("record") or {}).get("type") == "trial_balance_line" for i in items):
        raise Refused(f"{path.name}: a trial balance, not a general ledger; give the ledger your books software writes")
    if not items or any(i.get("kind") != "books" for i in items):
        raise Refused(f"{path.name}: not a general ledger export; give the ledger your books software writes")
    return items, sha


def _accounts_option(parser: argparse.ArgumentParser) -> None:
    """--accounts: the QuickBooks Online Account List, for a general ledger that Quarter Ingest reads only with it."""
    parser.add_argument(
        "--accounts",
        metavar="FILE",
        help="the QuickBooks Online Account List export (CSV), for a ledger with a Distribution account column",
    )


def _refuse_non_payout_ids(records, name: str) -> None:
    """Refuse the whole payouts file when any payout row's id is not a payout id (po_...).

    Checked in file order so the refusal names the first offending line. Never part-answers: this runs before the
    answer is built, so a file that mixes po_ rows with charges or balance rows is refused as one, not split.
    """
    for r in records:
        if r.type != "payout":
            continue
        if not PAYOUT_ID.match(r.source_id or ""):
            where = f"{name} line {r.line}" if r.line is not None else name
            raise Refused(f"{where}: id {r.source_id!r} is not a payout id (po_...); {NOT_A_PAYOUTS_REPORT}")


def _taken(folder: Path) -> bool:
    """A path that holds something already: a file, or a folder that is not empty."""
    return folder.exists() and (not folder.is_dir() or any(folder.iterdir()))


def _folder(near: Path, out: str | None, name: str = "proofs") -> Path:
    if out:
        folder = Path(out)
        if folder.exists() and not folder.is_dir():
            raise Refused(f"{folder}: is a file; give a new or empty folder for the answers")
        if _taken(folder):
            raise Refused(f"{folder}: not empty; give a new or empty folder")
        return folder
    folder, n = near.parent / name, 1
    while _taken(folder):
        n += 1
        folder = near.parent / f"{name}-{n}"
    return folder


def payouts(args: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="quarter proofs payouts", description="Did every payout reach the bank?")
    parser.add_argument("payouts", help="the processor's Payouts report (CSV)")
    parser.add_argument("bank", help="the bank statement (CSV, OFX, BAI2 or camt.053)")
    parser.add_argument("--out", help="a new or empty folder for the answers (default: proofs next to the bank file)")
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        processor, payouts_sha = _read(Path(a.payouts), "stripe")
        if not any(r.type == "payout" for r in processor):
            raise Refused(f"no payouts in {Path(a.payouts).name}. {HINT_PAYOUTS}")
        _refuse_non_payout_ids(processor, Path(a.payouts).name)
        bank, bank_sha = _read(Path(a.bank), None)
        folder = _folder(Path(a.bank), a.out)
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2
    result = nickel.tie(processor, bank, {"payouts_sha256": payouts_sha, "bank_sha256": bank_sha})
    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(folder / "answers.csv", table.rows(result))
    (folder / "receipts.jsonl").write_text(
        "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in result["receipts"]),
        encoding="utf-8",
    )
    print(nickel.summary(result))
    print(f"Answers: {folder} (answers.csv: every payout and the lines it rests on; receipts.jsonl: hash-chained)")
    return 1 if any(result["counts"][s] for s in NEEDS_A_LOOK) else 0


def _gtn_bank(payouts_records, bank_records, inputs: dict) -> dict:
    """Payout id -> its bank line (date, amount, where) and landing status, from the existing payouts match."""
    tie = nickel.tie(payouts_records, bank_records, inputs)
    out = {}
    for a in tie["answers"]:
        bank = a["bank"] or {}
        out[a["payout_id"]] = {
            "status": a["status"],
            "bank_date": bank.get("date"),
            "bank_amount_minor": bank.get("amount_minor"),
            "bank_where": bank.get("where"),
        }
    return out


def _gtn_csv(answers: list[dict], without: list[dict], columns: tuple, lines: dict) -> str:
    text = io.StringIO()
    w = csv.DictWriter(text, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
    w.writeheader()

    def guard(row: dict) -> dict:
        return {k: ("'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v) for k, v in row.items()}

    for a in answers:
        w.writerow(guard({**a, "lines": "; ".join(lines.get(a["payout_id"], []))}))
    for g in without:
        w.writerow(guard({**g, "lines": "; ".join(g["lines"]), "status": "rows_without_a_payout"}))
    return text.getvalue()


def gross_to_net(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs gross-to-net", description="Does each payout equal the itemized rows that make it up?"
    )
    parser.add_argument("recon", help="the processor's itemized payout reconciliation report (CSV)")
    parser.add_argument(
        "payouts",
        nargs="?",
        help="the Payouts report (CSV); without it, the reconciliation report's own payout rows are used",
    )
    parser.add_argument("bank", nargs="?", help="the bank statement (CSV, OFX, BAI2 or camt.053) to land each payout")
    parser.add_argument("--out", help="a new or empty folder for the answers (default: gross-to-net next to RECON)")
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        recon, recon_sha = _read(Path(a.recon), "stripe")
        inputs = {"recon_sha256": recon_sha}
        payout_records = None
        if a.payouts:
            payout_records, payouts_sha = _read(Path(a.payouts), "stripe")
            if not any(r.type == "payout" for r in payout_records):
                raise Refused(f"no payouts in {Path(a.payouts).name}. {HINT_PAYOUTS}")
            inputs["payouts_sha256"] = payouts_sha
        bank = None
        if a.bank:
            bank, bank_sha = _read(Path(a.bank), None)
            inputs["bank_sha256"] = bank_sha
        folder = _folder(Path(a.recon), a.out, "gross-to-net")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    result = gtn.prove(recon, payout_records, inputs)
    columns = GTN_COLUMNS
    bank_look = False
    if bank is not None:
        landed = _gtn_bank(payout_records or [r for r in recon if r.type == "payout"], bank, inputs)
        columns = GTN_COLUMNS + GTN_BANK_COLUMNS
        for ans in result["answers"]:
            info = landed.get(ans["payout_id"], {})
            ans["bank_date"] = info.get("bank_date")
            ans["bank_amount_minor"] = info.get("bank_amount_minor")
            ans["bank_where"] = info.get("bank_where")
            if info.get("status") != "landed":
                bank_look = True
        result["receipts"] = gtn.receipts(result["answers"], result["inputs"])

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "answers.csv").write_text(
        _gtn_csv(result["answers"], result["rows_without_payout"], columns, result["lines"]), encoding="utf-8"
    )
    (folder / "answers.json").write_text(
        json.dumps(
            {
                "format": result["format"],
                "answers": result["answers"],
                "rows_without_payout": [w["payout_id"] for w in result["rows_without_payout"]],
                "counts": result["counts"],
            },
            indent=1,
            sort_keys=False,
        )
        + "\n",
        encoding="utf-8",
    )
    (folder / "receipts.jsonl").write_text(
        "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in result["receipts"]),
        encoding="utf-8",
    )
    print(gtn.summary(result))
    print(f"Answers: {folder} (answers.csv and answers.json per payout; receipts.jsonl: hash-chained)")
    off = any(ans["status"] in ("off", "not_proved") for ans in result["answers"])
    return 1 if off or result["rows_without_payout"] or bank_look else 0


def _write_webhooks_csv(folder: Path, result: dict) -> None:
    text = io.StringIO()
    w = csv.DictWriter(text, fieldnames=webhooks.COLUMNS, lineterminator="\n")
    w.writeheader()
    # A cell a spreadsheet would read as a formula is written with a leading quote (as the pipeline output does).
    for a in result["answers"]:
        w.writerow(
            {
                k: ("'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v)
                for k, v in webhooks.csv_row(a).items()
            }
        )
    (folder / "answers.csv").write_text(text.getvalue(), encoding="utf-8")


def webhooks_job(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs webhooks", description="Did the app process every event, once and in order?"
    )
    parser.add_argument("events", help="the processor's event export (JSON lines)")
    parser.add_argument("log", help="the app's processed-event log (CSV with event_id and processed_at)")
    parser.add_argument(
        "--as-of", dest="as_of", help="the time ages are measured to (default: the newest time in either file)"
    )
    parser.add_argument("--out", help="a new or empty folder for the answers (default: proofs next to the log)")
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        events, events_sha = _run(Path(a.events), "stripe-events")
        log, log_sha = _run(Path(a.log), "events-log")
        folder = _folder(Path(a.log), a.out)
        result = webhooks.check(events, log, as_of=a.as_of, inputs={"events_sha256": events_sha, "log_sha256": log_sha})
    except (Refused, webhooks.Refused) as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2
    folder.mkdir(parents=True, exist_ok=True)
    _write_webhooks_csv(folder, result)
    (folder / "receipts.jsonl").write_text(
        "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in result["receipts"]),
        encoding="utf-8",
    )
    print(webhooks.summary(result))
    print(f"Answers: {folder} (answers.csv: every event and the lines it rests on; receipts.jsonl: hash-chained)")
    return 0 if all(x["status"] in ("processed", "pending") for x in result["answers"]) else 1


def recurring(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs recurring", description="What recurs on a bank or card statement, and what to look at?"
    )
    parser.add_argument("files", nargs="+", help="one or more bank/card files (CSV, OFX, BAI2 or camt.053)")
    parser.add_argument(
        "--out", help="a new or empty folder for the answers (default: recurring next to the first file)"
    )
    parser.add_argument("--fees", help="a fee-rule file (TOML); default: the shipped fees.toml")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        records: list = []
        shas: list[str] = []
        for name in a.files:
            got, sha = _read(Path(name), None)
            records += _cited(got, name, a.files)
            shas.append(sha)
        folder = _folder(Path(a.files[0]), a.out, "recurring")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    result = recurring_job.check(records, fees=a.fees, inputs={"files_sha256": shas})
    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(
        folder / "answers.csv", [recurring_job.csv_row(x) for x in result["answers"]], recurring_job.COLUMNS
    )
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(recurring_job.summary(result))
        print(f"Answers: {folder} (answers.csv and answers.jsonl: every answer and the lines it cites)")
    return 1 if any(result["counts"][k] for k in recurring_job.NEEDS_A_LOOK) else 0


def spend(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs spend",
        description="Where did the money go this month? Spend by category, from your rules.",
    )
    parser.add_argument("files", nargs="+", help="one or more bank/card files (CSV, OFX, BAI2 or camt.053)")
    parser.add_argument("--rules", help="your category rules (TOML: [[rule]] name and contains); none means no groups")
    parser.add_argument("--month", help="the month to total, YYYY-MM (default: the latest month in the files)")
    parser.add_argument("--out", help="a new or empty folder for the answers (default: spend next to the first file)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    if a.month and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", a.month):
        print(f"quarter: --month {a.month}: give it as YYYY-MM, such as 2026-11", file=sys.stderr)
        return 2
    try:
        if a.rules and not Path(a.rules).is_file():
            raise Refused(f"{a.rules}: no such rules file")
        records: list = []
        shas: list[str] = []
        for name in a.files:
            got, sha = _read(Path(name), None)
            records += _cited(got, name, a.files)
            shas.append(sha)
        folder = _folder(Path(a.files[0]), a.out, "spend")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    result = spend_job.check(records, rules=a.rules, month=a.month, inputs={"files_sha256": shas})
    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(folder / "answers.csv", [spend_job.csv_row(x) for x in result["answers"]], spend_job.COLUMNS)
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(spend_job.summary(result))
        print(f"Answers: {folder} (answers.csv and answers.jsonl: every total and the lines it cites)")
    return 1 if result["unmatched_lines"] else 0


def books_bank(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs books-bank",
        description="Do the books agree with the bank? The bank account in your ledger, line by line, against the bank.",
    )
    parser.add_argument("books", help="a general ledger export (CSV) that Quarter Ingest reads as books")
    parser.add_argument("bank", nargs="+", help="one or more statements of that account (CSV, OFX, BAI2 or camt.053)")
    parser.add_argument("--account", help="the bank account's name in your books, as the ledger writes it")
    parser.add_argument("--days", type=int, default=3, help="business days a line may take to clear (default 3)")
    parser.add_argument("--out", help="a new or empty folder for the answers (default: books-bank next to the books)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    _accounts_option(parser)
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    if a.days < 0:
        print(f"quarter: --days {a.days}: give zero or more business days", file=sys.stderr)
        return 2
    try:
        items, books_sha = _ledger(Path(a.books), a.accounts)
        names = books_job.accounts(items)
        known = [n for n, _ in names]
        if a.account not in known:
            listed = ", ".join(f"{n!r} ({c} lines)" for n, c in names)
            ask = "name the bank account with --account" if not a.account else f"no account {a.account!r} in the books"
            raise Refused(f"{Path(a.books).name}: {ask}; the ledger has {listed}")
        records: list = []
        shas: list[str] = [books_sha]
        for name in a.bank:
            got, sha = _read(Path(name), None)
            records += [r for r in _cited(got, name, a.bank) if r.side == "bank"]
            shas.append(sha)
        folder = _folder(Path(a.books), a.out, "books-bank")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    result = books_job.check(items, records, a.account, days=a.days, inputs={"files_sha256": shas})
    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(folder / "answers.csv", [books_job.csv_row(x) for x in result["answers"]], books_job.COLUMNS)
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(books_job.summary(result))
        print(f"Answers: {folder} (answers.csv and answers.jsonl: every line and what it matched)")
    # Lines that could not be checked (outside the bank files' dates, or undated) are not agreement either.
    left = result["counts"]["books_only"] + result["counts"]["bank_only"]
    return 1 if left or result["books_outside_period"] or result["books_undated"] else 0


def feed(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs feed",
        description="Did the bank feed drop out, or post entries twice? The bank account in your ledger against the bank.",
    )
    parser.add_argument("books", help="a general ledger export (CSV) that Quarter Ingest reads as books")
    parser.add_argument("bank", nargs="+", help="one or more statements of that account (CSV, OFX, BAI2 or camt.053)")
    parser.add_argument("--account", help="the bank account's name in your books, as the ledger writes it")
    parser.add_argument("--days", type=int, default=3, help="business days a line may take to clear (default 3)")
    parser.add_argument(
        "--gap", type=int, default=3, help="business days with no books line that make a gap (default 3)"
    )
    parser.add_argument("--out", help="a new or empty folder for the answers (default: feed next to the books)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    _accounts_option(parser)
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    if a.days < 0:
        print(f"quarter: --days {a.days}: give zero or more business days", file=sys.stderr)
        return 2
    if a.gap < 1:
        print(f"quarter: --gap {a.gap}: give one or more business days", file=sys.stderr)
        return 2
    try:
        items, books_sha = _ledger(Path(a.books), a.accounts)
        names = books_job.accounts(items)
        if a.account not in [n for n, _ in names]:
            listed = ", ".join(f"{n!r} ({c} lines)" for n, c in names)
            ask = "name the bank account with --account" if not a.account else f"no account {a.account!r} in the books"
            raise Refused(f"{Path(a.books).name}: {ask}; the ledger has {listed}")
        records: list = []
        shas: list[str] = [books_sha]
        for name in a.bank:
            got, sha = _read(Path(name), None)
            records += [r for r in _cited(got, name, a.bank) if r.side == "bank"]
            shas.append(sha)
        folder = _folder(Path(a.books), a.out, "feed")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    result = feed_job.check(items, records, a.account, days=a.days, gap=a.gap, inputs={"files_sha256": shas})
    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(folder / "answers.csv", [feed_job.csv_row(x) for x in result["answers"]], feed_job.COLUMNS)
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(feed_job.summary(result))
        print(f"Answers: {folder} (answers.csv and answers.jsonl: every gap, duplicate and leftover line)")
    return 1 if result["answers"] or result["books_outside_period"] or result["books_undated"] else 0


def _trial_balance(path: Path) -> tuple[list[dict], str]:
    """A trial balance export's items and hash."""
    items, sha = _run(path, None)
    if not items or any((i.get("record") or {}).get("type") != "trial_balance_line" for i in items):
        raise Refused(
            f"{path.name}: not a trial balance Quarter Ingest reads (it needs Quarter Ingest 0.3.5 or newer); "
            "give the trial balance your books software writes"
        )
    return items, sha


NOTICE = (
    "Prepared from files supplied by the seller. Not confirmed with the bank. This is a reconciliation workpaper, "
    "not an opinion; the professional who runs it is responsible for its use."
)


def _text_file(path: str, flag: str) -> tuple[str, str]:
    """A small input file's text and hash, refused by name when it cannot be read."""
    try:
        data = Path(path).read_bytes()
        return data.decode("utf-8-sig"), hashlib.sha256(data).hexdigest()
    except FileNotFoundError:
        raise Refused(f"{flag} {path}: no such file") from None
    except (OSError, UnicodeDecodeError) as e:
        raise Refused(f"{flag} {path}: cannot be read as text ({e.__class__.__name__})") from None


def _cash_receipts(rows: list[dict], inputs: dict) -> list[dict]:
    """One receipt per answer row, in order, each naming the hash of the one before."""
    out, prev = [], None
    for seq, row in enumerate(rows, start=1):
        body = {"format": cash_job.FORMAT, "seq": seq, "answer": row, "inputs": inputs, "prev_receipt_sha256": prev}
        prev = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        out.append({**body, "receipt_sha256": prev})
    return out


def cash(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs cash",
        description="A month-by-month proof of cash: the bank statements against the books and, per year, against the "
        "tax return. Every difference is shown with its amount; nothing is rounded or excused.",
    )
    parser.add_argument("books", nargs="+", help="general ledger exports (QuickBooks Online CSV, Xero .xlsx)")
    parser.add_argument("--bank", nargs="+", required=True, metavar="FILE", help="the statements of the account")
    parser.add_argument("--account", required=True, help="the books account that is this bank account")
    parser.add_argument("--from", dest="start", required=True, metavar="YYYY-MM", help="first month under review")
    parser.add_argument("--to", dest="end", required=True, metavar="YYYY-MM", help="last month (at most 36 months)")
    parser.add_argument("--opening", help="the bank balance at the start of --from (a bank CSV carries none)")
    kinds = parser.add_mutually_exclusive_group()
    kinds.add_argument("--map", metavar="FILE", help="CSV of account,kind (bank, revenue, expense, other)")
    kinds.add_argument("--accounts", metavar="FILE", help="the QuickBooks Online Account List export (CSV)")
    parser.add_argument("--classify", metavar="FILE", help="TOML rules that class each bank line, first match wins")
    parser.add_argument("--tax", metavar="FILE", help="CSV of fiscal_year,line,amount typed from the return")
    parser.add_argument(
        "--fiscal-year-end", type=int, default=12, metavar="MM", help="last month of the year (default 12)"
    )
    parser.add_argument(
        "--out", help="a new or empty folder for the answers (default: cash next to the first books file)"
    )
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        if not (a.map or a.accounts):
            raise Refused("name the account kinds with --map FILE or --accounts FILE")
        shas: list[str] = []
        items: list = []
        sided: list = []
        for name in a.books:
            got, sha = _ledger(Path(name), a.accounts)
            sided += ledger_head.one_sided(_head_of(got), Path(name).name)
            items += _cited(got, name, a.books)
            shas.append(sha)
        bank_files: list = []
        for name in a.bank:
            bank_file, sha = _read_bank_file(Path(name))
            records = _cited(bank_file.records, name, a.bank)
            bank_files.append(dataclasses.replace(bank_file, records=records))
            shas.append(sha)
        named: dict = {}
        if a.map:
            text, sha = _text_file(a.map, "--map")
            kinds_by_account = cash_job.read_map(text)
            named["map_sha256"] = sha
        else:
            text, sha = _text_file(a.accounts, "--accounts")
            kinds_by_account = cash_job.kinds_from_accounts(text)
            named["accounts_sha256"] = sha
        shas.append(sha)
        rules, tax = [], None
        if a.classify:
            text, sha = _text_file(a.classify, "--classify")
            rules = cash_job.read_classify(text)
            shas.append(sha)
            named["classify_sha256"] = sha
        if a.tax:
            text, sha = _text_file(a.tax, "--tax")
            tax = cash_job.read_tax(text)
            shas.append(sha)
            named["tax_sha256"] = sha
        opening = cash_job.parse_amount(a.opening, "--opening") if a.opening is not None else None
        result = cash_job.compute(
            items,
            bank_files,
            account=a.account,
            start=a.start,
            end=a.end,
            opening_minor=opening,
            kinds=kinds_by_account,
            rules=rules,
            tax=tax,
            fiscal_year_end=a.fiscal_year_end,
            one_sided=sided,
        )
        folder = _folder(Path(a.books[0]), a.out, "cash")
    except (Refused, cash_job.CashError) as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    rows = [dict(zip(cash_job.COLUMNS, r)) for r in cash_job.rows_for_csv(result["rows"])]
    inputs = {
        "files_sha256": shas,
        **named,
        "account": a.account,
        "from": a.start,
        "to": a.end,
        "opening_minor": opening,
        "fiscal_year_end": a.fiscal_year_end,
        # The Ingest that read each bank file: a header with no opening_minor (0.3.8) cannot be chained.
        "bank_ingest_versions": [{"file": b.name, "tool_version": b.tool_version} for b in bank_files],
    }
    receipts = _cash_receipts(rows, inputs)
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "answers.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(cash_job.COLUMNS)
        w.writerows(cash_job.rows_for_csv(result["rows"]))
    full = {
        "format": cash_job.FORMAT,
        "summary": result["summary"],
        "notes": result["notes"],
        "notice": NOTICE,
        "inputs": inputs,
        "answers": rows,
    }
    (folder / "answers.json").write_text(json.dumps(full, indent=1) + "\n", encoding="utf-8")
    table.write_csv(
        folder / "lines.csv",
        [{**x, "line": "" if x["line"] is None else x["line"]} for x in result["lines"]],
        cash_job.LINE_COLUMNS,
    )
    (folder / "receipts.jsonl").write_text(
        "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in receipts), encoding="utf-8"
    )
    if a.json:
        print(json.dumps(full, indent=1))
    else:
        print(result["summary"])
        for note in result["notes"]:
            print(f"Note: {note}.")
        print(
            f"Answers: {folder} (answers.csv and answers.json: every period and measure; lines.csv: every line used; "
            "receipts.jsonl: hash-chained)"
        )
        print(NOTICE)
    return 0 if result["all_tie"] else 1


def tie_out(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs tie-out",
        description="Does the ledger tie to the trial balance? Each account, with every difference explained or shown.",
    )
    parser.add_argument(
        "books", nargs="+", help="one or more general ledger exports that Quarter Ingest reads as books"
    )
    parser.add_argument("--trial-balance", required=True, help="the trial balance export the ledger should tie to")
    parser.add_argument("--opening", help="the trial balance at the start, when the ledger does not begin at zero")
    parser.add_argument("--out", help="a new or empty folder for the answers (default: tie-out next to the first file)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    _accounts_option(parser)
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        items: list = []
        shas: list[str] = []
        sided: list = []
        merged: list = []
        no_opening: list = []
        for name in a.books:
            got, sha = _ledger(Path(name), a.accounts)
            sided += ledger_head.one_sided(_head_of(got), Path(name).name)
            merged += ledger_head.merged(_head_of(got), Path(name).name)
            no_opening += ledger_head.opening_not_stated(_head_of(got), got)
            items += _cited(got, name, a.books)
            shas.append(sha)
        closing, sha = _trial_balance(Path(a.trial_balance))
        shas.append(sha)
        opening = None
        if a.opening:
            opening, sha = _trial_balance(Path(a.opening))
            shas.append(sha)
        try:
            result = tie_job.check(
                items,
                closing,
                opening,
                inputs={"files_sha256": shas},
                one_sided=sided,
                merged=merged,
                no_opening=no_opening,
            )
        except ValueError as e:
            raise Refused(str(e)) from None
        folder = _folder(Path(a.books[0]), a.out, "tie-out")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(folder / "answers.csv", [tie_job.csv_row(x) for x in result["answers"]], tie_job.COLUMNS)
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(tie_job.summary(result))
        print(
            f"Answers: {folder} (answers.csv and answers.jsonl: every account, its difference and the lines behind it)"
        )
    return 0 if result["ties"] else 1


def review(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs review",
        description="What would a reviewer ask about before close? Balances that should be empty: suspense, "
        "undeposited funds and the opening balance account.",
    )
    parser.add_argument("trial_balance", help="the trial balance export to review")
    for flag, kind in (("--suspense", "suspense"), ("--undeposited", "undeposited"), ("--opening", "opening_balance")):
        parser.add_argument(
            flag,
            action="append",
            default=[],
            dest=kind,
            metavar="NAME",
            help=f"one more account to read as {kind.replace('_', ' ')}, by its exact name (may repeat)",
        )
    parser.add_argument("--out", help="a new or empty folder for the answers (default: review next to the file)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    extra: dict = {}
    for kind in review_job.LOOK:
        for name in getattr(a, kind):
            if not name.strip():
                print(f"quarter: --{kind.split('_')[0]}: give an account name", file=sys.stderr)
                return 2
            extra.setdefault(kind, []).append(name.strip())
    try:
        items, sha = _trial_balance(Path(a.trial_balance))
        try:
            result = review_job.check(items, extra, inputs={"files_sha256": [sha]})
        except ValueError as e:
            raise Refused(str(e)) from None
        folder = _folder(Path(a.trial_balance), a.out, "review")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(folder / "answers.csv", [review_job.csv_row(x) for x in result["answers"]], review_job.COLUMNS)
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(review_job.summary(result))
        print(f"Answers: {folder} (answers.csv and answers.jsonl: each account and the line it rests on)")
    look = sum(result["counts"][k] for k in review_job.LOOK)
    return 1 if look or not result["accounts_found"] else 0


def after_close(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs after-close",
        description="Did a closed month change after you closed it? Two trial balances at the same day, the one you "
        "closed on and one exported later: every account that moved, and by how much.",
    )
    parser.add_argument("closed", help="the trial balance you closed on")
    parser.add_argument("now", help="a trial balance at the same day, exported later")
    parser.add_argument("--out", help="a new or empty folder for the answers (default: after-close next to the file)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        closed, closed_sha = _trial_balance(Path(a.closed))
        now, now_sha = _trial_balance(Path(a.now))
        if closed_sha == now_sha:
            raise Refused(
                "the two files are the same export (the same SHA-256); give the trial balance you closed on and one "
                "exported later at the same day"
            )
        try:
            result = after_close_job.check(closed, now, inputs={"files_sha256": [closed_sha, now_sha]})
        except ValueError as e:
            raise Refused(str(e)) from None
        folder = _folder(Path(a.now), a.out, "after-close")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    folder.mkdir(parents=True, exist_ok=True)
    rows = [after_close_job.csv_row(x) for x in result["answers"]]
    table.write_csv(folder / "answers.csv", rows, after_close_job.COLUMNS)
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(after_close_job.summary(result))
        print(f"Answers: {folder} (answers.csv and answers.jsonl: every account, both balances and both lines)")
    return 1 if any(result["counts"][k] for k in after_close_job.MOVED) else 0


def close(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs close",
        description="Is the month ready to close? Every check that applies to one folder of files, in one pack.",
    )
    parser.add_argument("folder", help="the folder holding the month's exports: ledger, trial balance, bank statements")
    parser.add_argument("--month", required=True, help="the month to close, YYYY-MM")
    parser.add_argument("--account", help="the bank account's name in your books, for the bank checks")
    parser.add_argument("--days", type=int, default=3, help="business days a line may take to clear (default 3)")
    parser.add_argument(
        "--gap", type=int, default=3, help="business days with no books line that make a gap (default 3)"
    )
    parser.add_argument("--out", help="a new or empty folder for the pack (default: close next to the folder)")
    parser.add_argument("--json", action="store_true", help="print the index as JSON instead of the summary")
    _accounts_option(parser)
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    source = Path(a.folder)
    try:
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", a.month):
            raise Refused(f"--month {a.month}: give a month as YYYY-MM")
        if a.days < 0 or a.gap < 1:
            raise Refused("--days must be zero or more and --gap one or more")
        if not source.is_dir():
            raise Refused(f"{source}: not a folder")
        folder = _folder(source / "pack", a.out, "close") if a.out else _folder(source, None, f"{source.name}-close")
        if source.resolve() in [folder.resolve(), *folder.resolve().parents]:
            raise Refused(f"{folder}: is inside the folder being read; give --out somewhere else")
        names = sorted(p for p in source.iterdir() if p.is_file() and not p.name.startswith("."))
        if not names:
            raise Refused(f"{source}: no files")
        found = []
        sided: list = []
        merged: list = []
        no_opening: list = []
        for path in names:
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            try:
                items, _ = _run(path, None, a.accounts)
                found.append((path.name, sha, items, None))
                sided += ledger_head.one_sided(_head_of(items), path.name)
                merged += ledger_head.merged(_head_of(items), path.name)
                no_opening += ledger_head.opening_not_stated(_head_of(items), items)
            except Refused as e:
                found.append((path.name, sha, None, str(e).removeprefix(f"{path.name}: ")))
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    pack = close_job.run(
        found,
        a.month,
        a.account,
        lambda items: [files.to_record(i) for i in items],
        days=a.days,
        gap=a.gap,
        one_sided=sided,
        merged=merged,
        no_opening=no_opening,
    )
    folder.mkdir(parents=True, exist_ok=True)
    for c in pack["checks"]:
        result = c.pop("result")
        if result is None:
            continue
        module = close_job.MODULES[c["check"]]
        sub = folder / c["check"]
        sub.mkdir()
        (sub / "summary.txt").write_text(module.summary(result) + "\n", encoding="utf-8")
        if c["check"] in ("payouts", "gross-to-net"):
            if c["check"] == "payouts":
                table.write_csv(sub / "answers.csv", table.rows(result))
            else:
                (sub / "answers.csv").write_text(
                    _gtn_csv(result["answers"], result["rows_without_payout"], GTN_COLUMNS, result["lines"]),
                    encoding="utf-8",
                )
            (sub / "receipts.jsonl").write_text(
                "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in result["receipts"]),
                encoding="utf-8",
            )
            continue
        table.write_csv(sub / "answers.csv", [module.csv_row(x) for x in result["answers"]], module.COLUMNS)
        (sub / "answers.jsonl").write_text(
            "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
            encoding="utf-8",
        )
    table.write_csv(folder / "index.csv", [close_job.index_row(c) for c in pack["checks"]], close_job.COLUMNS)
    (folder / "index.json").write_text(json.dumps(pack, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    (folder / "summary.txt").write_text(close_job.summary(pack) + "\n", encoding="utf-8")
    # Last, every file of the pack by its SHA-256, so a reviewer can tell the pack was not changed after it was made.
    made = sorted(p for p in folder.rglob("*") if p.is_file())
    (folder / "SHA256SUMS").write_text(
        "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(folder).as_posix()}\n" for p in made),
        encoding="utf-8",
    )
    # After it, the seal: the verdict and the hash of SHA256SUMS in one small file a signature can stand over.
    sealed = close_job.seal(pack, (folder / "SHA256SUMS").read_bytes())
    (folder / "seal.json").write_text(
        json.dumps(sealed, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8"
    )
    if a.json:
        print(json.dumps(pack, indent=1, sort_keys=True))
    else:
        print(close_job.summary(pack))
        print(f"Pack: {folder} (index.csv, summary.txt, one folder per check that ran, SHA256SUMS, seal.json)")
    return 0 if pack["ready"] else 1


def verify_pack(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs verify-pack",
        description=(
            "Is this close pack what was written? Every file against SHA256SUMS, SHA256SUMS against the seal, and "
            "the index against itself. This proves the pack agrees with itself; only a receipt proves who made it."
        ),
    )
    parser.add_argument("pack", help="a folder `quarter proofs close` wrote")
    parser.add_argument("--json", action="store_true", help="print the result as JSON instead of the summary")
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    folder = Path(a.pack)
    if not folder.is_dir():
        print(f"quarter: {folder}: not a folder", file=sys.stderr)
        return 2
    found = {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}
    sealed = None
    if "seal.json" in found:
        try:
            sealed = json.loads(found["seal.json"])
        except ValueError:
            sealed = {}
    problems = close_job.verify(found, found.get("SHA256SUMS"), sealed)
    result = {"pack": folder.name, "whole": not problems, "files": len(found), "problems": problems}
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=True))
    elif problems:
        print(f"{folder.name}: NOT the pack that was written. {len(problems)} problem(s):")
        for line in problems:
            print(f"- {line}")
    else:
        print(
            f"{folder.name}: whole. Every file matches SHA256SUMS and the seal names it. A signature over seal.json "
            "covers the pack; this command checks no signature."
        )
    return 1 if problems else 0


def ap(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs ap",
        description="Did we pay a vendor twice, or pay into a new bank account? From your bank's payment files.",
    )
    parser.add_argument("files", nargs="+", help="one or more payment files your bank sent (NACHA)")
    parser.add_argument("--days", type=int, default=14, help="calendar days within which a repeat is a duplicate")
    parser.add_argument("--out", help="a new or empty folder for the answers (default: ap next to the first file)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    if a.days < 0:
        print(f"quarter: --days {a.days}: give zero or more days", file=sys.stderr)
        return 2
    try:
        records: list = []
        shas: list[str] = []
        repeated: list[str] = []
        # Files that share a name are cited by the path given (_cited). The same bytes given twice are read once.
        for name in a.files:
            got, sha = _read(Path(name), None)
            if not any(r.type == "bill_payment" for r in got):
                raise Refused(f"{Path(name).name}: no vendor payments in it; give the payment files your bank sent")
            if sha in shas:
                repeated.append(str(name))
                continue
            records += _cited(got, name, a.files)
            shas.append(sha)
        folder = _folder(Path(a.files[0]), a.out, "ap")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    result = ap_job.check(records, days=a.days, inputs={"files_sha256": shas})
    result["files_read_twice"] = repeated
    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(folder / "answers.csv", [ap_job.csv_row(x) for x in result["answers"]], ap_job.COLUMNS)
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(ap_job.summary(result))
        if repeated:
            print(f"- The same bytes were given more than once and read once: {', '.join(repeated)}.")
        print(f"Answers: {folder} (answers.csv and answers.jsonl: every payment and the lines it cites)")
    return 1 if result["counts"]["bank_changed"] or result["counts"]["duplicate"] else 0


def journal(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs journal",
        description="Journal entries for your books, from payouts proved gross to net. Payouts that do not tie are listed.",
    )
    parser.add_argument("recon", help="the processor's itemized payout reconciliation report (CSV)")
    parser.add_argument("payouts", nargs="?", help="the Payouts report (CSV); without it, the report's own payout rows")
    parser.add_argument(
        "--account",
        action="append",
        default=[],
        metavar="KEY=NAME",
        help=f'rename an account: {", ".join(journal_job.ACCOUNTS)} (for example fees="Merchant fees")',
    )
    parser.add_argument("--out", help="a new or empty folder for the entries (default: journal next to RECON)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    names: dict = {}
    for pair in a.account:
        key, _, name = pair.partition("=")
        if key not in journal_job.ACCOUNTS or not name.strip():
            print(
                f"quarter: --account {pair}: give KEY=NAME, KEY one of {', '.join(journal_job.ACCOUNTS)}",
                file=sys.stderr,
            )
            return 2
        names[key] = name.strip()
    try:
        recon, recon_sha = _read(Path(a.recon), "stripe")
        inputs = {"recon_sha256": recon_sha}
        payout_records = None
        if a.payouts:
            payout_records, payouts_sha = _read(Path(a.payouts), "stripe")
            if not any(r.type == "payout" for r in payout_records):
                raise Refused(f"no payouts in {Path(a.payouts).name}. {HINT_PAYOUTS}")
            inputs["payouts_sha256"] = payouts_sha
        folder = _folder(Path(a.recon), a.out, "journal")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    proved = gtn.prove(recon, payout_records, inputs)
    days = {r.source_id: r.occurred_on for r in (payout_records or recon) if r.type == "payout"}
    result = journal_job.build(proved, days, names)
    result["inputs"] = inputs
    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(folder / "journal.csv", result["lines"], journal_job.COLUMNS)
    table.write_csv(folder / "answers.csv", result["answers"], journal_job.ANSWER_COLUMNS)
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False, default=str))
    else:
        print(journal_job.summary(result))
        print(f"Entries: {folder} (journal.csv: debit and credit lines to import; answers.csv: every payout)")
    missed = result["rows_without_payout"] or result["rows_citing_no_payout"]["rows"]
    return 1 if result["counts"]["not_journaled"] or missed else 0


def flux(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs flux",
        description="What changed in the books this month? Each account against another month, with the entries behind it: up, down, new, stopped, or flipped (the activity changed sign).",
    )
    parser.add_argument(
        "books", nargs="+", help="one or more general ledger exports (CSV) that Quarter Ingest reads as books"
    )
    parser.add_argument("--month", help="the month to explain, YYYY-MM (default: the latest month in the books)")
    parser.add_argument("--against", help="the month to compare with, YYYY-MM (default: the month before)")
    parser.add_argument("--pct", type=float, default=10.0, help="flag a change of at least this percent (default 10)")
    parser.add_argument("--min", default="500", help="and of at least this amount, in major units (default 500)")
    parser.add_argument("--top", type=int, default=5, help="how many top movers to rank, 0 to 50 (default 5)")
    parser.add_argument("--out", help="a new or empty folder for the answers (default: flux next to the first file)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    _accounts_option(parser)
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    month_re = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
    for flag, value in (("--month", a.month), ("--against", a.against)):
        if value is not None and not month_re.fullmatch(value):
            print(f"quarter: {flag} {value}: give a month as YYYY-MM", file=sys.stderr)
            return 2
    try:
        floor = Decimal(a.min)
    except InvalidOperation:
        floor = Decimal(-1)
    if a.pct < 0 or not floor.is_finite() or floor < 0:
        print("quarter: --pct and --min must be zero or more", file=sys.stderr)
        return 2
    if not 0 <= a.top <= 50:
        print("quarter: --top must be from 0 to 50", file=sys.stderr)
        return 2
    try:
        items: list = []
        shas: list[str] = []
        for name in a.books:
            got, sha = _ledger(Path(name), a.accounts)
            items += _cited(got, name, a.books)
            shas.append(sha)
        try:
            result = flux_job.check(items, a.month, a.against, a.pct, floor, inputs={"files_sha256": shas}, top=a.top)
        except ValueError as e:
            raise Refused(str(e)) from None
        folder = _folder(Path(a.books[0]), a.out, "flux")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(folder / "answers.csv", [flux_job.csv_row(x) for x in result["answers"]], flux_job.COLUMNS)
    table.write_csv(folder / "movers.csv", [flux_job.mover_row(x) for x in result["movers"]], flux_job.MOVER_COLUMNS)
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(flux_job.summary(result))
        print(
            f"Answers: {folder} (answers.csv and answers.jsonl: every account and the entries behind each change; "
            "movers.csv: the accounts that moved most)"
        )
    return 1 if any(result["counts"][k] for k in flux_job.LOOK) else 0


def anomalies(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs anomalies",
        description="Which ledger entries would an auditor ask about? Duplicates, round amounts, weekend dates, rarely used accounts, amounts just under a limit.",
    )
    parser.add_argument(
        "books", nargs="+", help="one or more general ledger exports (CSV or .xlsx) that Quarter Ingest reads as books"
    )
    parser.add_argument(
        "--days",
        type=int,
        default=3,
        help="days within which the same amount to the same account is a duplicate (default 3)",
    )
    parser.add_argument(
        "--round",
        default="1000",
        help="an entry in whole thousands of at least this much is round (default 1000); a weak signal on its own, listed last",
    )
    parser.add_argument(
        "--rare",
        type=int,
        default=0,
        help="flag lines to an account used at most this many times (off by default; on a year's ledger try 2)",
    )
    parser.add_argument(
        "--rare-min", default="500", help="and a line to it of at least this much is flagged (default 500)"
    )
    parser.add_argument("--limit", help="an approval limit: entries within 2%% below it are flagged")
    parser.add_argument(
        "--out", help="a new or empty folder for the answers (default: anomalies next to the first file)"
    )
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    _accounts_option(parser)
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    amounts = {}
    for flag, value in (("--round", a.round), ("--rare-min", a.rare_min), ("--limit", a.limit)):
        if value is None:
            continue
        try:
            amounts[flag] = Decimal(value)
        except InvalidOperation:
            amounts[flag] = Decimal(-1)
        if not amounts[flag].is_finite() or amounts[flag] < 0:
            print(f"quarter: {flag} {value}: give an amount of zero or more", file=sys.stderr)
            return 2
    if a.days < 0 or a.rare < 0:
        print("quarter: --days and --rare must be zero or more", file=sys.stderr)
        return 2
    try:
        items: list = []
        shas: list[str] = []
        merged: list = []
        for name in a.books:
            got, sha = _ledger(Path(name), a.accounts)
            merged += ledger_head.merged(_head_of(got), Path(name).name)
            items += _cited(got, name, a.books)
            shas.append(sha)
        try:
            result = anomalies_job.check(
                items,
                days=a.days,
                round_major=amounts["--round"],
                rare=a.rare,
                rare_major=amounts["--rare-min"],
                limit_major=amounts.get("--limit"),
                inputs={"files_sha256": shas},
                merged=merged,
            )
        except ValueError as e:
            raise Refused(str(e)) from None
        folder = _folder(Path(a.books[0]), a.out, "anomalies")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(
        folder / "answers.csv", [anomalies_job.csv_row(x) for x in result["answers"]], anomalies_job.COLUMNS
    )
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(anomalies_job.summary(result))
        print(f"Answers: {folder} (answers.csv and answers.jsonl: every entry to ask about, and why)")
    return 1 if result["answers"] else 0


def _schedule_rows(path: Path) -> list[dict]:
    """The rows of a schedule you keep: a CSV with an `account` column, an `amount` (or `balance`) column, and the side
    each balance should be on, as a `side` column (debit or credit) or a `type` column (schedule.TYPES)."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.reader(fh))
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise Refused(f"{path.name}: cannot read the schedule as a CSV ({e})") from None
    head = [c.strip().casefold() for c in rows[0]] if rows else []
    amount = next((head.index(c) for c in ("amount", "balance") if c in head), None)
    if "account" not in head or amount is None:
        raise Refused(f"{path.name}: the schedule needs a header row with an `account` column and an `amount` column")
    side, kind = (head.index(c) if c in head else None for c in ("side", "type"))
    if side is None and kind is None:
        raise Refused(
            f"{path.name}: the schedule does not say which side each balance is on; add a `side` column (debit or "
            f"credit) or a `type` column ({', '.join(schedule_job.TYPES)})"
        )
    account, out = head.index("account"), []
    for n, row in enumerate(rows[1:], 2):
        if not any(c.strip() for c in row):
            continue
        name = row[account].strip() if len(row) > account else ""
        text = row[amount].strip() if len(row) > amount else ""
        digits = text.replace("$", "").replace(",", "").replace(" ", "")
        if digits.startswith("(") and digits.endswith(")"):
            digits = "-" + digits[1:-1]
        try:
            value = Decimal(digits)
        except InvalidOperation:
            value = Decimal("nan")
        if not name or not value.is_finite():
            raise Refused(f"{path.name} line {n}: needs an account and an amount; the amount reads {text!r}")
        said = row[side].strip().casefold() if side is not None and len(row) > side else ""
        typed = row[kind].strip().casefold() if kind is not None and len(row) > kind else ""
        want = said if said in schedule_job.SIDES else schedule_job.TYPES.get(typed) if not said else None
        if want is None:
            raise Refused(
                f"{path.name} line {n}: no side for this row; write debit or credit in a `side` column, or one of "
                f"{', '.join(schedule_job.TYPES)} in a `type` column"
            )
        out.append({"account": name, "amount": value, "side": want, "line": n})
    return out


def schedule(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs schedule",
        description="Does a schedule you keep (prepaids, accruals, fixed assets) tie to the ledger balance on one day?",
    )
    parser.add_argument(
        "books", nargs="+", help="one or more general ledger exports that Quarter Ingest reads as books"
    )
    parser.add_argument(
        "--schedule", required=True, help="the schedule: a CSV with `account`, `amount` and `side` (or `type`) columns"
    )
    parser.add_argument("--as-of", required=True, help="the day the schedule stands at, YYYY-MM-DD")
    parser.add_argument("--opening", help="the trial balance at the start, when the ledger does not begin at zero")
    parser.add_argument(
        "--out", help="a new or empty folder for the answers (default: schedule next to the first file)"
    )
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    _accounts_option(parser)
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        date.fromisoformat(a.as_of)
        ok = len(a.as_of) == 10
    except ValueError:
        ok = False
    if not ok:
        print(f"quarter: --as-of {a.as_of}: give a day as YYYY-MM-DD", file=sys.stderr)
        return 2
    try:
        items: list = []
        shas: list[str] = []
        for name in a.books:
            got, sha = _ledger(Path(name), a.accounts)
            items += _cited(got, name, a.books)
            shas.append(sha)
        rows = _schedule_rows(Path(a.schedule))
        inputs = {"files_sha256": shas, "schedule_sha256": hashlib.sha256(Path(a.schedule).read_bytes()).hexdigest()}
        opening = None
        if a.opening:
            opening, sha = _trial_balance(Path(a.opening))
            inputs["opening_sha256"] = sha
        try:
            result = schedule_job.check(items, rows, a.as_of, opening, Path(a.schedule).name, inputs)
        except ValueError as e:
            raise Refused(str(e)) from None
        folder = _folder(Path(a.books[0]), a.out, "schedule")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(folder / "answers.csv", [schedule_job.csv_row(x) for x in result["answers"]], schedule_job.COLUMNS)
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(schedule_job.summary(result))
        print(f"Answers: {folder} (answers.csv and answers.jsonl: every account on the schedule)")
    return 0 if result["counts"]["tied"] == len(result["answers"]) else 1


def _aging_file(path: Path, book: dict = aging_job.RECEIVABLES) -> tuple[list[dict], str]:
    """An aging summary's items and hash: receivables (aging_line) or payables (payable_aging_line)."""
    items, sha = _run(path, None)
    if not items or any((i.get("record") or {}).get("type") != book["record"] for i in items):
        raise Refused(
            f"{path.name}: not a {book['name']} Quarter Ingest reads (it needs Quarter Ingest {book['needs']} or "
            f"newer); give the {book['control']} aging summary your books software writes"
        )
    return items, sha


def aging(args: list[str]) -> int:
    return _aging_command(args, aging_job.RECEIVABLES)


def ap_aging(args: list[str]) -> int:
    return _aging_command(args, aging_job.PAYABLES)


def _aging_command(args: list[str], book: dict) -> int:
    who, control = book["who"], book["control"]
    payables = who == "vendor"
    parser = argparse.ArgumentParser(
        prog="quarter proofs " + ("ap-aging" if payables else "aging"),
        description=(f"Does the {book['name']} tie to the {control} account in the ledger, in total and by {who}?"),
        epilog=(
            f"Each ledger line's name (party) must match the aging's {who} name exactly. A name that differs only "
            f"by case, spacing or punctuation is another {who}: it comes out as aging_only beside ledger_only, never "
            "tied. A name map is planned."
        ),
    )
    parser.add_argument(
        "books", nargs="+", help="one or more general ledger exports that Quarter Ingest reads as books"
    )
    parser.add_argument(
        "--aging", required=True, help=f"the {control} aging summary export (QuickBooks CSV or Xero .xlsx)"
    )
    parser.add_argument("--account", required=True, help=f"the {control} control account, as the ledger names it")
    parser.add_argument("--opening", help="the trial balance at the start, when the ledger does not begin at zero")
    name = "ap-aging" if payables else "aging"
    parser.add_argument("--out", help=f"a new or empty folder for the answers (default: {name} next to the first file)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    _accounts_option(parser)
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        items: list = []
        shas: list[str] = []
        for file in a.books:
            got, sha = _ledger(Path(file), a.accounts)
            items += _cited(got, file, a.books)
            shas.append(sha)
        aged, aging_sha = _aging_file(Path(a.aging), book)
        inputs = {"files_sha256": shas, "aging_sha256": aging_sha}
        opening = None
        if a.opening:
            opening, sha = _trial_balance(Path(a.opening))
            inputs["opening_sha256"] = sha
        try:
            result = aging_job.check(items, aged, a.account, opening, Path(a.aging).name, inputs, book)
        except ValueError as e:
            raise Refused(str(e)) from None
        folder = _folder(Path(a.books[0]), a.out, name)
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(
        folder / "answers.csv", [aging_job.csv_row(x) for x in result["answers"]], aging_job.columns(result)
    )
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(aging_job.summary(result))
        print(f"Answers: {folder} (answers.csv and answers.jsonl: each currency's total, then every {who})")
    return 0 if all(x["kind"] in aging_job.TIED for x in result["answers"]) else 1


def _csv_rows(path: Path, what: str) -> tuple[list[str], list[list[str]]]:
    """A CSV you keep: its header, lower case, and its rows."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.reader(fh))
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise Refused(f"{path.name}: cannot read {what} as a CSV ({e})") from None
    if not rows:
        raise Refused(f"{path.name}: {what} is empty")
    return [c.strip().casefold() for c in rows[0]], rows[1:]


def _day(text: str) -> str | None:
    """A date as people write it in a register: YYYY-MM-DD or MM/DD/YYYY. None when it is neither."""
    text = text.strip()
    found = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if found:
        text = f"{found[3]}-{int(found[1]):02d}-{int(found[2]):02d}"
    try:
        return text if len(text) == 10 and date.fromisoformat(text) else None
    except ValueError:
        return None


def _payroll_register(path: Path) -> list[dict]:
    """The pay runs of a payroll register: a `pay_date` column, optionally `period_end`, and one column per component."""
    head, rows = _csv_rows(path, "the payroll register")
    if "pay_date" not in head:
        raise Refused(f"{path.name}: the payroll register needs a `pay_date` column and one column per component")
    dates = {c: head.index(c) for c in ("pay_date", "period_end") if c in head}
    parts = [(i, c) for i, c in enumerate(head) if c and c not in dates]
    if not parts or len({c for _, c in parts}) != len(parts):
        raise Refused(f"{path.name}: the payroll register needs component columns, each named once")
    out = []
    for n, row in enumerate(rows, 2):
        if not any(c.strip() for c in row):
            continue
        run: dict = {"line": n, "pay_date": None, "period_end": None, "amounts": {}}
        for name, i in dates.items():
            text = row[i].strip() if len(row) > i else ""
            run[name] = _day(text) if text else None
            if text and run[name] is None:
                raise Refused(f"{path.name} line {n}: {name} reads {text!r}; write a date as YYYY-MM-DD or MM/DD/YYYY")
        for i, name in parts:
            text = row[i].strip() if len(row) > i else ""
            digits = text.replace("$", "").replace(",", "").replace(" ", "")
            if digits.startswith("(") and digits.endswith(")"):
                digits = "-" + digits[1:-1]
            if not digits:
                raise Refused(f"{path.name} line {n}: the {name} amount is blank; a blank is not a zero, write 0")
            try:
                value = Decimal(digits)
            except InvalidOperation:
                value = Decimal("nan")
            if not value.is_finite():
                raise Refused(f"{path.name} line {n}: the {name} amount reads {text!r}")
            run["amounts"][name] = value
        out.append(run)
    return out


def _payroll_map(path: Path) -> list[dict]:
    """Which account and side each register component posts to: a CSV with `component`, `account` and `side` columns,
    and optionally `other_side` (blank, or `payments` on a credit component whose account is paid down)."""
    head, rows = _csv_rows(path, "the payroll map")
    if any(c not in head for c in ("component", "account", "side")):
        raise Refused(f"{path.name}: the payroll map needs `component`, `account` and `side` columns")
    at = {c: head.index(c) for c in ("component", "account", "side")}
    out = []
    for n, row in enumerate(rows, 2):
        if not any(c.strip() for c in row):
            continue
        got = {c: (row[i].strip() if len(row) > i else "") for c, i in at.items()}
        got["component"], got["side"] = got["component"].casefold(), got["side"].casefold()
        at_waiver = head.index("other_side") if "other_side" in head else None
        waiver = row[at_waiver].strip().casefold() if at_waiver is not None and len(row) > at_waiver else ""
        got["other_side"] = waiver or None
        if not got["component"] or not got["account"] or got["side"] not in payroll_job.SIDES:
            raise Refused(f"{path.name} line {n}: needs a component, an account and a side (debit or credit)")
        out.append(got)
    return out


def payroll(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs payroll",
        description="Does the payroll register tie to the ledger? Gross, each tax and net pay, each on its own.",
    )
    parser.add_argument(
        "books", nargs="+", help="one or more general ledger exports that Quarter Ingest reads as books"
    )
    parser.add_argument("--register", required=True, help="the payroll register: a CSV, one row per pay run")
    parser.add_argument("--map", required=True, help="a CSV of component, account and side (debit or credit)")
    parser.add_argument("--from", dest="start", required=True, help="the first day of the period, YYYY-MM-DD")
    parser.add_argument("--to", dest="end", required=True, help="the last day of the period, YYYY-MM-DD")
    parser.add_argument(
        "--by",
        choices=payroll_job.BY,
        default="pay_date",
        help="the date that places a pay run in the period (default pay_date)",
    )
    parser.add_argument("--out", help="a new or empty folder for the answers (default: payroll next to the first file)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    _accounts_option(parser)
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    for flag, value in (("--from", a.start), ("--to", a.end)):
        if _day(value) != value:
            print(f"quarter: {flag} {value}: give a day as YYYY-MM-DD", file=sys.stderr)
            return 2
    try:
        items: list = []
        shas: list[str] = []
        for name in a.books:
            got, sha = _ledger(Path(name), a.accounts)
            items += _cited(got, name, a.books)
            shas.append(sha)
        runs, mapping = _payroll_register(Path(a.register)), _payroll_map(Path(a.map))
        inputs = {
            "files_sha256": shas,
            "register_sha256": hashlib.sha256(Path(a.register).read_bytes()).hexdigest(),
            "map_sha256": hashlib.sha256(Path(a.map).read_bytes()).hexdigest(),
        }
        try:
            result = payroll_job.check(items, runs, mapping, a.start, a.end, a.by, Path(a.register).name, inputs)
        except ValueError as e:
            raise Refused(str(e)) from None
        folder = _folder(Path(a.books[0]), a.out, "payroll")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(folder / "answers.csv", [payroll_job.csv_row(x) for x in result["answers"]], payroll_job.COLUMNS)
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(payroll_job.summary(result))
        print(f"Answers: {folder} (answers.csv and answers.jsonl: every component of the register)")
    return 0 if result["counts"]["tied"] == len(result["answers"]) else 1


def _w9_names(path: Path) -> list[str]:
    """The vendor names in a W-9 list: a CSV you keep, with a header naming a `vendor` (or `name`) column."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.reader(fh))
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise Refused(f"{path.name}: cannot read the W-9 list as a CSV ({e})") from None
    head = [c.strip().casefold() for c in rows[0]] if rows else []
    col = next((head.index(c) for c in ("vendor", "name") if c in head), None)
    if col is None:
        raise Refused(f"{path.name}: the W-9 list needs a header row with a `vendor` or `name` column")
    return [r[col].strip() for r in rows[1:] if len(r) > col and r[col].strip()]


def vendors_1099(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="quarter proofs 1099",
        description="Which vendors were paid at or over the threshold this year, and which have no W-9 on your list?",
    )
    parser.add_argument(
        "books", nargs="+", help="one or more general ledger exports that Quarter Ingest reads as books"
    )
    parser.add_argument("--year", required=True, help="the calendar year, YYYY")
    parser.add_argument(
        "--threshold",
        required=True,
        help="the reporting threshold in major units; it is set by law and changes, so it is yours to give",
    )
    parser.add_argument("--w9", help="a CSV of the vendors with a W-9 on file, with a `vendor` or `name` column")
    parser.add_argument(
        "--card-account",
        action="append",
        default=[],
        help="an account in your books that pays by card or through a payment processor; repeat for more",
    )
    parser.add_argument("--out", help="a new or empty folder for the answers (default: 1099 next to the first file)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON instead of the summary")
    _accounts_option(parser)
    try:
        a = parser.parse_args(args)
    except SystemExit as e:
        return 2 if e.code else 0
    if not re.fullmatch(r"\d{4}", a.year):
        print(f"quarter: --year {a.year}: give a calendar year, YYYY", file=sys.stderr)
        return 2
    try:
        threshold = Decimal(a.threshold)
    except InvalidOperation:
        threshold = Decimal(-1)
    if not threshold.is_finite() or threshold <= 0:
        print(f"quarter: --threshold {a.threshold}: give an amount above zero", file=sys.stderr)
        return 2
    try:
        items: list = []
        shas: list[str] = []
        for name in a.books:
            got, sha = _ledger(Path(name), a.accounts)
            items += _cited(got, name, a.books)
            shas.append(sha)
        inputs = {"files_sha256": shas}
        names = None
        if a.w9:
            names = _w9_names(Path(a.w9))
            inputs["w9_sha256"] = hashlib.sha256(Path(a.w9).read_bytes()).hexdigest()
        try:
            result = vendors_job.check(items, a.year, threshold, names, a.card_account, inputs)
        except ValueError as e:
            raise Refused(str(e)) from None
        folder = _folder(Path(a.books[0]), a.out, "1099")
    except Refused as e:
        print(f"quarter: {e}", file=sys.stderr)
        return 2

    folder.mkdir(parents=True, exist_ok=True)
    table.write_csv(folder / "answers.csv", [vendors_job.csv_row(x) for x in result["answers"]], vendors_job.COLUMNS)
    (folder / "answers.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in result["answers"]),
        encoding="utf-8",
    )
    if a.json:
        print(json.dumps(result, indent=1, sort_keys=False))
    else:
        print(vendors_job.summary(result))
        print(f"Answers: {folder} (answers.csv and answers.jsonl: every vendor, with the rows behind its total)")
    c = result["counts"]
    return 1 if c["over"] + c["no_w9"] + c["mixed_currency"] + c["undated"] or result["unnamed_payments"] else 0


def main(args: list[str]) -> int:
    """Quarter Proofs: one job per subcommand."""
    jobs = {
        "payouts": payouts,
        "gross-to-net": gross_to_net,
        "webhooks": webhooks_job,
        "recurring": recurring,
        "spend": spend,
        "books-bank": books_bank,
        "feed": feed,
        "tie-out": tie_out,
        "close": close,
        "verify-pack": verify_pack,
        "ap": ap,
        "journal": journal,
        "flux": flux,
        "anomalies": anomalies,
        "1099": vendors_1099,
        "schedule": schedule,
        "payroll": payroll,
        "aging": aging,
        "ap-aging": ap_aging,
        "review": review,
        "after-close": after_close,
        "cash": cash,
    }
    if args and args[0] == "--version":
        print(f"quarter-proofs {VERSION}")
        return 0
    if not args or args[0] not in jobs:
        print(
            "usage: quarter proofs payouts PAYOUTS.csv BANK [--out DIR]\n"
            "       quarter proofs gross-to-net RECON.csv [PAYOUTS.csv] [BANK.csv] [--out DIR]\n"
            "       quarter proofs webhooks EVENTS LOG [--as-of TIME] [--out DIR]\n"
            "       quarter proofs recurring FILE... [--out DIR] [--fees FILE] [--json]\n"
            "       quarter proofs spend FILE... [--rules FILE] [--month YYYY-MM] [--out DIR] [--json]\n"
            "       quarter proofs books-bank BOOKS.csv BANK... --account NAME [--days N] [--out DIR] [--json]\n"
            "       quarter proofs feed BOOKS.csv BANK... --account NAME [--days N] [--gap N] [--out DIR] [--json]\n"
            "       quarter proofs tie-out BOOKS... --trial-balance TB [--opening TB] [--out DIR] [--json]\n"
            "       quarter proofs close FOLDER --month YYYY-MM [--account NAME] [--out DIR] [--json]\n"
            "       quarter proofs verify-pack PACK [--json]\n"
            "       quarter proofs ap FILE... [--days N] [--out DIR] [--json]\n"
            "       quarter proofs journal RECON.csv [PAYOUTS.csv] [--account KEY=NAME]... [--out DIR] [--json]\n"
            "       quarter proofs flux BOOKS... [--month YYYY-MM] [--against YYYY-MM] [--pct N] [--min AMOUNT] [--top N] [--out DIR] [--json]\n"
            "       quarter proofs anomalies BOOKS... [--days N] [--round AMOUNT] [--rare N] [--rare-min AMOUNT] [--limit AMOUNT] [--out DIR] [--json]\n"
            "       quarter proofs 1099 BOOKS... --year YYYY --threshold AMOUNT [--w9 FILE] [--card-account NAME]... [--out DIR] [--json]\n"
            "       quarter proofs schedule BOOKS... --schedule FILE --as-of YYYY-MM-DD [--opening TB] [--out DIR] [--json]\n"
            "       quarter proofs payroll BOOKS... --register FILE --map FILE --from DAY --to DAY [--by pay_date|period_end] [--out DIR] [--json]\n"
            "       quarter proofs aging BOOKS... --aging FILE --account NAME [--opening TB] [--out DIR] [--json]\n"
            "       quarter proofs ap-aging BOOKS... --aging FILE --account NAME [--opening TB] [--out DIR] [--json]\n"
            "       quarter proofs review TB [--suspense NAME] [--undeposited NAME] [--opening NAME] [--out DIR] [--json]\n"
            "       quarter proofs after-close CLOSED_TB LATER_TB [--out DIR] [--json]\n"
            "       quarter proofs cash BOOKS... --bank FILE... --account NAME --from YYYY-MM --to YYYY-MM [--opening AMOUNT] [--map FILE | --accounts FILE] [--classify FILE] [--tax FILE] [--fiscal-year-end MM] [--out DIR] [--json]\n"
            "       quarter proofs --version",
            file=sys.stderr,
        )
        return 2
    return jobs[args[0]](args[1:])


if __name__ == "__main__":
    # Standalone: `python -m quarter.proofs JOB ...` runs the same jobs, with the same arguments and output, as
    # `quarter proofs JOB ...`. The `quarter` command routes here unchanged (quarter.cli: "proofs" -> proofs.main).
    raise SystemExit(main(sys.argv[1:]))
