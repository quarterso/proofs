---
name: My file is refused
about: Quarter Proofs (through Quarter Ingest) refused a report you think it should read
labels: refused
---

**Which vendor and which export.** For example "Stripe → Reports → Payout reconciliation", "Stripe → Reports →
Payouts", or your bank's name and the statement format (CSV, BAI2, camt.053).

**The export name and the refusal.** The file name as the vendor gives it, and the exact message and line number the
tool printed.

**A redacted sample.** The smallest piece that still shows the problem, with every real value replaced:
**no real account numbers, card numbers, names, emails or event payloads.** Keep the header row and the shape of a
line or two. Invented digits are fine.

**Which job.** `payouts`, `gross-to-net` or `webhooks`.

Reading itself lives in [Quarter Ingest](https://github.com/quarterso/ingest); if the refusal comes from the reader
(the message names `quarter-ingest`), the issue may belong there instead. Link it either way.
