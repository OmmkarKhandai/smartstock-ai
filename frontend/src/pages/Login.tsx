import { useState } from 'react'
import { ApiError, api } from '../api/client'
import { BUSINESS_TYPE_LABEL } from '../api/types'
import type { BusinessType } from '../api/types'
import { BUSINESS_PROFILES } from '../businessProfile'
import { Button, ErrorNote } from '../components/ui'

type Mode = 'signin' | 'signup'

const BUSINESS_TYPES = Object.keys(BUSINESS_TYPE_LABEL) as BusinessType[]

const FIELD =
  'mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-500'

// The backend refuses anything shorter, and bcrypt ignores past 72 bytes.
// Said here rather than discovered through a 422.
const MIN_PASSWORD = 8

export function Login({ onSignedIn }: { onSignedIn: () => void }) {
  const [mode, setMode] = useState<Mode>('signin')

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [tenantName, setTenantName] = useState('')
  const [fullName, setFullName] = useState('')

  // Starts empty, with no option pre-selected. A default would be the
  // app answering its own question and quietly deciding a pharmacy is a
  // vending operator, which is the thing this field exists to prevent.
  const [businessType, setBusinessType] = useState<BusinessType | ''>('')

  // Emails are unique per tenant, not globally, so the same address can
  // exist in two tenants. The backend answers 409 in that case and this
  // field appears then — asking everyone for it up front would be noise
  // for the many to serve the few.
  const [tenantId, setTenantId] = useState('')
  const [needsTenant, setNeedsTenant] = useState(false)

  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  function switchTo(next: Mode) {
    setMode(next)
    setError(null)
    setNeedsTenant(false)
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      if (mode === 'signup') {
        // Signing up also signs you in: the response sets the session
        // cookie, so there is no reason to make someone type the same
        // details twice.
        await api.signup({
          tenant_name: tenantName,
          business_type: businessType as BusinessType,
          email,
          password,
          full_name: fullName || null,
        })
      } else {
        await api.login(email, password, tenantId || undefined)
      }
      onSignedIn()
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 409 && mode === 'signin') {
        setNeedsTenant(true)
        setError('That email exists in more than one tenant. Enter the tenant id.')
      } else if (caught instanceof ApiError) {
        setError(caught.message)
      } else {
        setError(mode === 'signup' ? 'Could not create the account.' : 'Sign in failed.')
      }
    } finally {
      setBusy(false)
    }
  }

  const isSignup = mode === 'signup'
  // The moment they answer the question, the "what next" line answers in
  // their words. Before that it falls back to the neutral profile.
  const nextSteps = BUSINESS_PROFILES[businessType || 'other']

  return (
    <main className="flex min-h-full items-center justify-center p-6">
      <form
        onSubmit={submit}
        className="w-full max-w-sm space-y-4 rounded-lg border border-slate-200 bg-white p-6 shadow-sm"
      >
        <div>
          <h1 className="text-lg font-semibold">SmartStock AI</h1>
          <p className="text-sm text-slate-500">
            {isSignup
              ? 'Create an account and its workspace'
              : 'Sign in to your workspace'}
          </p>
        </div>

        <div className="flex rounded-md border border-slate-200 p-0.5 text-sm">
          {(['signin', 'signup'] as Mode[]).map((option) => (
            <button
              key={option}
              type="button"
              onClick={() => switchTo(option)}
              className={`flex-1 rounded px-3 py-1.5 font-medium transition ${
                mode === option
                  ? 'bg-slate-900 text-white'
                  : 'text-slate-600 hover:bg-slate-50'
              }`}
            >
              {option === 'signin' ? 'Sign in' : 'Create account'}
            </button>
          ))}
        </div>

        {error && <ErrorNote message={error} />}

        {isSignup && (
          <label className="block text-sm">
            <span className="font-medium text-slate-700">What are you managing?</span>
            <select
              required
              value={businessType}
              onChange={(e) => setBusinessType(e.target.value as BusinessType)}
              className={FIELD}
            >
              <option value="" disabled>
                Choose one…
              </option>
              {BUSINESS_TYPES.map((value) => (
                <option key={value} value={value}>
                  {BUSINESS_TYPE_LABEL[value]}
                </option>
              ))}
            </select>
            <span className="mt-1 block text-xs text-slate-500">
              This shapes the words and options you see. An admin can change
              it later.
            </span>
          </label>
        )}

        {isSignup && (
          <label className="block text-sm">
            <span className="font-medium text-slate-700">Company or team name</span>
            <input
              required
              value={tenantName}
              onChange={(e) => setTenantName(e.target.value)}
              placeholder="Sharma General Store"
              className={FIELD}
            />
            <span className="mt-1 block text-xs text-slate-500">
              This creates your workspace. You'll be its admin, and nobody
              outside it can see your data.
            </span>
          </label>
        )}

        <label className="block text-sm">
          <span className="font-medium text-slate-700">Email</span>
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className={FIELD}
          />
        </label>

        {isSignup && (
          <label className="block text-sm">
            <span className="font-medium text-slate-700">Your name (optional)</span>
            <input
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className={FIELD}
            />
          </label>
        )}

        <label className="block text-sm">
          <span className="font-medium text-slate-700">Password</span>
          <input
            type="password"
            required
            minLength={isSignup ? MIN_PASSWORD : undefined}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={FIELD}
          />
          {isSignup && (
            <span className="mt-1 block text-xs text-slate-500">
              At least {MIN_PASSWORD} characters.
            </span>
          )}
        </label>

        {needsTenant && (
          <label className="block text-sm">
            <span className="font-medium text-slate-700">Tenant id</span>
            <input
              value={tenantId}
              onChange={(e) => setTenantId(e.target.value)}
              className={`${FIELD} font-mono text-xs`}
            />
          </label>
        )}

        <Button type="submit" disabled={busy}>
          {busy
            ? isSignup
              ? 'Creating…'
              : 'Signing in…'
            : isSignup
              ? 'Create account'
              : 'Sign in'}
        </Button>

        <p className="text-xs text-slate-500">
          {isSignup
            ? `Your workspace starts empty — add a ${nextSteps.siteSingular}, then a ${nextSteps.unitSingular}, then products.`
            : 'No account yet? Choose “Create account” above.'}
        </p>
      </form>
    </main>
  )
}
