# SPDX-License-Identifier: Apache-2.0
"""Is the month ready to close? Every check that applies to one folder of files, in one pack.

The pack runs the checks Quarter Proofs already has, on the files it finds, and writes one index beside their answers:

  tie-out     the ledger against the trial balance (needs a ledger and one trial balance, or an opening and a closing).
  books-bank  the bank account in the ledger against the bank statements (needs both, and --account).
  feed        feed gaps and entries posted twice in that account (the same inputs).
  flux        each account this month against the month before (needs ledger lines in both months).
  anomalies   the month's ledger entries a reviewer would ask about (needs ledger lines in the month).
  payouts     did every processor payout reach the bank (needs a payouts report and a bank statement).
  gross-to-net  does each payout equal the itemized rows that make it up (needs the reconciliation report).

Each check ends in one of three states. `clear`: it ran and found nothing to look at. `review`: it ran and has
answers to look at; its count is in the index and its answers are in its own folder. `not_run`: an input is missing
or the job refused it, with the reason. A check that did not run is never shown as clear.

Tie-out, books-bank and feed are blocking: the month is ready only when all three ran and are clear. A blocking check
speaks for the month only when its files reach into it: tie-out needs a closing trial balance dated on the month's
last day, and books-bank and feed need a bank line dated in the month. Files that stop before the month (or start after it) leave
those checks not run, so November's files never make March ready. Flux,
anomalies, payouts and gross-to-net are advisory: they inform a reviewer and never block, but their answers are counted and always shown, so a
ready month with advisory answers says how many there are to look at. Nothing is recomputed here: each number is the job's own. The log names every file by its
SHA-256 and what it was read as, and every file the pack could not use. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from decimal import Decimal

from quarter.nickel import anomalies, books_bank, feed, flux, gross_to_net, payouts, tie_out

FORMAT = "quarter-proofs-close/1"
CHECKS = ("tie-out", "books-bank", "feed", "flux", "anomalies", "payouts", "gross-to-net")
LEDGER_CHECKS = CHECKS[:5]
PAYOUT_LOOK = ("late", "short", "over", "missing", "not_proved", "failed")
_PAYOUT_ID = re.compile(r"^po_[A-Za-z0-9]+$")
STATES = ("clear", "review", "not_run")
BLOCKING = ("tie-out", "books-bank", "feed")
COLUMNS = ("check", "blocking", "state", "to_review", "headline", "reason", "inputs", "answers")
MODULES = {
    "tie-out": tie_out,
    "books-bank": books_bank,
    "feed": feed,
    "flux": flux,
    "anomalies": anomalies,
    "payouts": payouts,
    "gross-to-net": gross_to_net,
}


def _last_day(month: str) -> str:
    """The last day of a YYYY-MM month, as YYYY-MM-DD."""
    year, mon = int(month[:4]), int(month[5:7])
    nxt = date(year + mon // 12, mon % 12 + 1, 1)
    return (nxt - timedelta(days=1)).isoformat()


def _types(items: list) -> set:
    return {(i.get("record") or {}).get("type") for i in items}


def sort(files: list) -> dict:
    """Each file by what it holds: (name, sha256, items or None, why). One role per file, or it is set aside."""
    out: dict = {"ledger": [], "trial_balance": [], "bank": [], "payouts": [], "recon": [], "unused": []}
    for name, sha, items, why in sorted(files, key=lambda f: f[0]):
        entry = {"file": name, "sha256": sha, "records": len(items or []), "items": items or []}
        types, kinds = _types(items or []), {i.get("kind") for i in items or []}
        if items is None:
            out["unused"].append({**entry, "role": "unused", "why": why or "Quarter Ingest could not read it"})
        elif "ledger_line" in types and types <= {"ledger_line", "opening_balance_line"}:
            # A ledger may state its accounts' opening balances (Xero's Account Transactions): still one ledger.
            out["ledger"].append({**entry, "role": "ledger"})
        elif types == {"trial_balance_line"}:
            out["trial_balance"].append({**entry, "role": "trial_balance"})
        elif items and kinds <= {"bank-file", "csv"} and "bill_payment" not in types:
            out["bank"].append({**entry, "role": "bank"})
        elif kinds == {"stripe"} and types == {"payout"}:
            out["payouts"].append({**entry, "role": "payouts"})
        elif kinds == {"stripe"} and "payout" in types:
            out["recon"].append({**entry, "role": "recon"})
        else:
            out["unused"].append(
                {**entry, "role": "unused", "why": "no check in the close pack uses this kind of file yet"}
            )
    return out


def unchecked(result: dict, month: str) -> int:
    """The bank account's books lines in the month that no bank line was looked for: dated outside the bank files, or
    not dated at all. A month whose statement stops on the 15th is not reconciled, however clean the first half."""
    return sum(1 for b in result.get("outside", []) if b["day"][:7] == month) + result.get("books_undated", 0)


def _to_review(check: str, result: dict, month: str) -> int:
    if check == "tie-out":
        # An account whose periods differ is not tied, so it is never clear.
        c = result["counts"]
        return c["explained"] + c["differs"] + c.get("periods_differ", 0) + c.get("not_proved", 0)
    if check == "books-bank":
        return result["counts"]["books_only"] + result["counts"]["bank_only"] + unchecked(result, month)
    if check == "feed":
        return len(result["answers"]) + unchecked(result, month)
    if check == "flux":
        return sum(1 for a in result["answers"] if a["kind"] != "steady")
    if check == "payouts":
        return sum(result["counts"][s] for s in PAYOUT_LOOK)
    if check == "gross-to-net":
        off = sum(1 for a in result["answers"] if a["status"] in ("off", "not_proved"))
        return off + len(result["rows_without_payout"])
    return len(result["answers"])


def run(
    files: list,
    month: str,
    account: str | None,
    bank_records,
    days: int = 3,
    gap: int = 3,
    one_sided: list | None = None,
    merged: list | None = None,
    no_opening: list | None = None,
) -> dict:
    """The pack for one month. `bank_records(items)` turns bank items into the readers' records. `one_sided`, `merged`
    and `no_opening` come from the ledgers' head lines (ledger_head), for the tie-out and anomalies."""
    found = sort(files)
    ledger = [i for f in found["ledger"] for i in f["items"]]
    bank = [i for f in found["bank"] for i in f["items"]]
    ledger_files = [f["file"] for f in found["ledger"]]
    bank_files = [f["file"] for f in found["bank"]]
    in_month = [i for i in ledger if str((i.get("record") or {}).get("day") or "")[:7] == month]
    balances = []
    for f in found["trial_balance"]:
        days_ = {str((i.get("record") or {}).get("as_of"))[:10] for i in f["items"]}
        balances.append((min(days_), f))
    balances.sort(key=lambda b: (b[0], b[1]["file"]))

    def not_run(reason: str, inputs: list) -> dict:
        return {"state": "not_run", "reason": reason, "inputs": inputs, "result": None}

    def attempt(check: str, inputs: list, call) -> dict:
        try:
            result = call()
        except ValueError as e:
            return not_run(str(e), inputs)
        n = _to_review(check, result, month)
        return {"state": "review" if n else "clear", "reason": None, "inputs": inputs, "result": result, "to_review": n}

    done: dict = {}
    names = [f["file"] for _, f in balances]
    paid = [i for f in found["payouts"] for i in f["items"]]
    recon = [i for f in found["recon"] for i in f["items"]]
    paid_files = [f["file"] for f in found["payouts"]]
    recon_files = [f["file"] for f in found["recon"]]
    hashes = {f["file"]: f["sha256"] for role in found.values() for f in role}

    def sums(names: list) -> dict:
        return {"files_sha256": [hashes[n] for n in names]}

    bad_id = any(not _PAYOUT_ID.match(str((i.get("record") or {}).get("external_id") or "")) for i in paid)
    if not paid:
        done["payouts"] = not_run("no processor payouts report in the folder", bank_files)
    elif not bank:
        done["payouts"] = not_run("no bank statement in the folder", paid_files)
    elif bad_id:
        done["payouts"] = not_run("a payouts report holds a row whose id is not a payout id (po_...)", paid_files)
    else:
        using = paid_files + bank_files
        done["payouts"] = attempt(
            "payouts", using, lambda: payouts.tie(bank_records(paid), bank_records(bank), sums(using))
        )
    if not recon:
        done["gross-to-net"] = not_run("no itemized payout reconciliation report in the folder", paid_files)
    else:
        using = recon_files + paid_files
        done["gross-to-net"] = attempt(
            "gross-to-net",
            using,
            lambda: gross_to_net.prove(bank_records(recon), bank_records(paid) if paid else None, sums(using)),
        )
    if not ledger:
        for check in LEDGER_CHECKS:
            done[check] = not_run("no general ledger export in the folder", [])
    else:
        if not balances:
            done["tie-out"] = not_run("no trial balance in the folder", ledger_files)
        elif balances[-1][0] != _last_day(month):
            done["tie-out"] = not_run(
                f"the closing trial balance stands at {balances[-1][0]}, not at {_last_day(month)}, the last day of "
                f"{month}; give the one for {month}'s close",
                names,
            )
        elif len(balances) > 2:
            done["tie-out"] = not_run(
                "more than two trial balances in the folder; keep the opening and the closing one", names
            )
        elif len(balances) == 2 and balances[0][0] == balances[1][0]:
            done["tie-out"] = not_run("two trial balances stand at the same day", names)
        else:
            closing = balances[-1][1]["items"]
            opening = balances[0][1]["items"] if len(balances) == 2 else None
            done["tie-out"] = attempt(
                "tie-out",
                ledger_files + names,
                lambda: tie_out.check(
                    ledger, closing, opening, one_sided=one_sided, merged=merged, no_opening=no_opening
                ),
            )
        known = [n for n, _ in books_bank.accounts(ledger)]
        bank_days = sorted(
            str((i.get("record") or {}).get("occurred_at") or (i.get("record") or {}).get("day") or "")[:10]
            for i in bank
        )
        if not bank:
            why = "no bank statement in the folder"
        elif not any(d[:7] == month for d in bank_days):
            why = (
                f"the bank files have no line in {month} (they run {bank_days[0]} to {bank_days[-1]}), so they do not "
                f"show the month; give the statement for {month}"
            )
        elif not account:
            why = "name the bank account with --account"
        elif account not in known:
            why = "the ledger has no account of that name"
        else:
            why = None
        for check, module in (("books-bank", books_bank), ("feed", feed)):
            if why:
                done[check] = not_run(why, ledger_files + bank_files)
                continue
            records = bank_records(bank)
            kwargs = {"days": days, "gap": gap} if check == "feed" else {"days": days}
            done[check] = attempt(
                check, ledger_files + bank_files, lambda m=module, k=kwargs, r=records: m.check(ledger, r, account, **k)
            )
        done["flux"] = attempt("flux", ledger_files, lambda: flux.check(ledger, month, None, 10.0, Decimal(500), top=5))
        if in_month:
            done["anomalies"] = attempt("anomalies", ledger_files, lambda: anomalies.check(in_month, merged=merged))
        else:
            done["anomalies"] = not_run(f"the ledger has no line in {month}", ledger_files)

    checks = []
    for check in CHECKS:
        d = done[check]
        result = d["result"]
        checks.append(
            {
                "check": check,
                "blocking": check in BLOCKING,
                "state": d["state"],
                "to_review": d.get("to_review", 0) if result else None,
                "headline": MODULES[check].summary(result).split("\n")[0] if result else None,
                "reason": d["reason"],
                "inputs": d["inputs"],
                "answers": f"{check}/answers.csv" if result else None,
                "result": result,
            }
        )
    log = [{k: f[k] for k in ("file", "sha256", "role", "records")} | ({"why": f["why"]} if "why" in f else {})
           for role in ("ledger", "trial_balance", "bank", "payouts", "recon", "unused") for f in found[role]]  # fmt: skip
    return {
        "format": FORMAT,
        "month": month,
        "account": account,
        "ready": all(c["state"] == "clear" for c in checks if c["blocking"]),
        "advisory_to_review": sum(c["to_review"] or 0 for c in checks if not c["blocking"]),
        "advisory_not_run": sum(1 for c in checks if not c["blocking"] and c["state"] == "not_run"),
        "counts": {s: sum(1 for c in checks if c["state"] == s) for s in STATES},
        "checks": checks,
        "files": log,
    }


