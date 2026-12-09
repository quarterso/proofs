# Quarter Proofs

Did every payout reach your bank, does each payout equal its itemized rows, and was every webhook event
processed once? One command, an answer per payout or per event, each citing the file lines it rests on.

Quarter Proofs reads your payment and bank exports through [Quarter Ingest](https://github.com/quarterso/ingest)
and answers three money questions on your own machine. Nothing is sent over the network. Needs Python 3.9 or newer.

## Run it in 60 seconds

Quarter Proofs reads every file through the `quarter-ingest` binary, so you need it beside the command.
Download the `quarter-ingest` release for your system from
[quarterso/ingest](https://github.com/quarterso/ingest/releases) (verify it, below), then point
`QUARTER_INGEST_BIN` at it and run the in-repo example with the standalone command:

```sh
export QUARTER_INGEST_BIN=/path/to/quarter-ingest
sh examples/proofs-gross-to-net/run.sh
```

Expected output:

```
gross-to-net: ok (6 ties, 1 off, 1 not proved, 1 without a payout; answers in <tmp>/answers)
```

The examples call the standalone launcher `python3 -I python/bin/quarter-proofs`, which is the same command, with
the same arguments and output, as `quarter proofs` (you can also run `python3 -m quarter.proofs` from `python/`). The
gross-to-net example runs on two synthetic files under
[`fixtures/processor/gross-to-net`](fixtures/processor/gross-to-net). The other jobs have their own examples:
`examples/proofs/run.sh` (payouts against the bank, on [`examples/proofs/exports`](examples/proofs/exports)) and
`examples/proofs-webhooks/run.sh` (the processed-event log, on [`fixtures/events`](fixtures/events)).

## Your own files

Quarter Proofs reads three kinds of export, each through Quarter Ingest:

- **Payouts report** and **bank statement** for `proofs payouts` (Stripe Payouts report; a bank CSV, BAI2
  or camt.053). Download the Payouts report from Stripe → Reports → Payouts, and the statement from your bank.
- **Itemized payout reconciliation report** for `proofs gross-to-net` (Stripe → Reports → Payout reconciliation).
- **Event export** and your **processed-event log** for `proofs webhooks`.
- **One or more bank or card statements** for `proofs recurring` (a bank CSV, OFX, BAI2 or camt.053). Download each
  statement from your bank; overlapping downloads are fine, the same line is counted once.
- **The same statements and a rules file you own** for `proofs spend` (see [`examples/spend/rules.toml`](examples/spend/rules.toml)).
- **A general ledger export from your books and the bank's statements of that account** for `proofs feed` and `proofs books-bank`.
- **The payment files your bank sent (NACHA)** for `proofs ap`.
- **The same itemized reconciliation report** (and the Payouts report) for `proofs journal`.
- **A general ledger export holding two months** (or one export per month) for `proofs flux`.
- **A general ledger export** for `proofs anomalies`.
- **A general ledger export, a payroll register and a map** for `proofs payroll`: the register is a CSV with one
  row per pay run, the map a CSV of `component,account,side` and, if you want, `other_side`.
- **A general ledger export and a schedule you keep** (a CSV with `account`, `amount` and `side` or `type`
  columns) for `proofs schedule`.
- **A general ledger export and the A/R aging summary** (QuickBooks CSV or Xero .xlsx) for `proofs aging`.
- **Two trial balances at the same day**, the one you closed the month on and one exported later, for
  `proofs after-close`.
- **A general ledger export with a transaction type and name on each line** for `proofs 1099`, and, if you keep
  one, a CSV of the vendors with a W-9 on file.
- **A general ledger export, the statements of one bank account and a map of your accounts** for `proofs cash`: a
  month-by-month proof of cash. Optionally the bank balance at the start, rules that class the bank lines, and the
  figures you type from the tax return.

```sh
python3 -I python/bin/quarter-proofs payouts PAYOUTS.csv BANK.csv --out DIR
python3 -I python/bin/quarter-proofs gross-to-net RECON.csv [PAYOUTS.csv] [BANK.csv] --out DIR
python3 -I python/bin/quarter-proofs webhooks EVENTS LOG [--as-of TIME] --out DIR
python3 -I python/bin/quarter-proofs recurring FILE... [--out DIR] [--fees FILE] [--json]
python3 -I python/bin/quarter-proofs spend FILE... --rules RULES.toml [--month YYYY-MM] [--out DIR] [--json]
python3 -I python/bin/quarter-proofs books-bank BOOKS.csv BANK... --account NAME [--days N] [--out DIR] [--json]
python3 -I python/bin/quarter-proofs feed BOOKS.csv BANK... --account NAME [--days N] [--gap N] [--out DIR] [--json]
python3 -I python/bin/quarter-proofs tie-out BOOKS... --trial-balance TB [--opening TB] [--out DIR] [--json]
python3 -I python/bin/quarter-proofs close FOLDER --month YYYY-MM [--account NAME] [--days N] [--gap N] [--out DIR] [--json]
python3 -I python/bin/quarter-proofs ap FILE... [--days N] [--out DIR] [--json]
python3 -I python/bin/quarter-proofs journal RECON.csv [PAYOUTS.csv] [--account KEY=NAME]... [--out DIR] [--json]
python3 -I python/bin/quarter-proofs flux BOOKS... [--month YYYY-MM] [--against YYYY-MM] [--pct N] [--min AMOUNT] [--top N] [--out DIR] [--json]
python3 -I python/bin/quarter-proofs anomalies BOOKS... [--days N] [--round AMOUNT] [--rare N] [--rare-min AMOUNT] [--limit AMOUNT] [--out DIR] [--json]
python3 -I python/bin/quarter-proofs 1099 BOOKS... --year YYYY --threshold AMOUNT [--w9 FILE] [--card-account NAME]... [--out DIR] [--json]
python3 -I python/bin/quarter-proofs schedule BOOKS... --schedule FILE --as-of YYYY-MM-DD [--opening TB] [--out DIR] [--json]
python3 -I python/bin/quarter-proofs payroll BOOKS... --register FILE --map FILE --from DAY --to DAY [--by pay_date|period_end] [--out DIR] [--json]
python3 -I python/bin/quarter-proofs aging BOOKS... --aging FILE --account NAME [--opening TB] [--out DIR] [--json]
python3 -I python/bin/quarter-proofs ap-aging BOOKS... --aging FILE --account NAME [--opening TB] [--out DIR] [--json]
python3 -I python/bin/quarter-proofs review TB [--suspense NAME] [--undeposited NAME] [--opening NAME] [--out DIR] [--json]
python3 -I python/bin/quarter-proofs after-close CLOSED_TB LATER_TB [--out DIR] [--json]
python3 -I python/bin/quarter-proofs cash BOOKS... --bank FILE... --account NAME --from YYYY-MM --to YYYY-MM [--opening AMOUNT] [--map FILE | --accounts FILE] [--classify FILE] [--tax FILE] [--fiscal-year-end MM] [--out DIR] [--json]
```

(Or `quarter proofs payouts ...` when the `quarter` command is installed.)

Every command that reads a general ledger (books-bank, feed, tie-out, close, flux, anomalies, 1099, schedule,
payroll and aging) also takes `--accounts FILE`: the QuickBooks Online Account List export (Reports, Account List,
export as CSV). QuickBooks Online's current general ledger, the one with a Distribution account column, writes each
amount in its account's own sense, so Quarter Ingest reads it only with that list. Without it, the ledger is refused
in Quarter Ingest's own words, naming the export to run.

## What it answers and what it refuses

Most jobs write `answers.csv`, `answers.json` and a hash-chained `receipts.jsonl` (`recurring` and `spend` write
`answers.csv` and `answers.jsonl`), and name an answer per payout, event or payee:

- **payouts**: `landed`, `late`, `short`, `over`, `missing`, `failed`, `not proved yet`. Did the payout reach the bank?
- **gross-to-net**: `ties`, `off` (the rows' lines named), `not proved` (no itemized rows). Does the payout equal its rows?
- **webhooks**: `processed`, `pending`, `missed`, `at risk`, `duplicate`, `out of order`, `unknown`, `not proved`. Was the event handled once, in order?
- **recurring**: `recurring`, `price_rise`, `variable`, `new_recurring`, `duplicate`, `fee`. What recurs on the
  statement, what changed, and what to look at? Each answer cites the file and line of every transaction it uses;
  payees are matched by a deterministic, model-free normaliser (strips store numbers, card suffixes, dates and
  reference digits); overlapping statement lines are counted once and the merge count is reported. Every answer has a
  `direction`, `in` (pay, a refund) or `out` (a charge, a fee), so pay and subscriptions can be told apart. Fee rules ship in
  [`python/quarter/nickel/fees.toml`](python/quarter/nickel/fees.toml) and `--fees` points at your own copy.
- **spend**: `category`, `unmatched`, `money_in`. Where did the money go in a month? Money out is totalled by the
  category your rules file names (the first `[[rule]]` whose `contains` phrase matches wins), with every line it rests
  on, its share of the month, and the same category the month before. A line no rule matches is `unmatched` and listed,
  never guessed; there is no model and no built-in category list. Money in is totalled apart. Exit 1 when any line is
  unmatched, so you can add a rule.
- **books-bank**: `matched`, `books_only`, `bank_only`. Do the books agree with the bank? Each line of the account you
  name with `--account` (left out, the refusal lists every account in the ledger) is matched one to one with a bank
  line of the same signed amount, within `--days` business days (default 3). Unmatched lines on either side are listed,
  never guessed; a books line cites its ledger entry id, because the ledger export has no line numbers. A books line
  dated outside the bank files' dates, or with no date, is not checked: it is listed, the books are not said to
  agree while any exist, and the exit code is 1. Exit 1 too when the books and the bank differ. It compares a bank account (an asset: a deposit is positive, a check negative, in the
  ledger and at the bank alike). A credit card account is not supported yet: QuickBooks Online signs its lines by
  balance change (a charge is positive) while Xero signs debits positive, so the summary says when lines would match
  only with the sign reversed instead of flipping them.
- **feed**: `gap`, `duplicate`, `books_only`, `bank_only`. Did the bank feed drop out, or post entries twice? Built on
  books-bank's own pairing. A `gap` is at least `--gap` business days (default 3) with no books line of the account
  while the bank shows lines nobody booked: one answer per stretch, citing every bank line, with money in and money out
  kept apart. A `duplicate` is two books lines of one amount within `--days` business days where the bank shows the
  amount fewer times, the usual mark of a feed reconnected. Every other unmatched line is listed as `books_only` or
  `bank_only`, so nothing is netted or dropped. Exit 1 when there is any answer.
- **tie-out**: `tied`, `explained`, `differs`, `periods_differ`. Does the ledger tie to the trial balance? Each account's ledger total
  against its trial balance line, debits positive. A difference is `explained` only when every cent has a reason that
  cites its rows: ledger lines dated after the trial balance's day, or an entry posted twice whose extra copies add up
  to exactly what is left. Anything else is `differs`, with the unexplained amount shown whole. Two accounts off by
  equal and opposite amounts are named to each other, which points at one entry between them and explains nothing.
  A journal that was never posted to the ledger shows this way. Give `--opening` when the ledger does not start at
  zero. Exit 1 unless every account ties. On a Xero General Ledger Detail, a one-sided transaction (a line whose other
  side is not in the file, listed in Ingest's head line) makes every account it touches, the line's own and each one its
  Related account names, `not_proved (one-sided transaction: row N)` (every row, when there are several), never `tied`;
  the account's figures are still shown. Two alike lines inside one entry (an invoice with two revenue lines of one
  amount) are one entry, never a posted-twice copy. Two Xero entries of the same day, type, accounts and amounts
  (their ids carry no copy number) get a note on each account's answer, "possible duplicate for review: two entries
  with the same accounts, amounts and day: rows ...", and nothing else: two separate identical invoices look the same,
  so the note never explains a difference and changes no state, count or exit code. An account whose opening the
  ledger does not state gets the note "the ledger states no opening for this account; a year-to-date trial balance
  includes it"; its state stays as computed. Lines Ingest lists as `merged` (it could not split them into entries)
  add the note "cannot tell duplicates apart in rows ...: the file does not show which lines belong together". Related
  account names are matched to ledger accounts without regard to case.
- **close**: `clear`, `review`, `not_run`. Is the month ready to close? Give it one folder holding the month's
  exports (general ledger, trial balance, bank statements, a processor's payouts and reconciliation reports) and it
  runs every check that applies: tie-out, books-bank, feed, flux, anomalies, payouts and gross-to-net. The pack it writes holds `index.csv` and `index.json` (each check's state, how many answers
  to review, its headline, its inputs), `summary.txt`, one folder per check that ran with that job's own answers, a
  log of every file by SHA-256 and what it was read as, and `SHA256SUMS` over the pack. Last comes `seal.json`: the verdict, the counts, each input's hash and the SHA-256 of `SHA256SUMS`. It is the one file `SHA256SUMS` does not list, and it is what a signature should stand over. Quarter Proofs signs nothing; to sign a pack run `quarter-receipt issue --key KEY --check close --result PACK/seal.json` ([Quarter Receipts](https://github.com/quarterso/receipts)), and to check one verify the receipt against `seal.json`, then run `quarter proofs verify-pack PACK`. It checks every file against `SHA256SUMS`, refuses a file that is missing, changed or added, checks the seal names that `SHA256SUMS`, and checks the seal states the verdict `index.json` holds. It also checks the index against itself: each blocking check is there once and marked blocking, and the verdict and counts are what the checks add up to. This proves the pack agrees with itself; only a receipt proves who made it. A check whose input is missing,
  or whose job refuses the file, is `not_run` with the reason; it is never shown as clear. Two trial balances are read
  as the opening and the closing one. Files no check uses are listed, not ignored. Nothing is recomputed: every number
  is the job's own. Tie-out, books-bank and feed are blocking: the month is ready, and the
  exit code 0, only when all three ran and are clear. They run only on files that reach the month: tie-out needs a
  closing trial balance dated on its last day, and books-bank and feed a bank line dated in it. Flux, anomalies, payouts and gross-to-net are advisory: they never block, their counts
  are always shown, and a ready month reads "Ready to close, N advisory item(s) to look at".
- **ap**: `bank_changed`, `duplicate`, `paid`. Did we pay a vendor twice, or pay into a new bank account? Every bill
  payment in the files gets one answer. `bank_changed` is a vendor paid into an account it was never paid into before,
  after earlier payments elsewhere (compared by Quarter Ingest's account fingerprint, never the number); confirm it
  with the vendor by phone. `duplicate` is the same vendor and amount again within `--days` days (default 14). Exit 1
  when either is found.
- **journal**: `journaled`, `not_journaled`. Journal entries for your books, ready to import (`journal.csv`: entry, date,
  account, debit, credit, currency). One entry per payout that ties gross to net: the payout to the bank and each
  bucket of its rows (sales, refunds, disputes, processor fees, adjustments) to its own account, balanced by
  construction and checked before it is written. A payout that is off or not proved gets no entry; it is listed with
  gross to net's reason. Rename accounts with `--account bank="Operating Checking"` (keys: bank, charges, refunds,
  disputes, fees, other). Rows that name a payout the payouts report lacks, or no payout, are listed with their lines
  and never journaled. Exit 1 when any payout or row is not journaled.
- **flux**: `flipped`, `up`, `down`, `new`, `stopped`, `steady`. What changed in the books this month? Each account's
  net activity in one month against another (default: the latest month against the one before), flagged when the change
  is at least `--min` (default 500, in major units) and `--pct` percent (default 10) of the other month's size. Up and
  down compare size, so more revenue and more expense are both up. `flipped` is activity that changed sign (+5,000
  then -5,000), flagged on `--min` alone. Each flagged account cites its ledger entries,
  largest first. A month with no lines is refused, never read as zero. Exit 1 when any account is flagged.
  Then the top movers: the `--top` accounts (default 5, 0 for none) with the largest change, flagged or not, each with
  its share of all movement in its currency and the largest entries of both months, also written as `movers.csv`.
- **anomalies**: `duplicate`, `under_limit`, `rare_account`, `weekend`, `round`. Which ledger entries would an auditor
  ask about? The same amount to the same account from two entries within `--days` (default 3); an entry within 2% below
  `--limit`; an entry dated on a weekend; an entry of at least `--round` (default 1,000) in whole thousands (a weak signal
  on its own, listed last: rent and salaries are round too); and, with
  `--rare N` (off by default, as every account is rare on a short ledger), lines to an account used at most N times.
- **schedule**: `wrong_side`, `differs`, `not_in_ledger`, `tied`. Does a schedule you keep (prepaids, accruals,
  fixed assets, deferred revenue) tie to the ledger on `--as-of`? The schedule says which side each balance should be
  on, in a `side` column (debit or credit) or a `type` column (prepaid, asset, fixed asset, accrual, accrued, deferred
  revenue, liability); a row with neither is refused, since nothing ties until the side is known. Each account's rows
  are added up and set against that account's ledger balance on the day: every line dated on or before it, plus its
  line in `--opening` when the ledger does not begin at zero. An account ties only when the ledger holds that amount
  on that side. A balance on the other side (a prepaid at a credit balance, deferred revenue at a debit balance) is
  `wrong_side`, listed first, whatever the amounts. Lines dated after the day are left out and counted. An account the
  ledger does not have is `not_in_ledger`, never a zero balance. Nothing is netted or explained away.
- **review**: `suspense`, `undeposited`, `opening_balance`, `clear`. What would a reviewer ask about before close?
  The trial balance read for balances that should be empty by then: uncategorized income or expense, Ask My
  Accountant and Suspense; money left in Undeposited Funds (Payments to deposit); and a balance left in the account
  the software opens to start a company (Opening Balance Equity, Historical Adjustment). Accounts are matched by these
  default names only, whole or as the last part of a sub-account, never by what they hold; name a renamed one with
  `--suspense`, `--undeposited` or `--opening NAME` (each may repeat; matching stays exact). A trial balance with none of these accounts says so and is not read as clear. Each answer
  cites its trial balance line.
- **after-close**: `changed`, `new`, `gone`, `same`. Did a closed month change after you closed it? Give it the
  trial balance you closed on and one exported later at the same day, in that order (nothing in a trial balance
  says when it was exported). Every account on either is compared: `changed` is on both at a different balance,
  `new` and `gone` are on one only at a balance other than zero (a renamed account shows as one of each), and an
  account missing from one side counts as zero there. Trial balances at different days, and two copies of one
  file, are refused. Run both on the same basis (accrual or cash) with the same report settings: an accrual trial
  balance against a cash one moves nearly every account. Each answer gives both balances, the change, and the line
  on each trial balance.
- **cash**: `ties`, `differs`, `computed`, `not proved`. Does the bank agree with the books, month by month? For
  each month in `--from` to `--to` there are four measures: the bank roll-forward (opening plus deposits less
  withdrawals, against the statement's closing balance where the statement carries one; with a bank CSV, which has
  none, the closing is `computed` from `--opening`), receipts (bank deposits that are revenue, against revenue in the
  books), disbursements (bank withdrawals that are expenses, against expenses in the books) and books cash (the bank's
  net change against the net change of `--account` in the books). Each fiscal year the months touch, and the trailing
  12 months ending `--to`, get the same four measures when all 12 months are covered by the bank files, and one
  `all measures` row, `not proved`, naming the months present and any month in it that differs ("3 of 12 months; 2026-11 receipts differs by 450.00") when they are not. A month is covered when a statement spans it whole, when daily or weekly statements chain through it (each opening equals the closing before it; a day with no statement is listed, not a gap), or, for a bank CSV, when a line falls in it; a month with lines from both kinds of file is refused. `--tax` takes
  `fiscal_year,line,amount` rows typed from the return (`gross_receipts`, `total_deductions`, and optionally
  `returns_allowances`, `cost_of_goods_sold`) and compares them with the year's figures, return minus Quarter's.
  Every account in the books is named by `--map FILE` (`account,kind`, kinds `bank`, `revenue`, `expense`, `other`) or
  `--accounts FILE`; one that neither names is refused by name. `--classify FILE` holds rules, first match wins, that
  class a bank line by a case-insensitive piece of its description (`[[rule]] match = "TEXT" class = "CLASS"`);
  a class that does not fit the line's sign is refused. Every difference is shown with its amount; there is no
  tolerance. Writes `answers.csv`, `answers.json`, `lines.csv` (every bank and books line used) and a hash-chained
  `receipts.jsonl`. A Xero one-sided transaction is used from the side that is in the file (the bank side is what cash
  measures) and its rows are listed in the notes. Exit 0 when every measure ties, 1 when any differs or is not proved, 2 when refused. An OFX statement's
  closing balance is read from the header of the Quarter Ingest read when the statement covers one calendar month; a
  month opens at `--opening` or the previous statement's balance, and one without a balance is `not proved`. Every text output says:
  "Prepared from files supplied by the seller. Not confirmed with the bank. This is a reconciliation workpaper, not
  an opinion; the professional who runs it is responsible for its use."
- **aging**: per currency `total_no_ledger`, `total_wrong_side`, `total_differs`, `total_offset` or `total_tied`,
  then per customer `differs`, `aging_only`, `ledger_only`, `unassigned`, `unproved`, `tied`. Does the receivables
  aging summary tie to the A/R account named by `--account`? The balance is taken on the aging's own day: every ledger
  line dated on or before it, plus `--opening`; later lines are left out and counted, and a ledger with no line by
  then is `total_no_ledger`, never zero. A/R is a debit account and the aging is written in positive numbers for money
  owed, so a credit balance against an aging that is owed is `total_wrong_side`. Each customer's aging total is set
  against the ledger lines that name it (Quarter Ingest 0.3.6 or later gives each line its `party`); a sub-customer
  is matched as `Parent:Customer`. The names must match exactly: a ledger name that differs from the aging's only by
  case, spacing or punctuation (`brightfen labs` against `Brightfen Labs`) is another customer, and comes out as
  `aging_only` beside `ledger_only`, never tied. A name map is planned. A customer the ledger names at a zero balance
  on the aging's day, and the aging leaves out, is counted and named, not an answer. A customer on one side only is its own answer. Lines that name no customer, and
  the opening balance, are `unassigned`, and while any exist no customer is called tied (`unproved`). Nothing is
  netted: equal totals with any customer apart are `total_offset`, never a tie; its line begins "Does not tie:" and
  says how much the ledger is over the aging and how much under, summed over the answers below. Each currency is its own answer.
  Exit 0 only when everything ties.
- **ap-aging**: the same answers as `aging`, for a payables aging summary (QuickBooks Online A/P Aging Summary CSV or
  Xero Aged Payables .xlsx, read by Quarter Ingest 0.3.8 as `payable_aging_line`) against the A/P control account.
  One answer per vendor. A/P is a credit account: 1,200.00 owed to a vendor is a 1,200.00 credit balance. A vendor's
  debit balance (a credit the vendor owes back) is negative in the aging and a debit in the ledger, and stays on its
  own row; it is never set against another vendor. (`ap` is a different check: duplicate ACH payments.)
  Both aging checks start the control account from the ledger's own opening balance when the ledger states one and
  no `--opening` trial balance is given, and say so; that opening balance names no party, so no party ties while it
  stands.
- **payroll**: `differs`, `not_separable`, `not_mapped`, `not_in_ledger`, `tied_on_side`, `tied`. Does the payroll register tie to
  the ledger? The register has one row per pay run with a `pay_date`, optionally a `period_end`, and a column per
  component (gross, employee_taxes, employer_taxes, net, any others). The map says which account and side each
  component posts to; nothing is guessed. Each component is one answer and ties to the lines on its own side of its
  account in the period. Lines on the other side (a tax deposit, a reversal) are counted and shown, never netted in:
  a total that ties only after netting is not a tie. And a total that ties while lines sit on the other side is
  `tied_on_side`, never `tied`, since wages posted and reversed in full would look the same. A liability is paid
  down in the normal run of things, so the map may say `other_side` = `payments` on a credit component; an expense
  never gets that. Every register amount must be written (a blank is not a zero) with no more decimals than its
  currency has; either is refused with its row and column. Two components mapped to one account on one side are
  `not_separable` and never tied, since one over and one under would hide. A run belongs to the period by its pay
  date, or by `--by period_end`; runs outside are left out and counted, and a run with no such date is refused. A
  ledger line with no date on a component's side stops that component tying.
- **1099**: `no_w9`, `over`, `mixed_currency`, `undated`, `unproved`, `under`, `card_only`. Which vendors were paid at or over `--threshold` in `--year`, and
  which of them are not on your W-9 list (`--w9`, a CSV with a `vendor` or `name` column)? A payment is a ledger entry
  of a paying type (an expense, a check, a bill payment) with a name on it; a bill counts when it is paid. A payment
  that names no one is listed with its row and amount and the command asks for a look; a vendor under the threshold
  on its dated payments, with payments that have no date and could bring it over, is `undated`, never `under`; a vendor
  paid in more than one currency is `mixed_currency`, since the threshold is in US dollars and nothing is converted. Card and
  processor payments are left out of the total and listed with their rows: the IRS Instructions for Forms 1099-MISC
  and 1099-NEC say the payment settlement entity reports those on Form 1099-K. An entry is a card payment when its
  type says so, when it credits an account named like a credit card, or one you name with `--card-account`. The
  threshold is yours to give; it is set by law and has changed. This prepares the list and does not decide what is
  reportable: the ledger does not say whether a vendor is a corporation or what a payment was for, a debit card
  payment out of a bank account is counted unless you name its account, and vendor refunds are not netted. Needs
  Quarter Ingest 0.3.6 or newer.
  Duplicates compare every line within an account, so a repeated line inside a larger entry is found; the other checks
  judge an entry by its largest line, so the two sides of one transaction are one answer. Nothing is called
  wrong: each answer is a question, with the entries cited. Exit 1 when there is anything to ask about.

**Refusals** name the file and line and what to do next (for example `payouts.csv: line 3: the amount is not a number`).
A file no reader reads is refused by Quarter Ingest with its reason, never a stack trace. `payouts` also refuses a
file that is not a Payouts report: if any row's id is not a payout id (`po_...`), the whole file is refused before any
answer (`payouts.csv line 2: id 'ch_A' is not a payout id (po_...); this looks like a charges or balance export:
download the Payouts report`), so a charges (`ch_...`) or balance (`txn_...`) export is never read as payouts.

**Exit codes:** `0` every payout/event is clear, `1` something needs a look, `2` a bad input or misuse.

Amounts stay in minor units with the currency's own exponent. No customer name, email or description reaches an
answer or a receipt: the webhooks job never writes an event's payload, and `answers.csv` quotes any cell a spreadsheet
would read as a formula.

## Limits

- Every file is read through `quarter-ingest`; a format it has no reader for is refused there, not here.
  See [quarterso/ingest](https://github.com/quarterso/ingest) for what reads today.
- Receipts are hash-chained but **not signed** (signing is [Quarter Receipts](https://github.com/quarterso/receipts)).
- The checks are pinned by the tests: `test_proofs_cli.py`, `test_proofs_webhooks.py`, `test_proofs_recurring.py`
  (all run against a stand-in reader), and `test_real_reader.py` / `test_gross_to_net_spec.py` /
  `test_recurring_sim.py` (against the pinned `quarter-ingest` release; the contract-test CI job and the examples set
  `QUARTER_INGEST_BIN`). `test_recurring_sim.py` scores `recurring` against the made-up statements in
  `fixtures/personal/` (generator: `fixtures/personal/simulate_personal.py`).
- Linux and macOS. No independent security review has been done (`SECURITY.md`, `docs/threat-model.md`).

## Use it with the rest

- **`quarter`**: `quarter proofs ...` is one of the subcommands of the [quarter](https://github.com/quarterso/quarter) command.
- **Quarter Ingest**: the reader this tool depends on, [quarterso/ingest](https://github.com/quarterso/ingest) (binary `quarter-ingest`), pinned in `ingest.lock`.
- **Claude, Cursor, VS Code**: the money skills ship in the Claude plugin. Install it with:

  ```
  /plugin marketplace add quarterso/skills
  /plugin install quarter@quarter
  ```

  (Until the skills repo is public, use `/plugin marketplace add quarterso/quarter`.) These are the money
  skills; the money-code checker is Quarter Guard, a separate tool.

## Verify a download

Each release carries `SHA256SUMS` and a build attestation. For a file `F`:

```sh
gh attestation verify F --repo quarterso/proofs
sha256sum -c SHA256SUMS
```

## Not done yet

This repository is a faithful extraction of the proofs tool from the `quarter` monorepo. These items are open:

- **No packaged `quarter-proofs.pyz`.** The standalone command works (`python -m quarter.proofs` and
  `python/bin/quarter-proofs`), but a single-file pyz with the ingest client inside (spec R2 §3) is not built here yet;
  the release ships a source archive.
- **Vendored modules.** `python/quarter/files.py` (the Quarter Ingest client) and `python/tests/stand_in.py` (an
  Ingest test helper) are vendored copies, pinned in `vendor.lock` and checked in CI; see `python/quarter/VENDORED.md`.
  Proofs vendors only Quarter Ingest.
- **macOS CI** turns on when the repo goes public; while private, CI is Linux-only.

See the [Quarter family page](https://github.com/quarterso/quarter) for all the tools.
