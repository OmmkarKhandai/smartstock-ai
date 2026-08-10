/**
 * What each kind of business sees.
 *
 * The data model is the same for everyone — sites hold machines, machines
 * hold storage positions, positions hold stock. What differs is what those
 * things are *called* and which kinds are worth offering. A kirana shop
 * owner should never read the word "machine"; a vending operator should
 * never have to scroll past "Counter or till" to find one.
 *
 * This is vocabulary and defaults, deliberately not permissions. Nothing
 * here is enforced by the backend and nothing here should be: a shop that
 * genuinely installs a vending machine can still pick it via the API, and
 * the API is where a real rule would have to live anyway. Getting this
 * list wrong makes the app awkward, never wrong about stock.
 *
 * One profile per BusinessType, no fallthrough — TypeScript's Record type
 * means adding a business type without deciding its words will not compile.
 */

import type { BusinessType, MachineType, Tenant } from './api/types'

export const MACHINE_TYPE_LABEL: Record<MachineType, string> = {
  vending_machine: 'Vending machine',
  smart_shelf: 'Smart shelf',
  store_section: 'Aisle or section',
  counter: 'Counter or till',
  cold_storage: 'Fridge or cold storage',
  warehouse: 'Godown or back store',
}

export interface BusinessProfile {
  /** Tab name for the places stock sits. */
  unitTab: string
  /** Lower-case singular, for mid-sentence use ("a store area has to..."). */
  unitSingular: string
  /** Button text. */
  unitAdd: string
  /** Tab name for physical premises. */
  siteTab: string
  siteSingular: string
  /** Offered kinds, most likely first — the first is the default. */
  unitTypes: MachineType[]
  /** Example for the first storage position inside a new unit. */
  positionPlaceholder: string
}

const SHOP_SITES = { siteTab: 'Shops', siteSingular: 'shop' }

export const BUSINESS_PROFILES: Record<BusinessType, BusinessProfile> = {
  kirana_store: {
    unitTab: 'Store areas',
    unitSingular: 'store area',
    unitAdd: 'Add store area',
    ...SHOP_SITES,
    unitTypes: ['store_section', 'counter', 'cold_storage', 'warehouse'],
    positionPlaceholder: 'RACK-1',
  },
  retail_chain: {
    unitTab: 'Store areas',
    unitSingular: 'store area',
    unitAdd: 'Add store area',
    siteTab: 'Stores',
    siteSingular: 'store',
    unitTypes: ['store_section', 'counter', 'cold_storage', 'warehouse', 'smart_shelf'],
    positionPlaceholder: 'AISLE-1',
  },
  pharmacy: {
    unitTab: 'Storage areas',
    unitSingular: 'storage area',
    unitAdd: 'Add storage area',
    siteTab: 'Branches',
    siteSingular: 'branch',
    // Cold storage first: a pharmacy's fridge is the one with rules
    // attached to it, so it is the one most worth recording properly.
    unitTypes: ['store_section', 'cold_storage', 'counter', 'warehouse'],
    positionPlaceholder: 'RACK-1',
  },
  restaurant: {
    unitTab: 'Storage areas',
    unitSingular: 'storage area',
    unitAdd: 'Add storage area',
    siteTab: 'Kitchens',
    siteSingular: 'kitchen',
    unitTypes: ['cold_storage', 'store_section', 'warehouse'],
    positionPlaceholder: 'SHELF-1',
  },
  vending_operator: {
    unitTab: 'Machines',
    unitSingular: 'machine',
    unitAdd: 'Add machine',
    siteTab: 'Sites',
    siteSingular: 'site',
    unitTypes: ['vending_machine', 'smart_shelf', 'warehouse'],
    positionPlaceholder: 'SLOT-1',
  },
  warehouse_operator: {
    unitTab: 'Storage areas',
    unitSingular: 'storage area',
    unitAdd: 'Add storage area',
    siteTab: 'Sites',
    siteSingular: 'site',
    unitTypes: ['warehouse', 'store_section', 'cold_storage'],
    positionPlaceholder: 'BAY-1',
  },
  // Deliberately neutral and complete. Someone who did not see themselves
  // in the list is the last person who should be handed a guess.
  other: {
    unitTab: 'Locations',
    unitSingular: 'location',
    unitAdd: 'Add location',
    siteTab: 'Sites',
    siteSingular: 'site',
    unitTypes: [
      'store_section',
      'counter',
      'cold_storage',
      'warehouse',
      'vending_machine',
      'smart_shelf',
    ],
    positionPlaceholder: 'SLOT-1',
  },
}

/**
 * Profiles store the mid-sentence form ("a store area has to stand
 * somewhere"), so headings and column names capitalise it here rather
 * than every profile carrying both spellings.
 */
export const titleCase = (text: string) => text[0].toUpperCase() + text.slice(1)

/**
 * The profile for a tenant, or the neutral one while the tenant is still
 * loading. Never guesses a specific business from a null.
 */
export function profileFor(tenant: Tenant | null): BusinessProfile {
  return BUSINESS_PROFILES[tenant?.business_type ?? 'other']
}