def index_row(c: dict) -> dict:
    return {**{k: c[k] for k in COLUMNS}, "inputs": "; ".join(c["inputs"])}


SEAL_FORMAT = "quarter-proofs-close-seal/1"


def seal(pack: dict, sums: bytes) -> dict:
    """What a signature over the pack should cover, small enough to sign: the verdict and the SHA-256 of SHA256SUMS,
    which lists every other file of the pack by its own hash. The seal is the one file SHA256SUMS does not list,
    since it is written after it and names it. Quarter Proofs signs nothing; Quarter Receipts signs this file."""
    return {
        "format": SEAL_FORMAT,
        "month": pack["month"],
        "ready": pack["ready"],
        "counts": pack["counts"],
        "files": len(sums.splitlines()),
        "sha256sums": hashlib.sha256(sums).hexdigest(),
        "inputs": sorted({f["sha256"] for f in pack["files"]}),
    }


OUTSIDE_SUMS = ("SHA256SUMS", "seal.json")  # the two files SHA256SUMS cannot list: itself, and the seal that names it


def verify(files: dict, sums: bytes | None, sealed: dict | None) -> list:
    """Every way a pack on disk no longer matches what was written, as plain sentences; empty when it is whole.

    `files` is every file under the pack folder by its POSIX path, as bytes. A file changed, missing or added since
    the pack was made is a problem; so is a seal that names another SHA256SUMS. A pack with no seal (made before
    seals existed) is checked against SHA256SUMS alone, and that is said."""
    if sums is None:
        return ["no SHA256SUMS: this is not a close pack"]
    problems, listed = [], {}
    for n, raw in enumerate(sums.decode("utf-8", "replace").splitlines(), 1):
        digest, sep, name = raw.partition("  ")
        if not sep or not re.fullmatch(r"[0-9a-f]{64}", digest) or not name or name in listed:
            problems.append(f"SHA256SUMS line {n} is not one hash and one new file name")
            continue
        if name in OUTSIDE_SUMS or name.startswith("/") or ".." in name.split("/"):
            problems.append(f"SHA256SUMS line {n} names a path a pack never holds")
            continue
        listed[name] = digest
    for name, digest in listed.items():
        if name not in files:
            problems.append(f"{name}: listed in SHA256SUMS and missing from the pack")
        elif hashlib.sha256(files[name]).hexdigest() != digest:
            problems.append(f"{name}: changed since the pack was made")
    for name in sorted(set(files) - set(listed) - set(OUTSIDE_SUMS)):
        problems.append(f"{name}: in the pack folder and not listed in SHA256SUMS")
    if sealed is None:
        problems.append("no seal.json: the pack was made before seals, or its seal was removed")
    elif not isinstance(sealed, dict) or sealed.get("format") != SEAL_FORMAT:
        problems.append("seal.json is not a close pack seal")
    else:
        if sealed.get("sha256sums") != hashlib.sha256(sums).hexdigest():
            problems.append("seal.json names another SHA256SUMS than the one in the pack")
        if sealed.get("files") != len(sums.splitlines()):
            problems.append("seal.json counts another number of files than SHA256SUMS lists")
        # The verdict lives in index.json, which SHA256SUMS covers. A seal that says otherwise has been edited.
        try:
            index = json.loads(files["index.json"])
        except (KeyError, ValueError):
            index = None
        if not isinstance(index, dict):
            pass  # said once, below, where the index is checked against itself
        elif "index.json" not in listed:
            problems.append("index.json is not listed in SHA256SUMS, so nothing holds the verdict in place")
        elif any(sealed.get(k) != index.get(k) for k in ("month", "ready", "counts")):
            problems.append("seal.json states another month, verdict or count than index.json")
        elif sealed.get("inputs") != sorted({f["sha256"] for f in index.get("files", [])}):
            problems.append("seal.json lists other input files than index.json")
    problems += _index_problems(files)
    return problems


