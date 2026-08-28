import { useCallback, useEffect, useState } from 'react'
import { api, setUnauthenticatedHandler } from './api/client'
import type { Tenant, User } from './api/types'
import type { BusinessProfile } from './businessProfile'
import { profileFor } from './businessProfile'
import { Button } from './components/ui'
import { Account } from './pages/Account'
import { Alerts } from './pages/Alerts'
import { Catalogue } from './pages/Catalogue'
import { Dashboard } from './pages/Dashboard'
import { Login } from './pages/Login'
import { Machines } from './pages/Machines'
import { Procurement } from './pages/Procurement'
import { Sell } from './pages/Sell'
import { Sites } from './pages/Sites'
import { Stock } from './pages/Stock'

type Tab =
  | 'dashboard'
  | 'sites'
  | 'machines'
  | 'catalogue'
  | 'stock'
  | 'sell'
  | 'procurement'
  | 'alerts'
  | 'account'

// Two of these read differently per business — a kirana shop has store
// areas in shops, a vending operator has machines on sites — so the
// labels come from the profile rather than being fixed here.
const tabsFor = (profile: BusinessProfile): { id: Tab; label: string }[] => [
  { id: 'dashboard', label: 'Dashboard' },
  { id: 'sites', label: profile.siteTab },
  { id: 'machines', label: profile.unitTab },
  { id: 'catalogue', label: 'Catalogue' },
  { id: 'stock', label: 'Stock' },
  // Next to Stock rather than at the end: selling is the thing that
  // happens most, and it is the other half of looking at a shelf.
  { id: 'sell', label: 'Sell' },
  { id: 'procurement', label: 'Procurement' },
  { id: 'alerts', label: 'Alerts' },
  // 'account' is deliberately not here. The main nav is the day's work;
  // changing a password is a once-a-year errand and reached from the
  // header instead, where the person's own name already is.
]

export default function App() {
  const [user, setUser] = useState<User | null>(null)
  const [tenant, setTenant] = useState<Tenant | null>(null)
  const [checking, setChecking] = useState(true)
  const [tab, setTab] = useState<Tab>('dashboard')

  const loadSession = useCallback(async () => {
    try {
      // The app cannot see the session cookie — it is httpOnly — so
      // "am I signed in?" is only answerable by asking the server. That
      // is also the honest question: a cookie the browser still holds
      // may carry a token that expired while the tab was closed.
      const [me, myTenant] = await Promise.all([api.me(), api.tenant()])
      setUser(me)
      setTenant(myTenant)
    } catch {
      setUser(null)
    } finally {
      setChecking(false)
    }
  }, [])

  useEffect(() => {
    // Any 401 from anywhere returns the app to the login screen.
    setUnauthenticatedHandler(() => setUser(null))
    void loadSession()
  }, [loadSession])

  if (checking) {
    return (
      <main className="flex min-h-full items-center justify-center text-sm text-slate-500">
        Loading…
      </main>
    )
  }

  const profile = profileFor(tenant)
  // Printing only, and only ever the tenant's own. The fallback covers
  // the moment before the tenant has loaded; it never overrides a real
  // one, and nothing here converts between currencies.
  const currency = tenant?.currency ?? 'INR'

  if (!user) {
    return (
      <Login
        onSignedIn={() => {
          setChecking(true)
          void loadSession()
        }}
      />
    )
  }

  return (
    <div className="min-h-full">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div>
            <h1 className="text-base font-semibold">SmartStock AI</h1>
            <p className="text-xs text-slate-500">
              {tenant?.name ?? '—'} · {user.email} · {user.role}
            </p>
          </div>
          <div className="flex gap-2">
            <Button variant="ghost" onClick={() => setTab('account')}>
              Account
            </Button>
            <Button
              variant="ghost"
              onClick={() => {
                // Fire and forget: the cookie is cleared server-side, and
                // the user should not be held on a page they asked to
                // leave if that request is slow.
                void api.logout().catch(() => undefined)
                setUser(null)
              }}
            >
              Sign out
            </Button>
          </div>
        </div>
        <nav className="mx-auto flex max-w-6xl gap-1 px-4">
          {tabsFor(profile).map((option) => (
            <button
              key={option.id}
              onClick={() => setTab(option.id)}
              className={`border-b-2 px-3 py-2 text-sm font-medium transition ${
                tab === option.id
                  ? 'border-slate-900 text-slate-900'
                  : 'border-transparent text-slate-500 hover:text-slate-800'
              }`}
            >
              {option.label}
            </button>
          ))}
        </nav>
      </header>

      <main className="mx-auto max-w-6xl p-4">
        {tab === 'dashboard' && (
          <Dashboard
            profile={profile}
            tenantId={tenant?.id ?? ''}
            onGo={(next) => setTab(next)}
          />
        )}
        {tab === 'sites' && <Sites profile={profile} />}
        {tab === 'machines' && <Machines profile={profile} />}
        {tab === 'catalogue' && <Catalogue currency={currency} />}
        {tab === 'stock' && <Stock profile={profile} />}
        {tab === 'sell' && <Sell profile={profile} currency={currency} />}
        {tab === 'procurement' && <Procurement />}
        {tab === 'alerts' && <Alerts profile={profile} />}
        {tab === 'account' && (
          <Account user={user} tenant={tenant} onTenantChange={setTenant} />
        )}
      </main>
    </div>
  )
}
