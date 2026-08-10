# ADR-003: Decimal Stock Quantities

## Status
Accepted — 2026-08-11 (M11, step 1)

## Context
Stock quantities were `INTEGER` in every table. That encodes an
assumption: a stock level is always a whole number of things. It holds
for cans in a vending machine and for cartons in a warehouse, which is
all the system had until now.

It does not hold for a kirana store. Rice, dal, sugar and oil are sold
loose — 1.5 kg, 250 g, half a litre. With integer quantities those
sales cannot be recorded at all, so the shop either rounds (corrupting
the level a little at a time) or does not record them (corrupting it a
lot).

## Options Considered

1. **Keep integers, store the smallest unit** — track grams instead of
   kilograms, so 1.5 kg becomes 1500. Rejected: it moves the problem
   rather than solving it. Every read and every display has to know the
   scale factor for that product, one forgotten conversion is a
   thousand-fold error, and the next product measured in something else
   (metres of cloth, dozens of eggs) needs another factor.

2. **`DOUBLE PRECISION`** — rejected, and this is the important one.
   Binary floating point cannot represent 0.1 exactly. Ten sales of
   0.1 kg from 1 kg leave roughly 1.4 x 10^-16 behind instead of zero:
   a level that displays as empty, refuses to be sold from, and no
   longer equals the sum of its own transactions. The M4 invariant
   depends on the arithmetic being exact, and float arithmetic is not.

3. **`NUMERIC(12, 3)` in Postgres, `Decimal` in Python.** **Accepted.**
   Exact decimal arithmetic end to end. Three decimal places covers
   grams and millilitres; twelve digits covers a warehouse.

## Decision
`stock.quantity`, `transactions.quantity`, `stock_movements.quantity`
and `unmet_demand.units` are `NUMERIC(12, 3)`. The application handles
them as `Decimal` and never as `float`. `products.unit` says what the
number counts, and `products.sold_loose` says whether it leaves in
amounts nobody measures exactly.

**Quantities cross the API as JSON numbers, not strings.** Pydantic's
default is a string, to protect precision. That protection is imaginary
here — JavaScript has no decimal type, so a browser parses either form
into a double — while the cost is real: JS `0 + "19.5"` is `"019.5"`,
so the default would silently corrupt arithmetic in every client. The
choice is safe *because* of the declared precision: `NUMERIC(12, 3)`
tops out at 999999999.999, which is 10^12 in whole thousandths and
comfortably inside the 2^53 range a double holds exactly. Widening the
column past ~15 significant digits invalidates this and the
serialisation must be revisited at the same time.

## Consequences
- Loose goods are representable, which is the point.
- The M4 invariant survives: ten 0.1 kg sales from 1 kg leave exactly
  zero. There is a test that fails if this ever becomes float.
- Excess precision is refused at the API rather than rounded by
  Postgres — a caller sending 0.0005 kg is told the system does not
  keep tenths of a gram.
- Error messages format quantities for people ("2.5 available", not
  "2.500 available").
- **Downgrade is conditional.** Narrowing back to integer would have to
  round, and rounding a real stock level to satisfy a rollback is worse
  than refusing. The migration checks for fractional rows and stops.
- **`stock_checks` was NOT converted.** `counted_units`, `expected_units`
  and `discrepancy` are still integers, so a physical count of loose
  goods cannot yet be recorded. This is a known gap and blocks M11
  step 4, which reconciles estimates against counts.
