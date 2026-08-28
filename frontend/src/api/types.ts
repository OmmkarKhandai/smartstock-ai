// Shapes returned by the backend. Hand-written rather than generated:
// the app touches a small part of the API, and a generated client would
// be a lot of code nobody reads to save typing these few.

export type Role = 'admin' | 'manager' | 'staff'

export interface User {
  id: string
  tenant_id: string
  email: string
  full_name: string | null
  role: Role
  is_active: boolean
  created_at: string
}

// What the tenant operates, answered once at signup. It describes the
// business; an individual location still carries its own MachineType.
export type BusinessType =
  | 'vending_operator'
  | 'kirana_store'
  | 'retail_chain'
  | 'pharmacy'
  | 'restaurant'
  | 'warehouse_operator'
  | 'other'

// Ordered as it should appear in the form, not alphabetically — the
// list doubles as the question's options, so one edit changes both.
export const BUSINESS_TYPE_LABEL: Record<BusinessType, string> = {
  kirana_store: 'Kirana / general store',
  retail_chain: 'Retail shop or chain',
  pharmacy: 'Medical shop or pharmacy',
  restaurant: 'Restaurant or kitchen',
  vending_operator: 'Vending machines',
  warehouse_operator: 'Warehouse or distribution',
  other: 'Something else',
}

export interface Tenant {
  id: string
  name: string
  business_type: BusinessType
  // How to print an amount. Nothing converts between currencies.
  currency: string
  // Which day a sale counts towards. An IANA name ("Asia/Kolkata"), not
  // an offset -- an offset is wrong twice a year wherever clocks change.
  timezone: string
  created_at: string
  updated_at: string
}

export interface Site {
  id: string
  name: string
  address: string | null
}

// Where stock sits inside a site. "Machine" is the historical name and
// stays in the API; which of these a tenant is *offered*, and what they
// are called on screen, comes from the business profile.
export type MachineType =
  | 'vending_machine'
  | 'smart_shelf'
  | 'warehouse'
  | 'store_section'
  | 'counter'
  | 'cold_storage'

// Whether stock leaving here is recorded by itself or by a person who
// may forget. Only manual locations get staleness alerts and estimates.
export type TrackingMode = 'reported' | 'manual'

export const TRACKING_MODE_LABEL: Record<TrackingMode, string> = {
  reported: 'Reports itself',
  manual: 'Recorded by hand',
}

export interface Machine {
  id: string
  site_id: string
  type: MachineType
  tracking_mode: TrackingMode
  name: string
  config: Record<string, unknown>
  created_at: string
}

// What a quantity of a product counts. `sold_loose` is a different
// question: whether stock leaves in amounts nobody measures exactly —
// rice from a sack, oil from a tin. Those are the ones that drift.
export type UnitOfMeasure = 'each' | 'kg' | 'g' | 'litre' | 'ml'

export const UNIT_LABEL: Record<UnitOfMeasure, string> = {
  each: 'Each (countable items)',
  kg: 'Kilograms',
  g: 'Grams',
  litre: 'Litres',
  ml: 'Millilitres',
}

export interface Product {
  id: string
  sku: string
  name: string
  barcode: string | null
  unit: UnitOfMeasure
  sold_loose: boolean
  // What it currently sells for, per unit. Null is "nobody has priced
  // this yet", which is not the same as free: selling an unpriced
  // product records a sale with no price, and leaves that day's takings
  // untotalled rather than quietly short.
  sale_price: number | null
}

export interface Batch {
  id: string
  product_id: string
  batch_code: string
  expiry_date: string | null
  unit_cost: number | null
}

export interface StockRow {
  id: string
  machine_id: string
  storage_position_id: string
  product_id: string
  batch_id: string | null
  quantity: number
  updated_at: string
}

export type TransactionType = 'sale' | 'restock' | 'adjustment'

export interface Transaction {
  id: string
  machine_id: string
  product_id: string
  type: TransactionType
  quantity: number
  // A sale remembers the price that applied when it happened. A product
  // can be repriced later, so reports must never multiply old sales by
  // its current price. Non-sales and sales made before pricing are null.
  unit_price: number | null
  occurred_at: string
  created_at: string
  // Who recorded the row, stamped by the server from the token. Null on
  // rows written before the ledger tracked this, which is not the same
  // as nobody having served them.
  recorded_by: string | null
  // Resolved server-side, because GET /users is admin/manager only and
  // the person reading the sale screen is usually staff — they would
  // otherwise see an id and never a name. Falls back to the email.
  recorded_by_name: string | null
}

// One tenant-scoped UTC calendar day of sales. `takings` is deliberately
// nullable: a partial cash total looks trustworthy while omitting sales.
// A zero is real (for example, a free item); null means at least one sale
// did not have a price when it was recorded.
export interface DailyTakings {
  date: string
  currency: string
  sale_count: number
  units_sold: number
  takings: number | null
  unpriced_sales: number
  unpriced_units: number
}

export interface Supplier {
  id: string
  name: string
  contact_email: string | null
  lead_time_days: number
  is_active: boolean
}

export type PurchaseOrderStatus = 'draft' | 'placed' | 'received' | 'cancelled'

export interface PurchaseOrderLine {
  id: string
  product_id: string
  quantity_ordered: number
  quantity_received: number
}

export interface PurchaseOrder {
  id: string
  supplier_id: string
  destination_position_id: string | null
  status: PurchaseOrderStatus
  reference: string | null
  expected_at: string | null
  placed_at: string | null
  received_at: string | null
  lines: PurchaseOrderLine[]
  created_at: string
}

export interface StoragePosition {
  id: string
  machine_id: string
  parent_position_id: string | null
  code: string
}

export type AlertSeverity = 'info' | 'warning' | 'critical'
export type AlertStatus = 'open' | 'acknowledged' | 'resolved'

export interface Alert {
  id: string
  machine_id: string | null
  alert_type: string
  severity: AlertSeverity
  message: string
  status: AlertStatus
  created_at: string
  updated_at: string
}
