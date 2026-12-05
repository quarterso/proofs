# Vendored modules in this package

Some files here are not Quarter Proofs code. They are vendored copies of Quarter Ingest that Quarter Proofs imports,
kept at their original import paths so the proofs code imports unchanged. They are never edited in place here.

| Path | From | Why Proofs needs it |
|---|---|---|
| `files.py` | Quarter Ingest ([quarterso/ingest](https://github.com/quarterso/ingest), v0.3.2) | `quarter.files`, the client that reads every input file through the `quarter-ingest` binary. |
| `../tests/stand_in.py` | Quarter Ingest ([quarterso/ingest](https://github.com/quarterso/ingest), v0.3.2) | A stand-in `quarter-ingest` for `test_proofs_cli` and `test_proofs_webhooks`, so they run without the real binary or the `quarter` CLI. |

Everything else under `quarter/` is Quarter Proofs, including its answer-table output format
(`quarter/nickel/table.py`) and the standalone entrypoints `quarter/proofs.py` (`python -m quarter.proofs`) and
`bin/quarter-proofs`. Proofs vendors only Quarter Ingest; it no longer vendors Quarter Flows (the one shared piece,
the CSV answer table, now lives in `nickel/table.py`, and Flows vendors it from here).

Each vendored file is pinned by source repo, tag and SHA-256 in [`../../vendor.lock`](../../vendor.lock).

- Refresh the copies and re-pin: `python3 scripts/vendor.py`
- Verify the copies match their pins (CI does this): `python3 scripts/vendor.py --check`

To change a vendored file, change it in Quarter Ingest, cut a release, update `vendor.lock`'s `ref`, and run the refresh.
