#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Which ledger entries would an auditor ask about? A made-up November 2026 general ledger with a bill paid twice two
# days apart, a shipping charge 50.00 under a 5,000 approval limit, and a round 10,000 equipment entry on a Saturday.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" anomalies "$root/examples/anomalies/exports/books.csv" --limit 5000 \
  --out "$out" > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^7 entries from 2026-11-02 to 2026-11-20: 1 duplicate, 1 under limit, 1 round, 1 weekend\.$'
grep -q '^duplicate,2026-11-05,"Contractors, Operating Checking",240000,USD,' "$out/answers.csv"
grep -q '^under_limit,2026-11-09,"Operating Checking, Shipping",495000,USD,' "$out/answers.csv"
grep -q '^round,2026-11-14,"Equipment, Operating Checking",1000000,USD,' "$out/answers.csv"
grep -q '^weekend,2026-11-14,"Equipment, Operating Checking",1000000,USD,' "$out/answers.csv"
echo "anomalies: ok (1 duplicate, 1 under limit, 1 round, 1 weekend; answers in $out)"
