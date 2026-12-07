#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# What would a reviewer ask about before close? A made-up trial balance as of November 30, in the layout QuickBooks
# Online exports. Planted: 1,275.00 left in Undeposited Funds, 1,500.00 left in Opening Balance Equity and 415.00 in
# Uncategorized Expense; Ask My Accountant is at zero. Needs QUARTER_INGEST_BIN (quarter-ingest 0.3.5 or newer). Run
# from the repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" review "$root/examples/review/exports/trial-balance.csv" --out "$out" \
  > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^Review of the trial balance at 2026-11-30: 3 account(s) to look at (1 suspense, 1 undeposited, 1 opening balance), 1 clear\.$'
grep -q '^suspense,Uncategorized Expense,USD,2026-11-30,41500,debit,trial-balance.csv line 13,' "$out/answers.csv"
grep -q '^undeposited,Undeposited Funds,USD,2026-11-30,127500,debit,trial-balance.csv line 8,' "$out/answers.csv"
grep -q '^opening_balance,Opening Balance Equity,USD,2026-11-30,150000,debit,trial-balance.csv line 10,' "$out/answers.csv"
grep -q '^clear,Ask My Accountant,USD,2026-11-30,0,zero,trial-balance.csv line 14,' "$out/answers.csv"
echo "review: ok (3 to look at, 1 clear; answers in $out)"
