# Contributing to Quarter Proofs

Thanks for helping. Quarter Proofs is a Python tool, standard library only.

## What you need

- Python 3.9 or later for the self-contained tests; the `quarter proofs` command itself needs Python 3.11 or later
  (for `tomllib`, through the pipeline step).
- `quarter-ingest` for the tests that read through the real reader: download a release from
  [quarterso/ingest](https://github.com/quarterso/ingest/releases) and set `QUARTER_INGEST_BIN` to it.

## The checks

```sh
# Lint and format (ruff, pinned by hash)
python -m pip install --require-hashes --only-binary :all: --no-deps -r python/requirements-lint.txt
ruff check python/
ruff format --check python/

# The self-contained tests (no CLI, no binary needed), run from python/
cd python
for t in test_money_and_days test_nickel_payouts test_proofs_csv_guard; do
  python3 -I -W error::ResourceWarning -m unittest discover -s tests -p "$t.py"
done
cd ..

# The release rules
python3 -I scripts/release-check.py
```

The tests that read through the real reader (`test_real_reader`, `test_gross_to_net_spec`) are skipped unless
`QUARTER_INGEST_BIN` is set. The CLI-integration tests (`test_proofs_cli`, `test_proofs_webhooks`) currently need the
`quarter` monorepo CLI; see "Not done yet" in the README.

## Vendored code

`python/quarter/files.py` and `python/quarter/pipeline/` are vendored from other Quarter tools and are **never edited
in place** here. To change them, change them upstream and refresh with `python3 scripts/vendor.py`. See
`python/quarter/VENDORED.md` and `vendor.lock`.

## Style

- Standard library only in `python/quarter/`.
- Every example in `examples/` runs in CI and checks its own output. If you add one, add it to `examples/run-all.sh`.
- Keep answers and receipts free of customer names, emails, descriptions and event payloads.
