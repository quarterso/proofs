# SPDX-License-Identifier: Apache-2.0
"""Is the month ready to close? Every check that applies to one folder of files, in one pack.

The pack runs the checks Quarter Proofs already has, on the files it finds, and writes one index beside their answers:

  tie-out     the ledger against the trial balance (needs a ledger and one trial balance, or an opening and a closing).
  books-bank  the bank account in the ledger against the bank statements (needs both, and --account).
  feed        feed gaps and entries posted twice in that account (the same inputs).
  flux        each account this month against the month before (needs ledger lines in both months).
  anomalies   the month's ledger entries a reviewer would ask about (needs ledger lines in the month).

Each check ends in one of three states. `clear`: it ran and found nothing to look at. `review`: it ran and has
answers to look at; its count is in the index and its answers are in its own folder. `not_run`: an input is missing
or the job refused it, with the reason. A check that did not run is never shown as clear.

Tie-out, books-bank and feed are blocking: the month is ready only when all three ran and are clear. Flux and
anomalies are advisory: they inform a reviewer and never block, but their answers are counted and always shown, so a
ready month with advisory answers says how many there are to look at. Nothing is recomputed here: each number is the job's own. The log names every file by its
SHA-256 and what it was read as, and every file the pack could not use. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

from decimal import Decimal

from quarter.nickel import anomalies, books_bank, feed, flux, tie_out

FORMAT = "quarter-proofs-close/1"
CHECKS = ("tie-out", "books-bank", "feed", "flux", "anomalies")
STATES = ("clear", "review", "not_run")
BLOCKING = ("tie-out", "books-bank", "feed")
COLUMNS = ("check", "blocking", "state", "to_review", "headline", "reason", "inputs", "answers")
MODULES = {"tie-out": tie_out, "books-bank": books_bank, "feed": feed, "flux": flux, "anomalies": anomalies}


def _types(items: list) -> set:
    return {(i.get("record") or {}).get("type") for i in items}


def sort(files: list) -> dict:
    """Each file by what it holds: (name, sha256, items or None, why). One role per file, or it is set aside."""
    out: dict = {"ledger": [], "trial_balance": [], "bank": [], "unused": []}
    for name, sha, items, why in sorted(files, key=lambda f: f[0]):
        entry = {"file": name, "sha256": sha, "records": len(items or []), "items": items or []}
        types, kinds = _types(items or []), {i.get("kind") for i in items or []}
        if items is None:
            out["unused"].append({**entry, "role": "unused", "why": why or "Quarter Ingest could not read it"})
        elif types == {"ledger_line"}:
            out["ledger"].append({**entry, "role": "ledger"})
        elif types == {"trial_balance_line"}:
            out["trial_balance"].append({**entry, "role": "trial_balance"})
        elif items and kinds <= {"bank-file", "csv"} and "bill_payment" not in types:
            out["bank"].append({**entry, "role": "bank"})
        else:
            out["unused"].append(
                {**entry, "role": "unused", "why": "no check in the close pack uses this kind of file yet"}
            )
    return out


def _to_review(check: str, result: dict) -> int:
    if check == "tie-out":
        return result["counts"]["explained"] + result["counts"]["differs"]
    if check == "books-bank":
        return result["counts"]["books_only"] + result["counts"]["bank_only"]
    if check == "flux":
        return sum(1 for a in result["answers"] if a["kind"] != "steady")
    return len(result["answers"])


def run(files: list, month: str, account: str | None, bank_records, days: int = 3, gap: int = 3) -> dict:
    """The pack for one month. `bank_records(items)` turns bank items into the readers' records."""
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
        n = _to_review(check, result)
        return {"state": "review" if n else "clear", "reason": None, "inputs": inputs, "result": result, "to_review": n}

    done: dict = {}
    names = [f["file"] for _, f in balances]
    if not ledger:
        for check in CHECKS:
            done[check] = not_run("no general ledger export in the folder", [])
    else:
        if not balances:
            done["tie-out"] = not_run("no trial balance in the folder", ledger_files)
        elif len(balances) > 2:
            done["tie-out"] = not_run(
                "more than two trial balances in the folder; keep the opening and the closing one", names
            )
        elif len(balances) == 2 and balances[0][0] == balances[1][0]:
            done["tie-out"] = not_run("two trial balances stand at the same day", names)
        else:
            closing = balances[-1][1]["items"]
            opening = balances[0][1]["items"] if len(balances) == 2 else None
            done["tie-out"] = attempt("tie-out", ledger_files + names, lambda: tie_out.check(ledger, closing, opening))
        known = [n for n, _ in books_bank.accounts(ledger)]
        if not bank:
            why = "no bank statement in the folder"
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
            done["anomalies"] = attempt("anomalies", ledger_files, lambda: anomalies.check(in_month))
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
           for role in ("ledger", "trial_balance", "bank", "unused") for f in found[role]]  # fmt: skip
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
