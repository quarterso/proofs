# Contributing to Quarter Proofs

Thanks for helping. Quarter Proofs is a Python tool, standard library only, Python 3.9 or newer.

## What you need

- Python 3.9 or newer.
- `quarter-ingest` for the tests that read through the real reader: download the pinned release from
  [quarterso/ingest](https://github.com/quarterso/ingest/releases) (the version in `ingest.lock`) and set
  `QUARTER_INGEST_BIN` to it.

## The checks

```sh
# Lint and format (ruff, pinned by hash)
python -m pip install --require-hashes --only-binary :all: --no-deps -r python/requirements-lint.txt
ruff check python/
ruff format --check python/

# All the tests (run from python/). test_real_reader and test_gross_to_net_spec skip unless QUARTER_INGEST_BIN is set.
( cd python && python3 -I -W error::ResourceWarning -m unittest discover -s tests )

# The release rules
python3 -I scripts/release-check.py

# The examples (need QUARTER_INGEST_BIN)
sh examples/run-all.sh
```

Every test imports only Quarter Proofs code plus the vendored Ingest client and stand-in reader; none imports the
`quarter` CLI or Quarter Watch. The standalone command is `python -m quarter.proofs` / `python/bin/quarter-proofs`.

## Vendored code

`python/quarter/files.py` and `python/tests/stand_in.py` are vendored from Quarter Ingest and are never edited in
place here. To change them, change them upstream and refresh with `python3 scripts/vendor.py`. See
`python/quarter/VENDORED.md` and `vendor.lock`.

## Style

- Standard library only in `python/quarter/`.
- Every example in `examples/` runs in CI and checks its own output. If you add one, add it to `examples/run-all.sh`.
- Keep answers and receipts free of customer names, emails, descriptions and event payloads.
- `quarter/nickel/table.py` is the answer-table output format (and Quarter Flows vendors it): keep it a clean
  standalone module, standard-library `csv` only.
