# SPDX-License-Identifier: Apache-2.0
"""The Quarter Proofs answer table and its CSV writer. Standard library only.

One flat row per answer (payouts, or gross-to-net), with the file lines it rests on, and a CSV writer that guards
against spreadsheet formulas and writes atomically. This is Proofs' own output format: the columns, the row shapes
and the formula guard are the answer contract. Moved here verbatim from the pipeline so Proofs owns its output and
depends on no other tool (Quarter Flows vendors this module for its own CSV output).
"""

from __future__ import annotations

import csv
import io
import os

COLUMNS = (
    "payout_id",
    "amount_minor",
    "currency",
    "expected_arrival",
    "status",
    "rule",
    "business_days_late",
    "bank_date",
    "bank_amount_minor",
    "bank_currency",
    "bank_reference",
    "bank_where",
    "payout_line",
    "processor_status",
    "why",
    "arrival_from",
    "record_status",
    "signals_disagree",
)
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


def rows(result: dict) -> list[dict]:
    """One flat row per payout answer, with the lines it came from."""
    out = []
    for a in result["answers"]:
        bank = a["bank"] or {}
        out.append(
            {
                "payout_id": a["payout_id"],
                "amount_minor": a["amount_minor"],
                "currency": a["currency"],
                "expected_arrival": a["expected_arrival"],
                "status": a["status"],
                "rule": a["rule"],
                "business_days_late": a["business_days_late"],
                "bank_date": bank.get("date"),
                "bank_amount_minor": bank.get("amount_minor"),
                "bank_currency": bank.get("currency"),
                "bank_reference": bank.get("reference"),
                "bank_where": bank.get("where"),
                "payout_line": a["payout_line"],
                "processor_status": a["processor_status"],
                "why": a["why"],
                "arrival_from": a["arrival_from"],
                "record_status": a["record_status"],
                "signals_disagree": a["signals_disagree"],
            }
        )
    return out


def gtn_rows(result: dict) -> list[dict]:
    """One flat row per gross-to-net answer, then the rows whose payout the report does not hold, each naming its
    file lines."""
    lines = result.get("lines", {})
    out = [{**a, "lines": "; ".join(lines.get(a["payout_id"], []))} for a in result["answers"]]
    for g in result.get("rows_without_payout", []):
        out.append(
            {
                "payout_id": g["payout_id"],
                "currency": g["currency"],
                "payout_minor": None,
                "charges_minor": g["charges_minor"],
                "refunds_minor": g["refunds_minor"],
                "disputes_minor": g["disputes_minor"],
                "fees_minor": g["fees_minor"],
                "other_minor": g["other_minor"],
                "rows_net_minor": g["rows_net_minor"],
                "difference_minor": None,
                "rows": g["rows"],
                "status": "rows_without_a_payout",
                "lines": "; ".join(g["lines"]),
            }
        )
    return out


def write_csv(path, table: list[dict], columns: tuple = COLUMNS) -> bytes:
    """Write the answer table as CSV: a formula-guarded, atomic write (a .tmp file, then os.replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    text = io.StringIO()
    w = csv.DictWriter(text, fieldnames=columns, lineterminator="\n")
    w.writeheader()
    # A cell a spreadsheet would read as a formula is written with a leading quote.
    w.writerows(
        {k: ("'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v) for k, v in r.items()}
        for r in table
    )
    tmp.write_text(text.getvalue(), encoding="utf-8")
    os.replace(tmp, path)
    return path.read_bytes()
