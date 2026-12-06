#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Is the month ready to close? One folder holding a made-up November: a ledger, its trial balance, a bank statement
# and a notes file no check can use. The pack runs every check that applies, says why flux did not run (October is
# not in the ledger), and is made twice to show the same files give the same bytes. Needs QUARTER_INGEST_BIN
# (quarter-ingest 0.3.5 or newer). Run from the repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d)
for n in one two; do
  code=0
  python3 "$root/python/bin/quarter-proofs" close "$root/examples/close/exports" --month 2026-11 \
    --account "Operating Checking" --out "$work/$n" > "$work/$n.txt" || code=$?
  test "$code" -eq 1
done
diff -r "$work/one" "$work/two"
out="$work/one"
head -1 "$work/one.txt" | grep -q '^Close pack for 2026-11: 0 check(s) clear, 4 to review, 3 not run\. Not ready to close: a blocking check is not clear\.$'
grep -q '^tie-out,True,review,5,' "$out/index.csv"
grep -q '^feed,True,review,3,' "$out/index.csv"
grep -q '^flux,False,not_run,,,"the books have no lines in 2026-10' "$out/index.csv"
grep -q '^payouts,False,not_run,,,no processor payouts report in the folder,' "$out/index.csv"
grep -q '^- not used: notes.txt: ' "$out/summary.txt"
test -f "$out/tie-out/answers.csv" && test ! -e "$out/flux"
(cd "$out" && shasum -a 256 -c SHA256SUMS > /dev/null)
# seal.json names SHA256SUMS by its hash and is the one file SHA256SUMS does not list: a signature goes over it.
grep -q "\"sha256sums\":\"$(shasum -a 256 "$out/SHA256SUMS" | cut -c1-64)\"" "$out/seal.json"
grep -q '"format":"quarter-proofs-close-seal/1"' "$out/seal.json"
if grep -q 'seal.json' "$out/SHA256SUMS"; then echo "SHA256SUMS lists the seal" >&2; exit 1; fi
# The pack verifies as written, and stops verifying when one answer changes or the seal's verdict is flipped.
python3 "$root/python/bin/quarter-proofs" verify-pack "$out" | grep -q ': whole\.'
cp -R "$out" "$work/edited" && printf 'x' >> "$work/edited/tie-out/answers.csv"
if python3 "$root/python/bin/quarter-proofs" verify-pack "$work/edited" > /dev/null; then
  echo "a pack with a changed answer verified" >&2; exit 1
fi
cp -R "$out" "$work/flipped" && sed 's/"ready":false/"ready":true/' "$out/seal.json" > "$work/flipped/seal.json"
if python3 "$root/python/bin/quarter-proofs" verify-pack "$work/flipped" > /dev/null; then
  echo "a pack with a flipped seal verified" >&2; exit 1
fi
echo "close: ok (4 checks to review, flux not run, notes.txt not used; pack in $out)"
