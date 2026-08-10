# ADR-004: Where Stock Estimates Live

## Status
Accepted — 2026-08-11 (M11, step 4)

## Context
A manual location's recorded stock drifts above reality, because sales
happen whether or not anyone writes them down. The estimator's job is to
say what is probably actually there: given the last confirmed physical
count and the time since, minus what this location usually sells in that
time.

That produces a new kind of fact, and the question is where to put it.
The M11 brief was explicit that it must not write to `stock.quantity`
and must not invent a sale transaction, and suggested reusing
`stock_checks`. This ADR is the argument the brief asked for.

## Options Considered

1. **Write it to `stock.quantity`.** Rejected outright. `stock.quantity`
   is a running total of the transaction ledger; ADR-nothing needed here,
   it is the M4 invariant. An estimate written into it would make the
   level disagree with the sum of its own transactions permanently, and
   nothing downstream could tell which levels were counted and which were
   guessed.

2. **Record it as a `sale` transaction.** Rejected, and this is the
   dangerous option because it *looks* tidy — the level would come out
   right and everything downstream would keep working. But `transactions`
   is insert-only and is the record of truth. A guess in it is permanent,
   indistinguishable from a real sale afterwards, and worst of all it
   would become training data: the next estimate would learn from the
   last estimate, and the model would converge on its own opinion. This
   is the same reasoning that put `unmet_demand` in its own table rather
   than making it a transaction type.

3. **Store it as a `stock_check` with `source = "estimate"`.** Rejected,
   narrowly, and this was the brief's suggestion. `stock_checks` is
   nearly right: it compares counted against expected, never mutates
   stock, and is insert-only. But every existing source — vision, manual,
   weight — is an *observation of the physical world*. An estimate is a
   *prediction about it*. Mixing them means `only_discrepancies` starts
   returning rows where nothing was ever observed, the M8 discrepancy
   alert fires on a model's opinion, and "when was this last actually
   counted?" — the exact question the estimator depends on — stops being
   answerable from the table.

4. **A separate insert-only `stock_estimates` table.** **Accepted.**

## Decision
Estimates go in `stock_estimates`: insert-only, scoped by tenant, one
row per (position, product) per run, holding the estimate, the interval
around it, and the basis it was computed from — which count it started
at, how long ago that was, and which model produced it.

`stock_checks` keeps its meaning: things somebody or something actually
observed. An estimate references the check it started from
(`based_on_check_id`), so the two stay linked without being conflated.

**Reconciliation stays human.** The estimator never corrects anything.
When a person counts, that is a new `stock_check`, and the difference
between records and count is settled by an `adjustment` transaction —
which already exists, is sign-validated, and is manager-only. The
estimate's job is to tell someone that counting is worth their time.

## Consequences
- The ledger stays free of guesses, so a future model never trains on an
  earlier model's output.
- "When was this last really counted?" remains answerable, which the
  estimator itself needs on every run.
- Estimates can be scored after the fact: an estimate made on Monday can
  be compared against Thursday's count, because both are stored with
  their own timestamps and neither overwrote the other.
- One more table, and a reader wanting "what do we think is here?" has to
  know to look in two places. Accepted: the alternative is one place that
  cannot say which of its numbers were observed.
- An estimate is never authoritative. Nothing reorders, no purchase order
  is raised from one, and the UI must always show it as an estimate with
  its age.
