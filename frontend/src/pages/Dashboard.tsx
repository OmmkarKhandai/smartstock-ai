import { api } from '../api/client'
import type { Alert, Machine, StockRow } from '../api/types'
import { useState } from 'react'
import type { BusinessProfile } from '../businessProfile'
import { titleCase } from '../businessProfile'
import { SetupChecklist } from '../components/SetupChecklist'
import { Card, Empty, ErrorNote, Loading, SeverityBadge, Stat, Table } from '../components/ui'
import { useFetch } from '../hooks'
import type { SetupTab } from '../onboarding'
import { isDismissed } from '../onboarding'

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
