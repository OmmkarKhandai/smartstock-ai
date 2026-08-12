import { api } from '../api/client'
import type { Machine, Product, Site, Transaction } from '../api/types'
import type { BusinessProfile } from '../businessProfile'
import { useFetch } from '../hooks'
import type { SetupTab } from '../onboarding'
import { dismiss, setupState, setupTitle } from '../onboarding'
import { Button } from './ui'

/**
 * The first thing a new account sees, and nothing at all once the shop
 * is running.
 *
 * It disappears in two ways, and both matter. On its own, the moment
 * every step is genuinely done — nobody should have to dismiss a
 * finished checklist. And by hand, for someone who knows what they are
 * doing and does not want the hand-holding.
 */
export function SetupChecklist({
  profile,
  tenantId,
  onGo,
  onDismiss,
}: {
  profile: BusinessProfile
  tenantId: string
  onGo: (tab: SetupTab) => void
  onDismiss: () => void
}) {
  const sites = useFetch<Site[]>(() => api.sites(), [])
  const machines = useFetch<Machine[]>(() => api.machines(), [])
  const products = useFetch<Product[]>(() => api.products(), [])
  const ledger = useFetch<Transaction[]>(() => api.transactions({ limit: 1 }), [])

  // Render nothing until every answer is in. A checklist that says "no
  // products yet" while the request is still in flight would tell a
  // shop with a full catalogue to go and build one.
  if (sites.loading || machines.loading || products.loading || ledger.loading) {
    return null
  }
  if (sites.error || machines.error || products.error || ledger.error) {
    // The dashboard below has its own error reporting. Two error
    // messages about the same failed session is noise.
    return null
  }

  const state = setupState(profile, {
    sites: (sites.data ?? []).length,
    units: (machines.data ?? []).length,
    products: (products.data ?? []).length,
    ledgerRows: (ledger.data ?? []).length,
  })

  if (state.complete) return null

  return (
    <section className="rounded-lg border border-slate-300 bg-slate-50 p-4">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-slate-800">
            {setupTitle(profile)}
          </h2>
          <p className="text-xs text-slate-500">
            {state.done} of {state.total} done. Each one ticks itself when
            the thing exists.
          </p>
        </div>
        <Button
          variant="ghost"
          onClick={() => {
            dismiss(tenantId)
            onDismiss()
          }}
        >
          Hide this
        </Button>
      </header>

      <ol className="mt-3 space-y-2">
        {state.steps.map((step) => (
          <li
            key={step.id}
            className="flex items-start gap-3 rounded-md border border-slate-200 bg-white px-3 py-2"
          >
            <span
              aria-hidden="true"
              className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                step.done
                  ? 'bg-emerald-100 text-emerald-700'
                  : 'bg-slate-100 text-slate-400'
              }`}
            >
              {step.done ? '✓' : ''}
            </span>
            <span className="min-w-0 flex-1">
              <span
                className={`block text-sm font-medium ${
                  step.done ? 'text-slate-400 line-through' : 'text-slate-800'
                }`}
              >
                {step.label}
              </span>
              {!step.done && (
                <span className="block text-xs text-slate-500">{step.hint}</span>
              )}
            </span>
            {!step.done && (
              <Button variant="ghost" onClick={() => onGo(step.tab)}>
                Go
              </Button>
            )}
          </li>
        ))}
      </ol>
    </section>
  )
}
