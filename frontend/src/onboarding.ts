/**
 * What a brand-new account has to do before the app is any use.
 *
 * A new tenant lands on an empty dashboard with seven tabs and no idea
 * which one comes first. This is the answer to that, in the words of
 * their own business: a kirana shop is told to add a *shop* and then a
 * *store area*, a vending operator a *site* and then a *machine*.
 *
 * **No new vocabulary lives here.** Every word comes from the business
 * profile, which already knows what a location is called. If a label
 * below reads oddly for some business type, the fix belongs in
 * businessProfile.ts, not in a second list of words kept beside it.
 *
 * **Steps are ticked by real data, never by clicking "next".** A step is
 * done because the site exists, the product exists, the ledger has a
 * row. Two reasons: a carousel gets skipped and teaches nothing, and a
 * checklist made of real state is still true on day thirty, when they
 * finally add a second shop and it lights up again.
 */

import type { BusinessProfile } from './businessProfile'
import { titleCase } from './businessProfile'

/** Tabs a setup step can send someone to. */
export type SetupTab = 'sites' | 'machines' | 'catalogue' | 'procurement' | 'sell'

export interface SetupStep {
  id: string
  label: string
  hint: string
  tab: SetupTab
  done: boolean
}

export interface SetupCounts {
  sites: number
  units: number
  products: number
  ledgerRows: number
}

export interface SetupState {
  steps: SetupStep[]
  done: number
  total: number
  complete: boolean
}

export function setupState(
  profile: BusinessProfile,
  counts: SetupCounts,
): SetupState {
  const steps: SetupStep[] = [
    {
      id: 'site',
      label: `Add your first ${profile.siteSingular}`,
      hint: 'Everything else hangs off one of these.',
      tab: 'sites',
      done: counts.sites > 0,
    },
    {
      id: 'unit',
      label: `Add a ${profile.unitSingular}`,
      hint: `Where stock actually sits inside the ${profile.siteSingular}.`,
      tab: 'machines',
      done: counts.units > 0,
    },
    {
      id: 'product',
      label: 'Add your first product',
      hint: 'What you sell. Say whether it is sold loose, by weight.',
      tab: 'catalogue',
      done: counts.products > 0,
    },
    {
      id: 'stock',
      label: 'Record your first sale',
      // This step used to say "get some stock on the record" and point
      // at Procurement, because receiving a purchase order was the only
      // way the interface could put a row in the ledger. The sale screen
      // (M13 step 2) is that missing route, so the step now names what
      // it always meant. It still ticks on any ledger row, not only a
      // sale: someone whose stock arrived through a purchase order has
      // genuinely done this, and un-ticking a finished step because the
      // route changed would be a lie about their own history.
      hint: 'Sell something from the shelf and the ledger has its first row.',
      tab: 'sell',
      done: counts.ledgerRows > 0,
    },
  ]

  const done = steps.filter((step) => step.done).length
  return { steps, done, total: steps.length, complete: done === steps.length }
}

/**
 * Dismissal is per tenant and per browser.
 *
 * localStorage rather than a column on the tenant: this is a preference
 * about one person's screen, not a fact about the business, and putting
 * it in the database would mean one user hiding the checklist for
 * everyone else in the shop.
 */
const DISMISS_KEY = 'smartstock_setup_dismissed'

export function isDismissed(tenantId: string): boolean {
  try {
    return localStorage.getItem(`${DISMISS_KEY}:${tenantId}`) === 'yes'
  } catch {
    // Private browsing and some embedded webviews throw on access.
    // Failing to remember a dismissal is a much smaller problem than
    // the whole dashboard failing to render.
    return false
  }
}

export function dismiss(tenantId: string): void {
  try {
    localStorage.setItem(`${DISMISS_KEY}:${tenantId}`, 'yes')
  } catch {
    /* see isDismissed */
  }
}

/** Heading for the panel, in the tenant's own words. */
export function setupTitle(profile: BusinessProfile): string {
  return `Setting up your ${titleCase(profile.siteSingular).toLowerCase()}`
}
