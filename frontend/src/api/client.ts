import type {
  Alert,
  AlertStatus,
  Machine,
  MachineType,
  Product,
  PurchaseOrder,
  PurchaseOrderStatus,
  Site,
  StockRow,
  StoragePosition,
  Supplier,
  Tenant,
  Transaction,
  User,
} from './types'

const BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

// The token lives in memory, with a copy in sessionStorage so a page
// refresh does not log you out. sessionStorage rather than localStorage:
// it dies with the tab, so a shared machine does not keep a live session
// lying around. Neither is proof against XSS — the honest fix is an
// httpOnly cookie, which needs a backend change beyond this milestone.
const TOKEN_KEY = 'smartstock.token'

let token: string | null = sessionStorage.getItem(TOKEN_KEY)

export function getToken(): string | null {
  return token
}

export function setToken(value: string | null): void {
  token = value
  if (value) sessionStorage.setItem(TOKEN_KEY, value)
  else sessionStorage.removeItem(TOKEN_KEY)
}

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options.headers,
    },
  })

  if (response.status === 401) {
    // The token expired or was revoked. Clearing it sends the app back
    // to the login screen rather than leaving every view showing an
    // error it cannot explain.
    setToken(null)
    throw new ApiError(401, 'Your session has expired. Please sign in again.')
  }

  if (!response.ok) {
    let detail = `Request failed (${response.status})`
    try {
      const body = await response.json()
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      // A non-JSON error body is not worth crashing over.
    }
    throw new ApiError(response.status, detail)
  }

  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

function query(params: Record<string, string | number | boolean | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) search.set(key, String(value))
  }
  const rendered = search.toString()
  return rendered ? `?${rendered}` : ''
}

export const api = {
  async login(email: string, password: string, tenantId?: string) {
    const body = await request<{ access_token: string }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({
        email,
        password,
        ...(tenantId ? { tenant_id: tenantId } : {}),
      }),
    })
    setToken(body.access_token)
    return body
  },

  logout() {
    setToken(null)
  },

  me: () => request<User>('/auth/me'),
  tenant: () => request<Tenant>('/tenants/me'),

  // --- sites ---
  sites: () => request<Site[]>('/sites'),
  createSite: (body: { name: string; address?: string | null }) =>
    request<Site>('/sites', { method: 'POST', body: JSON.stringify(body) }),
  updateSite: (id: string, body: { name?: string; address?: string | null }) =>
    request<Site>(`/sites/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteSite: (id: string) => request<void>(`/sites/${id}`, { method: 'DELETE' }),

  // --- machines ---
  machines: () => request<Machine[]>('/machines'),
  createMachine: (body: { site_id: string; type: MachineType; name: string }) =>
    request<Machine>('/machines', { method: 'POST', body: JSON.stringify(body) }),
  updateMachine: (id: string, body: { name?: string; site_id?: string }) =>
    request<Machine>(`/machines/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  deleteMachine: (id: string) =>
    request<void>(`/machines/${id}`, { method: 'DELETE' }),

  // --- positions ---
  positions: (machineId?: string) =>
    request<StoragePosition[]>(
      `/positions${machineId ? `?machine_id=${machineId}` : ''}`,
    ),
  createPosition: (body: { machine_id: string; code: string }) =>
    request<StoragePosition>('/positions', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // --- products ---
  products: () => request<Product[]>('/products'),
  createProduct: (body: { sku: string; name: string; barcode?: string | null }) =>
    request<Product>('/products', { method: 'POST', body: JSON.stringify(body) }),
  updateProduct: (
    id: string,
    body: { sku?: string; name?: string; barcode?: string | null },
  ) =>
    request<Product>(`/products/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  deleteProduct: (id: string) =>
    request<void>(`/products/${id}`, { method: 'DELETE' }),

  // --- suppliers ---
  suppliers: () => request<Supplier[]>('/suppliers'),
  createSupplier: (body: {
    name: string
    contact_email?: string | null
    lead_time_days?: number
  }) => request<Supplier>('/suppliers', { method: 'POST', body: JSON.stringify(body) }),
  updateSupplier: (
    id: string,
    body: { name?: string; lead_time_days?: number; is_active?: boolean },
  ) =>
    request<Supplier>(`/suppliers/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),

  // --- purchase orders ---
  purchaseOrders: (status?: PurchaseOrderStatus) =>
    request<PurchaseOrder[]>(`/purchase-orders${status ? `?status=${status}` : ''}`),
  createPurchaseOrder: (body: {
    supplier_id: string
    destination_position_id?: string | null
    lines: { product_id: string; quantity_ordered: number }[]
  }) =>
    request<PurchaseOrder>('/purchase-orders', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  // Lifecycle steps are POSTs to their own paths, not a status PATCH,
  // because each one does something: placing stamps a time, receiving
  // moves stock.
  placePurchaseOrder: (id: string) =>
    request<PurchaseOrder>(`/purchase-orders/${id}/place`, { method: 'POST' }),
  receivePurchaseOrder: (id: string) =>
    request<PurchaseOrder>(`/purchase-orders/${id}/receive`, {
      method: 'POST',
      body: JSON.stringify({}),
    }),
  cancelPurchaseOrder: (id: string) =>
    request<PurchaseOrder>(`/purchase-orders/${id}/cancel`, { method: 'POST' }),

  stock: (params: { machine_id?: string; product_id?: string } = {}) =>
    request<StockRow[]>(`/stock${query(params)}`),

  transactions: (params: { limit?: number; machine_id?: string } = {}) =>
    request<Transaction[]>(`/transactions${query({ limit: 50, ...params })}`),

  alerts: (params: { status?: AlertStatus; limit?: number } = {}) =>
    request<Alert[]>(`/alerts${query({ limit: 100, ...params })}`),

  updateAlert: (id: string, status: AlertStatus) =>
    request<Alert>(`/alerts/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    }),
}
