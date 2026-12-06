#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Does the ledger tie to the trial balance? A made-up November ledger against its trial balance as of the 30th. Planted:
# a rent payment dated December 1, a check posted twice, and 5.00 that sits in one account in the ledger and another
# in the trial balance, which nothing explains. Needs QUARTER_INGEST_BIN (quarter-ingest 0.3.5 or newer). Run from
# the repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" tie-out "$root/examples/tie-out/exports/books.csv" \
  --trial-balance "$root/examples/tie-out/exports/trial-balance.csv" --out "$out" > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^Ledger against the trial balance at 2026-11-30: 0 account(s) tie, 3 differ with every cent explained, 2 differ with an amount unexplained\.$'
grep -q '^differs,Office Supplies,USD,14595,15095,-500,0,-500,trial-balance.csv line 8,,,Processor Clearing,' "$out/answers.csv"
grep -q '^explained,Accounts Payable (A/P),USD,329900,209900,120000,120000,0,trial-balance.csv line 9,duplicated_entry,books.csv line 26; books.csv line 27,,' "$out/answers.csv"
grep -q '^explained,Operating Checking,USD,-122620,42380,-165000,-165000,0,trial-balance.csv line 6,dated_after_trial_balance; duplicated_entry,books.csv line 14; books.csv line 11; books.csv line 12,,' "$out/answers.csv"
grep -q '^explained,Rent,USD,45000,0,45000,45000,0,,dated_after_trial_balance,books.csv line 30,,' "$out/answers.csv"
echo "tie-out: ok (3 explained, 2 with 5.00 unexplained; answers in $out)"
