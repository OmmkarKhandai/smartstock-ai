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

export interface Tenant {
  id: string
  name: string
  created_at: string
  updated_at: string
}

export interface Site {
  id: string
  name: string
  address: string | null
}

export type MachineType = 'vending_machine' | 'smart_shelf' | 'warehouse'

export interface Machine {
  id: string
  site_id: string
  type: MachineType
  name: string
  config: Record<string, unknown>
  created_at: string
}

export interface Product {
  id: string
  sku: string
  name: string
  barcode: string | null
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
  occurred_at: string
  created_at: string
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
