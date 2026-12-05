# Vendored modules in this package

Some files here are **not** Quarter Proofs code. They are vendored copies of other Quarter tools that Quarter Proofs
imports, kept at their original import paths so the proofs code imports unchanged (a pure extraction, no behaviour
change). They are **never edited in place** here.

| Path | From | Why Proofs needs it |
|---|---|---|
| `files.py` | Quarter Ingest ([quarterso/ingest](https://github.com/quarterso/ingest), v0.3.2) | `quarter.files` — the client that reads every input file through the `quarter-ingest` binary. |
| `pipeline/` | Quarter Flows (quarterso/flows, not published yet) | `quarter.pipeline` — `proofs.py` writes its output through `execute`/`spec`. |
| `../tests/stand_in.py` | Quarter Ingest ([quarterso/ingest](https://github.com/quarterso/ingest), v0.3.2) | A stand-in `quarter-ingest` for `test_proofs_cli` and `test_proofs_webhooks`, so they run without the real binary or the `quarter` CLI. |

Everything else under `quarter/` is Quarter Proofs: `proofs.py`, `nickel/`, `money.py`, `bizdays.py`, `__init__.py`.
The standalone entrypoints `quarter/proofs.py` (`python -m quarter.proofs`) and `bin/quarter-proofs` are Proofs' own.

Each vendored file is pinned by source repo, tag and SHA-256 in [`../../vendor.lock`](../../vendor.lock).

- Refresh the copies and re-pin: `python3 scripts/vendor.py`
- Verify the copies match their pins (CI does this): `python3 scripts/vendor.py --check`

To change a vendored file, change it in its own repository, cut a release, update `vendor.lock`'s `ref`, and run the
refresh. Flows is not published yet, so `pipeline/` is pinned `pending` with a fallback to the `quarter` monorepo
commit it was carved from; swap it to the real Flows tag once Flows ships.
