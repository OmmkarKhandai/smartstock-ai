import { useState } from 'react'
import { ApiError, api } from '../api/client'
import type {
  Machine,
  MachineType,
  Site,
  StockRow,
  StoragePosition,
  TrackingMode,
} from '../api/types'
import { TRACKING_MODE_LABEL } from '../api/types'
import type { BusinessProfile } from '../businessProfile'
import { MACHINE_TYPE_LABEL, titleCase } from '../businessProfile'
import { ApiForm, Select, TextInput, Toolbar } from '../components/form'
import { Button, Card, Empty, ErrorNote, Loading, Table } from '../components/ui'
import { useFetch } from '../hooks'

// Mirrors default_tracking_mode() on the server, so the form shows what
// the server would choose rather than leaving it blank and surprising
// people afterwards. The server still decides what is stored.
const defaultTrackingMode = (type: MachineType): TrackingMode =>
  type === 'vending_machine' || type === 'smart_shelf' ? 'reported' : 'manual'

export function Machines({ profile }: { profile: BusinessProfile }) {
  const machines = useFetch<Machine[]>(() => api.machines(), [])
  const sites = useFetch<Site[]>(() => api.sites(), [])
  const stock = useFetch<StockRow[]>(() => api.stock(), [])
  const positions = useFetch<StoragePosition[]>(() => api.positions(), [])

  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<Machine | null>(null)
  const [rowError, setRowError] = useState<string | null>(null)

  const [name, setName] = useState('')
  const [siteId, setSiteId] = useState('')
  const [type, setType] = useState<MachineType>(profile.unitTypes[0])
  // A unit with nowhere to put stock is useless, and creating the
  // first position by hand afterwards is a step everyone forgets.
  const [positionCode, setPositionCode] = useState(profile.positionPlaceholder)

  // Left unset on create so the server derives it from the type. Editing
  // an existing one is where a person overrides that.
  const [trackingMode, setTrackingMode] = useState<TrackingMode>('manual')

  const typeOptions = profile.unitTypes.map((value) => ({
    value,
    label: MACHINE_TYPE_LABEL[value],
  }))

  const trackingOptions = (Object.keys(TRACKING_MODE_LABEL) as TrackingMode[]).map(
    (value) => ({ value, label: TRACKING_MODE_LABEL[value] }),
  )

  function startAdd() {
    setName('')
    setSiteId(sites.data?.[0]?.id ?? '')
    setType(profile.unitTypes[0])
    setTrackingMode(defaultTrackingMode(profile.unitTypes[0]))
    setPositionCode(profile.positionPlaceholder)
    setEditing(null)
    setAdding((open) => !open)
  }

  function done() {
    setAdding(false)
    setEditing(null)
    machines.reload()
    positions.reload()
  }

  async function createMachineWithPosition() {
    const machine = await api.createMachine({
      site_id: siteId,
      type,
      name,
      tracking_mode: trackingMode,
    })
    if (positionCode.trim()) {
      await api.createPosition({ machine_id: machine.id, code: positionCode.trim() })
    }
    return machine
  }

  async function remove(machine: Machine) {
    setRowError(null)
    try {
      await api.deleteMachine(machine.id)
      machines.reload()
    } catch (caught) {
      setRowError(
        caught instanceof ApiError
          ? caught.message
          : `Could not delete the ${profile.unitSingular}.`,
      )
    }
  }

  const unitsByMachine = new Map<string, number>()
  for (const row of stock.data ?? []) {
    unitsByMachine.set(
      row.machine_id,
      (unitsByMachine.get(row.machine_id) ?? 0) + row.quantity,
    )
  }
  const positionCount = new Map<string, number>()
  for (const position of positions.data ?? []) {
    positionCount.set(
      position.machine_id,
      (positionCount.get(position.machine_id) ?? 0) + 1,
    )
  }
  const siteName = new Map((sites.data ?? []).map((s) => [s.id, s.name]))
  const rows = machines.data ?? []

  return (
    <div className="space-y-4">
      {(sites.data ?? []).length === 0 && !sites.loading ? (
        <ErrorNote
          message={`Create a ${profile.siteSingular} first — a ${profile.unitSingular} has to stand somewhere.`}
        />
      ) : (
        <Toolbar open={adding} onToggle={startAdd} addLabel={profile.unitAdd}>
          <ApiForm
            onSubmit={createMachineWithPosition}
            onDone={done}
            submitLabel={profile.unitAdd}
          >
            <TextInput label="Name" value={name} onChange={setName} required />
            <Select
              label={titleCase(profile.siteSingular)}
              value={siteId}
              onChange={setSiteId}
              options={(sites.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
              placeholder={`Choose a ${profile.siteSingular}`}
            />
            <Select
              label="Type"
              value={type}
              onChange={(next) => {
                setType(next)
                setTrackingMode(defaultTrackingMode(next))
              }}
              options={typeOptions}
            />
            <TextInput
              label="First storage position"
              value={positionCode}
              onChange={setPositionCode}
              placeholder="Leave blank to add one later"
            />
          </ApiForm>
        </Toolbar>
      )}

      {editing && (
        <Card title={`Editing ${editing.name}`}>
          <ApiForm
            onSubmit={() =>
              api.updateMachine(editing.id, {
                name,
                site_id: siteId,
                tracking_mode: trackingMode,
              })
            }
            onDone={done}
            onCancel={() => setEditing(null)}
          >
            <TextInput label="Name" value={name} onChange={setName} required />
            <Select
              label={titleCase(profile.siteSingular)}
              value={siteId}
              onChange={setSiteId}
              options={(sites.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
            />
            <Select
              label="How stock leaving here is recorded"
              value={trackingMode}
              onChange={setTrackingMode}
              options={trackingOptions}
            />
          </ApiForm>
        </Card>
      )}

      {rowError && <ErrorNote message={rowError} />}

      <Card title={`${profile.unitTab} (${rows.length})`}>
        {machines.error ? (
          <ErrorNote message={machines.error} />
        ) : machines.loading ? (
          <Loading />
        ) : rows.length === 0 ? (
          <Empty>No {profile.unitTab.toLowerCase()} yet.</Empty>
        ) : (
          <Table
            head={[
              'Name',
              'Type',
              titleCase(profile.siteSingular),
              'Positions',
              'Units',
              '',
            ]}
          >
            {rows.map((machine) => (
              <tr key={machine.id}>
                <td className="px-3 py-2 font-medium">{machine.name}</td>
                <td className="px-3 py-2 text-slate-600">
                  {MACHINE_TYPE_LABEL[machine.type]}
                  {machine.tracking_mode === 'manual' && (
                    <span className="ml-1 rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">
                      by hand
                    </span>
                  )}
                </td>
                <td className="px-3 py-2 text-slate-600">
                  {siteName.get(machine.site_id) ?? '—'}
                </td>
                <td className="px-3 py-2 tabular-nums text-slate-600">
                  {positionCount.get(machine.id) ?? 0}
                </td>
                <td className="px-3 py-2 tabular-nums">
                  {stock.loading
                    ? '…'
                    : (unitsByMachine.get(machine.id) ?? 0).toLocaleString()}
                </td>
                <td className="px-3 py-2">
                  <div className="flex justify-end gap-2">
                    <Button
                      variant="ghost"
                      onClick={() => {
                        setEditing(machine)
                        setAdding(false)
                        setName(machine.name)
                        setSiteId(machine.site_id)
                        setTrackingMode(machine.tracking_mode)
                      }}
                    >
                      Edit
                    </Button>
                    <Button variant="ghost" onClick={() => remove(machine)}>
                      Delete
                    </Button>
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
