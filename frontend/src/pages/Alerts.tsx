import { useState } from 'react'
import { ApiError, api } from '../api/client'
import type { Alert, AlertStatus, Machine } from '../api/types'
import type { BusinessProfile } from '../businessProfile'
import { titleCase } from '../businessProfile'
import {
  Button,
  Card,
  Empty,
  ErrorNote,
  Loading,
  SeverityBadge,
  Table,
} from '../components/ui'
import { useFetch } from '../hooks'

const FILTERS: { label: string; value: AlertStatus | 'all' }[] = [
  { label: 'Open', value: 'open' },
  { label: 'Acknowledged', value: 'acknowledged' },
  { label: 'Resolved', value: 'resolved' },
  { label: 'All', value: 'all' },
]

export function Alerts({ profile }: { profile: BusinessProfile }) {
  const [filter, setFilter] = useState<AlertStatus | 'all'>('open')
  const [actionError, setActionError] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)

  const alerts = useFetch<Alert[]>(
    () => api.alerts(filter === 'all' ? {} : { status: filter }),
    [filter],
  )
  const machines = useFetch<Machine[]>(() => api.machines(), [])

  async function update(id: string, status: AlertStatus) {
    setBusyId(id)
    setActionError(null)
    try {
      await api.updateAlert(id, status)
      alerts.reload()
    } catch (caught) {
      setActionError(
        caught instanceof ApiError ? caught.message : 'Could not update the alert.',
      )
    } finally {
      setBusyId(null)
    }
  }

  const machineName = new Map((machines.data ?? []).map((m) => [m.id, m.name]))
  const rows = alerts.data ?? []

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        {FILTERS.map((option) => (
          <button
            key={option.value}
            onClick={() => setFilter(option.value)}
            className={`rounded-md px-3 py-1.5 text-sm font-medium transition ${
              filter === option.value
                ? 'bg-slate-900 text-white'
                : 'border border-slate-300 text-slate-700 hover:bg-slate-50'
            }`}
          >
            {option.label}
          </button>
        ))}
      </div>

      {actionError && <ErrorNote message={actionError} />}

      <Card title={`Alerts (${rows.length})`}>
        {alerts.error ? (
          <ErrorNote message={alerts.error} />
        ) : alerts.loading ? (
          <Loading />
        ) : rows.length === 0 ? (
          <Empty>Nothing here.</Empty>
        ) : (
          <Table
            head={[
              'Severity',
              titleCase(profile.unitSingular),
              'Type',
              'Message',
              'Status',
              '',
            ]}
          >
            {rows.map((alert) => (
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
                <td className="px-3 py-2 text-slate-600">{alert.status}</td>
                <td className="px-3 py-2">
                  <div className="flex gap-2">
                    {/* Staff can move status but not severity — the person
                        who fixed it should be able to close it. */}
                    {alert.status === 'open' && (
                      <Button
                        variant="ghost"
                        disabled={busyId === alert.id}
                        onClick={() => update(alert.id, 'acknowledged')}
                      >
                        Acknowledge
                      </Button>
                    )}
                    {alert.status !== 'resolved' && (
                      <Button
                        disabled={busyId === alert.id}
                        onClick={() => update(alert.id, 'resolved')}
                      >
                        Resolve
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </div>
  )
}
