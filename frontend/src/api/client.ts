import type {
  Alert,
  AlertStatus,
  Batch,
  BusinessType,
  DailyTakings,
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
  TrackingMode,
  Transaction,
  TransactionType,
  UnitOfMeasure,
  User,
} from './types'

const BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

// The app holds no token at all.
//
// It used to keep one in sessionStorage, where any injected script could
// read it and carry it away. The server now sets the access token in an
// httpOnly cookie, which JavaScript cannot read — so an XSS can act as
// the user while the page is open, but cannot steal a credential to use
// later or somewhere else.
//
// The cost of an ambient credential is CSRF: the browser attaches the
// cookie to requests whoever caused them. The server therefore requires
// a matching CSRF token on writes, which is why every request carries
// `credentials: 'include'` and mutating ones echo the readable CSRF
// cookie back in a header.
const CSRF_COOKIE = 'smartstock_csrf'

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS'])

function readCookie(name: string): string {
  const match = document.cookie.match(
    new RegExp(`(?:^|;\\s*)${name}=([^;]*)`),
  )
  return match ? decodeURIComponent(match[1]) : ''
}

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// Called when the server says the session is gone, so the app can return
// to the login screen from wherever it happens to be.
let onUnauthenticated: (() => void) | null = null

export function setUnauthenticatedHandler(handler: () => void): void {
  onUnauthenticated = handler
}

async function request<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const method = (options.method ?? 'GET').toUpperCase()
  const csrf = SAFE_METHODS.has(method) ? '' : readCookie(CSRF_COOKIE)

  const response = await fetch(`${BASE_URL}${path}`, {
    ...options,
    // Without this the browser sends no cookies cross-origin, and every
    // request would be anonymous.
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      ...(csrf ? { 'X-CSRF-Token': csrf } : {}),
      ...options.headers,
    },
  })

  if (response.status === 401) {
    // The session expired. Nothing to clear locally — the cookie is the
    // server's to set — but the app still needs to go back to the login
    // screen rather than leave every view showing an unexplained error.
    onUnauthenticated?.()
    throw new ApiError(401, 'Your session has expired. Please sign in again.')
  }

  if (!response.ok) {
    let detail = `Request failed (${response.status})`
    try {
      const body = await response.json()
      if (typeof body.detail === 'string') {
        detail = body.detail
      } else if (Array.isArray(body.detail)) {
        // FastAPI returns validation errors as a list of objects, not a
        // string, so every 422 used to read "Request failed (422)" — the
        // server's actual explanation was fetched and then thrown away.
        const messages = body.detail
          .map((item: { msg?: unknown }) =>
            typeof item?.msg === 'string'
              ? // Pydantic prefixes its own custom errors with
                // "Value error, ", which is noise to the person reading.
                item.msg.replace(/^Value error,\s*/, '')
              : '',
          )
          .filter(Boolean)
        if (messages.length > 0) detail = messages.join('. ')
      }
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
    // The response body carries a token for machine clients; the browser
    // ignores it and relies on the httpOnly cookie the server set.
    return request<{ access_token: string }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({
        email,
        password,
        ...(tenantId ? { tenant_id: tenantId } : {}),
      }),
    })
  },

  // Creates a tenant *and* its first admin together — the only account
  // that can exist without an existing admin to invite it. Every later
  // user is created by an admin through POST /users.
  signup: (body: {
    tenant_name: string
    business_type: BusinessType
    email: string
    password: string
    full_name?: string | null
  }) =>
    request<{ user: User; access_token: string }>('/auth/signup', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // Only the server can clear an httpOnly cookie, so logout is a request
  // rather than a local variable being set to null.
  logout: () => request<void>('/auth/logout', { method: 'POST' }),

  // Ends every other session for this account, so the browser is left
  // holding fresh cookies the server set on this response. Nothing to
  // store here — the reply's token is for machine clients.
  changePassword: (currentPassword: string, newPassword: string) =>
    request<{ access_token: string }>('/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    }),

  me: () => request<User>('/auth/me'),
  tenant: () => request<Tenant>('/tenants/me'),
  // Admin only. `timezone` decides which day a sale counts towards, so
  // it changes a number every person in the tenant reads.
  updateTenant: (body: { name?: string; currency?: string; timezone?: string }) =>
    request<Tenant>('/tenants/me', { method: 'PATCH', body: JSON.stringify(body) }),

  // --- sites ---
  sites: () => request<Site[]>('/sites'),
  createSite: (body: { name: string; address?: string | null }) =>
    request<Site>('/sites', { method: 'POST', body: JSON.stringify(body) }),
  updateSite: (id: string, body: { name?: string; address?: string | null }) =>
    request<Site>(`/sites/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteSite: (id: string) => request<void>(`/sites/${id}`, { method: 'DELETE' }),

  // --- machines ---
  machines: () => request<Machine[]>('/machines'),
  createMachine: (body: {
    site_id: string
    type: MachineType
    name: string
    tracking_mode?: TrackingMode
  }) => request<Machine>('/machines', { method: 'POST', body: JSON.stringify(body) }),
  updateMachine: (
    id: string,
    body: { name?: string; site_id?: string; tracking_mode?: TrackingMode },
  ) =>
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
  createProduct: (body: {
    sku: string
    name: string
    barcode?: string | null
    unit?: UnitOfMeasure
    sold_loose?: boolean
    sale_price?: number | null
  }) => request<Product>('/products', { method: 'POST', body: JSON.stringify(body) }),
  updateProduct: (
    id: string,
    body: {
      sku?: string
      name?: string
      barcode?: string | null
      unit?: UnitOfMeasure
      sold_loose?: boolean
      sale_price?: number | null
    },
  ) =>
    request<Product>(`/products/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  deleteProduct: (id: string) =>
    request<void>(`/products/${id}`, { method: 'DELETE' }),

  batches: () => request<Batch[]>('/batches'),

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

  // The only way a stock level moves. Quantities are signed deltas, so a
  // sale is a negative number. Sell.tsx does that conversion in one
  // place, where a person types the positive amount they actually sold.
  createTransaction: (body: {
    machine_id: string
    storage_position_id: string
    product_id: string
    batch_id?: string | null
    type: TransactionType
    quantity: number
  }) =>
    request<Transaction>('/transactions', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // A UTC calendar-day report rather than a sum based on the browser's
  // local time. The server includes quiet days so a run of zeros is not
  // mistaken for missing history.
  dailyTakings: (params: { days?: number } = {}) =>
    request<DailyTakings[]>(`/takings/daily${query({ days: 7, ...params })}`),

  alerts: (params: { status?: AlertStatus; limit?: number } = {}) =>
    request<Alert[]>(`/alerts${query({ limit: 100, ...params })}`),

  updateAlert: (id: string, status: AlertStatus) =>
    request<Alert>(`/alerts/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    }),
}