def _index_problems(files: dict) -> list:
    """Where index.json disagrees with itself. The blocking checks are the code's own (BLOCKING), not the index's
    flag: an index that marks tie-out as advisory, or leaves it out, cannot make a month ready."""
    try:
        index = json.loads(files["index.json"])
    except (KeyError, ValueError):
        return ["index.json is missing or unreadable"]
    checks = index.get("checks") if isinstance(index, dict) else None
    if not isinstance(checks, list) or not all(isinstance(c, dict) for c in checks):
        return ["index.json holds no list of checks"]
    states = [c.get("state") for c in checks]
    problems = []
    for name in BLOCKING:
        rows = [c for c in checks if c.get("check") == name]
        if len(rows) != 1:
            problems.append(f"index.json holds the blocking check {name} {len(rows)} time(s), not once")
        elif rows[0].get("blocking") is not True:
            problems.append(f"index.json marks {name} as not blocking; it always blocks")
    clear = all(any(c.get("check") == name and c.get("state") == "clear" for c in checks) for name in BLOCKING)
    if index.get("ready") is not clear:
        problems.append("index.json's verdict is not what its blocking checks add up to")
    if index.get("counts") != {s: states.count(s) for s in STATES}:
        problems.append("index.json's counts are not what its checks add up to")
    return problems


def summary(pack: dict) -> str:
    n = pack["counts"]
    head = (
        f"Close pack for {pack['month']}: {n['clear']} check(s) clear, {n['review']} to review, {n['not_run']} not run."
    )
    if not pack["ready"]:
        head += " Not ready to close: a blocking check is not clear."
    else:
        extra = []
        if pack["advisory_to_review"]:
            extra.append(f"{pack['advisory_to_review']} advisory item(s) to look at")
        if pack["advisory_not_run"]:
            extra.append(f"{pack['advisory_not_run']} advisory check(s) not run")
        head += " Ready to close" + (", " + " and ".join(extra) if extra else "") + "."
    lines = [head]
    for c in pack["checks"]:
        label = f"{c['check']} ({'blocking' if c['blocking'] else 'advisory'})"
        if c["state"] == "not_run":
            lines.append(f"- {label}: not run: {c['reason']}")
        elif c["state"] == "review":
            lines.append(f"- {label}: {c['to_review']} to review. {c['headline']}")
        else:
            lines.append(f"- {label}: clear. {c['headline']}")
    unused = [f for f in pack["files"] if f["role"] == "unused"]
    for f in unused:
        lines.append(f"- not used: {f['file']}: {f['why']}")
    return "\n".join(lines)
