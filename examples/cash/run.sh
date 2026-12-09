#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Quarter Proofs cash on a made-up ledger and bank CSV for Operating Checking, October to December 2026. Planted: a
# customer payment of 450.00 that reached the bank on November 18 and was never booked. Everything else agrees, and
# the year is not covered by three months. Needs QUARTER_INGEST_BIN (quarter-ingest 0.3.5 or newer). Run from the
# repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
ex="$root/examples/cash/exports"
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" cash "$ex/books.csv" --bank "$ex/bank.csv" --account "Operating Checking" \
  --from 2026-10 --to 2026-12 --opening 1000.00 --map "$ex/map.csv" --classify "$ex/classify.toml" \
  --out "$out" > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^Operating Checking, 2026-10 to 2026-12: receipts tie in 2 of 3 months, disbursements tie in 3 of 3, books cash ties in 2 of 3, bank roll-forward ties in 0 of 3; fiscal year 2026 not proved (3 of 12 months)\.$'
grep -q '^Prepared from files supplied by the seller\. Not confirmed with the bank\.' "$out.txt"
grep -q '^2026-11,receipts,2650.00,2200.00,450.00,.*,differs$' "$out/answers.csv"
grep -q '^2026-11,books cash,1024.50,574.50,450.00,,differs$' "$out/answers.csv"
grep -q '^FY2026,all measures,,,,3 of 12 months; 2026-11 receipts differs by 450.00; 2026-11 books cash differs by 450.00,not proved$' "$out/answers.csv"
test -s "$out/receipts.jsonl"
echo "cash: ok (November receipts and books cash differ by 450.00; answers in $out)"
