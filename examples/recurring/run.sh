#!/bin/sh
# Quarter Proofs: `recurring` on two overlapping synthetic bank downloads, then check the answers.
# Run from the repository root after `cargo build --locked` (or set QUARTER_INGEST_BIN to a quarter-ingest binary).
set -eu
export QUARTER_INGEST_BIN="${QUARTER_INGEST_BIN:-$PWD/target/debug/quarter-ingest}"
out=$(mktemp -d)
quarter="python3 -I $PWD/python/bin/quarter-proofs"
exports=examples/recurring/exports
# A price rise, a duplicate and a fee all need a look, so the command exits 1.
if $quarter recurring "$exports/statements-q1.csv" "$exports/statements-q1-redownload.csv" --out "$out/answers" > "$out/summary.txt"; then
  echo "recurring should exit 1: a price rise, a duplicate and a fee need a look" >&2
  exit 1
fi
head -1 "$out/summary.txt" | grep -q '^6 answers from 2026-01-05 to 2026-03-25: 2 recurring, 1 price rise, 1 variable, 1 duplicate, 1 fee\. 2 overlapping line(s) merged\.$'
answers="$out/answers/answers.csv"
grep -q '^recurring,NETFLIX COM,monthly,1599,USD,out,3,' "$answers"
grep -q '^price_rise,SPOTIFY USA,monthly,1299,USD,out,3,2026-03-12,2026-04-11,999,1299,300,' "$answers"
grep -q '^variable,CONED UTILITY,monthly,8000,USD,out,3,' "$answers"
grep -q '^duplicate,UBER TRIP,,2400,USD,out,2,' "$answers"
grep -q '^fee,FOREIGN TRANSACTION FEE,,350,USD,out,1,.*,foreign transaction,' "$answers"
# answers.jsonl has one line per answer (the six above).
test "$(wc -l < "$out/answers/answers.jsonl" | tr -d ' ')" -eq 6
echo "recurring: ok (2 recurring, 1 price rise, 1 variable, 1 duplicate, 1 fee; 2 overlapping lines merged; answers in $out/answers)"
