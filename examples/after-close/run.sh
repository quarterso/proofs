#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Did a closed month change after it was closed? Two made-up trial balances as of November 30, in the layout QuickBooks
# Online exports: the one the month was closed on, and one exported later. Planted since close: 125.00 more in Office
# Expenses and 25.00 in a new Bank Service Charges account, both paid from Operating Checking (150.00 less), and Rent
# or Lease renamed to Rent. Needs QUARTER_INGEST_BIN (quarter-ingest 0.3.5 or newer). Run from the repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" after-close "$root/examples/after-close/exports/closed.csv" \
  "$root/examples/after-close/exports/later.csv" --out "$out" > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^After close, trial balance at 2026-11-30: 5 account(s) moved (2 changed, 2 new, 1 gone), 8 the same\.$'
grep -q '^changed,Operating Checking,USD,2026-11-30,842000,827000,-15000,closed.csv line 6,later.csv line 6,' "$out/answers.csv"
grep -q '^changed,Office Expenses,USD,2026-11-30,31000,43500,12500,closed.csv line 16,later.csv line 16,' "$out/answers.csv"
grep -q '^new,Rent,USD,2026-11-30,0,200000,200000,,later.csv line 15,' "$out/answers.csv"
grep -q '^new,Bank Service Charges,USD,2026-11-30,0,2500,2500,,later.csv line 17,' "$out/answers.csv"
grep -q '^gone,Rent or Lease,USD,2026-11-30,200000,0,-200000,closed.csv line 15,,' "$out/answers.csv"
test "$(grep -c '^same,' "$out/answers.csv")" -eq 8
echo "after-close: ok (2 changed, 2 new, 1 gone, 8 the same; answers in $out)"
