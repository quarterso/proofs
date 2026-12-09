#!/bin/sh
# Run every Quarter Proofs example and check its output. Needs QUARTER_INGEST_BIN set to a quarter-ingest binary.
# Run from the repository root.
set -eu
for d in proofs proofs-gross-to-net proofs-webhooks recurring spend books-bank feed tie-out close ap journal flux anomalies 1099 schedule payroll aging review after-close cash; do
  echo "=== examples/$d ==="
  sh "examples/$d/run.sh"
done
echo "all proofs examples: ok"
