import { api } from '../api/client'
import type { Alert, DailyTakings, Machine, StockRow } from '../api/types'
import { useState } from 'react'
import type { BusinessProfile } from '../businessProfile'
import { titleCase } from '../businessProfile'
import { SetupChecklist } from '../components/SetupChecklist'
import { Card, Empty, ErrorNote, Loading, SeverityBadge, Stat, Table } from '../components/ui'
import { useFetch } from '../hooks'
import type { SetupTab } from '../onboarding'
import { isDismissed } from '../onboarding'

function formatDay(date: string): string {
  // `date` is a UTC calendar day, not an instant in the viewer's locale.
  // Pinning the formatter to UTC avoids a US browser relabelling a row for
  // 2026-08-19 as Aug 18 merely because midnight UTC is the prior evening.
  return new Intl.DateTimeFormat(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  }).format(new Date(`${date}T00:00:00Z`))
}

function formatMoney(amount: number, currency: string): string {
  try {
    return new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency,
    }).format(amount)
  } catch {
    // Currency is validated by the API, but retain a readable value if a
    // malformed response ever reaches the UI instead of breaking the page.
    return `${currency} ${amount.toFixed(2)}`
  }
}

function unpricedSummary(day: DailyTakings): string {
  const sales = `${day.unpriced_sales} unpriced sale${day.unpriced_sales === 1 ? '' : 's'}`
  const units = `${day.unpriced_units.toLocaleString()} unit${
    day.unpriced_units === 1 ? '' : 's'
  }`
  return `${sales} (${units})`
}

export function Dashboard({
  profile,
  tenantId,
  onGo,
}: {
  profile: BusinessProfile
  tenantId: string
  onGo: (tab: SetupTab) => void
}) {
  // Read once on mount, not on every render: dismissing has to take
  // effect immediately, and re-reading localStorage would fight the
  // state update that makes it do so.
  const [hidden, setHidden] = useState(() => isDismissed(tenantId))
  const machines = useFetch<Machine[]>(() => api.machines(), [])
  const stock = useFetch<StockRow[]>(() => api.stock(), [])
  const alerts = useFetch<Alert[]>(() => api.alerts({ status: 'open' }), [])
  const dailyTakings = useFetch<DailyTakings[]>(() => api.dailyTakings({ days: 7 }), [])

  const loading = machines.loading || stock.loading || alerts.loading
  const error = machines.error ?? stock.error ?? alerts.error

  if (error) return <ErrorNote message={error} />
  if (loading) return <Loading />

  const openAlerts = alerts.data ?? []
  const critical = openAlerts.filter((a) => a.severity === 'critical')
  const units = (stock.data ?? []).reduce((total, row) => total + row.quantity, 0)
  const machineName = new Map((machines.data ?? []).map((m) => [m.id, m.name]))

  return (
    <div className="space-y-6">
      {!hidden && (
        <SetupChecklist
          profile={profile}
          tenantId={tenantId}
          onGo={onGo}
          onDismiss={() => setHidden(true)}
        />
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label={profile.unitTab} value={(machines.data ?? []).length} />
        <Stat label="Units on hand" value={units.toLocaleString()} />
        <Stat
          label="Open alerts"
          value={openAlerts.length}
          tone={openAlerts.length ? 'warning' : 'good'}
        />
        <Stat
          label="Critical"
          value={critical.length}
          tone={critical.length ? 'critical' : 'good'}
        />
      </div>

      <Card title="Daily takings">
        {dailyTakings.error ? (
          <ErrorNote message={dailyTakings.error} />
        ) : dailyTakings.loading ? (
          <Loading />
        ) : (dailyTakings.data ?? []).length === 0 ? (
          <Empty>No sales recorded in the last seven days.</Empty>
        ) : (
          <>
            <p className="mb-4 text-sm text-slate-500">
              Prices are captured with each sale, so changing a product price never changes
              past takings. An incomplete day has one or more sales without a recorded price.
            </p>
            <Table head={['Day', 'Sales', 'Units sold', 'Takings', 'Status']}>
              {(dailyTakings.data ?? []).map((day) => (
                <tr key={day.date}>
                  <td className="whitespace-nowrap px-3 py-2 font-medium text-slate-700">
                    {formatDay(day.date)}
                  </td>
                  <td className="px-3 py-2 text-slate-600">
                    {day.sale_count.toLocaleString()}
                  </td>
                  <td className="px-3 py-2 text-slate-600">
                    {day.units_sold.toLocaleString()}
                  </td>
                  <td className="px-3 py-2 font-medium">
                    {day.takings === null ? (
                      <span className="text-amber-700">Incomplete</span>
                    ) : (
                      formatMoney(day.takings, day.currency)
                    )}
                  </td>
                  <td className="px-3 py-2 text-sm text-slate-600">
                    {day.takings === null ? (
                      <span className="text-amber-700">{unpricedSummary(day)}</span>
                    ) : (
                      <span className="text-emerald-700">Complete</span>
                    )}
                  </td>
                </tr>
              ))}
            </Table>
          </>
        )}
      </Card>

      <Card title="Open alerts">
        {openAlerts.length === 0 ? (
          <Empty>Nothing needs attention.</Empty>
        ) : (
          <Table head={['Severity', titleCase(profile.unitSingular), 'Type', 'Message']}>
            {openAlerts.slice(0, 8).map((alert) => (
              <tr key={alert.id}>
                <td className="px-3 py-2">
                  <SeverityBadge severity={alert.severity} />
                </td>
                <td className="px-3 py-2 text-slate-600">
                  {alert.machine_id ? machineName.get(alert.machine_id) ?? '—' : '—'}
                </td>
                <td className="px-3 py-2 font-mono text-xs text-slate-500">
                  {alert.alert_type}
                </td>
                <td className="px-3 py-2">{alert.message}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </div>
  )
}
