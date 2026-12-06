#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Does the payroll register tie to the ledger? Two made-up November pay runs and one in December. The 11/27 entry
# booked 9.00 of employer tax as wages, so gross is 9.00 over and employer taxes 9.00 under: two answers that a
# single total would net to zero. Withholding ties to its credits; the map says payments out of that account are
# expected, so the 11/20 deposit is shown and does not stop the tie.
# Needs QUARTER_INGEST_BIN (quarter-ingest 0.3.5 or newer). Run from the repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
ex="$root/examples/payroll/exports"
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" payroll "$ex/books.csv" --register "$ex/register.csv" --map "$ex/map.csv" \
  --from 2026-11-01 --to 2026-11-30 --out "$out" > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^Payroll register against the ledger, 2026-11-01 to 2026-11-30 by pay date: 2 run(s); 2 component(s) tie, 0 tie on one side only, 2 differ, 0 not separable, 0 not mapped, 0 not in the ledger\.$'
grep -q '^- 1 pay run(s) with a pay date outside the period were left out\.$' "$out.txt"
grep -q '^differs,employer_taxes,Payroll Tax Expense,debit,USD,153000,152100,-900,2,2,0,0,0,register.csv:2 register.csv:3,' "$out/answers.csv"
grep -q '^differs,gross,Wages Expense,debit,USD,2000000,2000900,900,2,2,0,0,0,register.csv:2 register.csv:3,' "$out/answers.csv"
grep -q '^tied,employee_taxes,Payroll Liabilities: Withholding,credit,USD,440000,440000,0,2,2,1,220000,0,' "$out/answers.csv"
grep -q '^tied,net,Operating Checking,credit,USD,1560000,1560000,0,2,2,0,0,0,' "$out/answers.csv"
echo "payroll: ok (2 tie, gross 9.00 over and employer taxes 9.00 under, 1 run outside the period; answers in $out)"
