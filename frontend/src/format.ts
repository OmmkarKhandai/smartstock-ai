/**
 * Printing amounts and dates the same way everywhere.
 *
 * Both of these were written inside Dashboard first and are needed by
 * the sale screen too. One copy, because two would drift: the moment a
 * takings table and a receipt disagree about how to render ₹58.50, the
 * app looks broken in a way that is very hard to argue with.
 *
 * Currency here is only ever *printing*. Nothing converts, and
 * `tenants.currency` is one code per tenant — see `app/core/money.py`.
 */

export function formatMoney(amount: number, currency: string): string {
  try {
    return new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency,
    }).format(amount)
  } catch {
    // Currency is validated by the API, but a readable value beats a
    // blank page if a malformed response ever reaches the interface.
    return `${currency} ${amount.toFixed(2)}`
  }
}

export function formatDay(date: string): string {
  // `date` is a UTC calendar day, not an instant in the viewer's locale.
  // Pinning the formatter to UTC avoids a US browser relabelling a row
  // for 2026-08-19 as Aug 18 merely because midnight UTC is the prior
  // evening there.
  return new Intl.DateTimeFormat(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  }).format(new Date(`${date}T00:00:00Z`))
}

/** A ledger timestamp, shown in the reader's own timezone. */
export function formatMoment(iso: string): string {
  // The opposite decision from formatDay, and deliberately: a calendar
  // day is a label the server chose, but an individual sale happened at
  // an instant, and the person asking "when did that go through?" means
  // their own clock. The API sends UTC without an offset, so it has to
  // be told that is what it is.
  const withZone = /[Z+]|-\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(withZone))
}
