import { useState } from 'react'
import { ApiError, api } from '../api/client'
import { Button, ErrorNote } from '../components/ui'

export function Login({ onSignedIn }: { onSignedIn: () => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  // Emails are unique per tenant, not globally, so the same address can
  // exist in two tenants. The backend answers 409 in that case and this
  // field appears — asking for it up front would be noise for everyone
  // else.
  const [tenantId, setTenantId] = useState('')
  const [needsTenant, setNeedsTenant] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.login(email, password, tenantId || undefined)
      onSignedIn()
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 409) {
        setNeedsTenant(true)
        setError('That email exists in more than one tenant. Enter the tenant id.')
      } else {
        setError(caught instanceof ApiError ? caught.message : 'Sign in failed.')
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="flex min-h-full items-center justify-center p-6">
      <form
        onSubmit={submit}
        className="w-full max-w-sm space-y-4 rounded-lg border border-slate-200 bg-white p-6 shadow-sm"
      >
        <div>
          <h1 className="text-lg font-semibold">SmartStock AI</h1>
          <p className="text-sm text-slate-500">Sign in to your tenant</p>
        </div>

        {error && <ErrorNote message={error} />}

        <label className="block text-sm">
          <span className="font-medium text-slate-700">Email</span>
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 outline-none focus:border-slate-500"
          />
        </label>

        <label className="block text-sm">
          <span className="font-medium text-slate-700">Password</span>
          <input
            type="password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 outline-none focus:border-slate-500"
          />
        </label>

        {needsTenant && (
          <label className="block text-sm">
            <span className="font-medium text-slate-700">Tenant id</span>
            <input
              value={tenantId}
              onChange={(e) => setTenantId(e.target.value)}
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 font-mono text-xs outline-none focus:border-slate-500"
            />
          </label>
        )}

        <Button type="submit" disabled={busy}>
          {busy ? 'Signing in…' : 'Sign in'}
        </Button>

        <p className="text-xs text-slate-500">
          No account? The simulator creates one each run and prints the login.
        </p>
      </form>
    </main>
  )
}
