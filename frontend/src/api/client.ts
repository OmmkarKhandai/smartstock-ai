import type {
  Alert,
  AlertStatus,
  Machine,
  Product,
  StockRow,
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
  machines: () => request<Machine[]>('/machines'),
  products: () => request<Product[]>('/products'),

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
