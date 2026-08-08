import { useState } from 'react'
import { ApiError, api } from '../api/client'
import type { Machine, MachineType, Site, StockRow, StoragePosition } from '../api/types'
import { ApiForm, Select, TextInput, Toolbar } from '../components/form'
import { Button, Card, Empty, ErrorNote, Loading, Table } from '../components/ui'
import { useFetch } from '../hooks'

const TYPE_LABEL: Record<MachineType, string> = {
  vending_machine: 'Vending machine',
  smart_shelf: 'Smart shelf',
  warehouse: 'Warehouse',
}

const TYPE_OPTIONS = (Object.keys(TYPE_LABEL) as MachineType[]).map((value) => ({
  value,
  label: TYPE_LABEL[value],
}))

export function Machines() {
  const machines = useFetch<Machine[]>(() => api.machines(), [])
  const sites = useFetch<Site[]>(() => api.sites(), [])
  const stock = useFetch<StockRow[]>(() => api.stock(), [])
  const positions = useFetch<StoragePosition[]>(() => api.positions(), [])

  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<Machine | null>(null)
  const [rowError, setRowError] = useState<string | null>(null)

  const [name, setName] = useState('')
  const [siteId, setSiteId] = useState('')
  const [type, setType] = useState<MachineType>('vending_machine')
  // A machine with nowhere to put stock is useless, and creating the
  // first position by hand afterwards is a step everyone forgets.
  const [positionCode, setPositionCode] = useState('SLOT-1')

  function startAdd() {
    setName('')
    setSiteId(sites.data?.[0]?.id ?? '')
    setType('vending_machine')
    setPositionCode('SLOT-1')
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
    const machine = await api.createMachine({ site_id: siteId, type, name })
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
        caught instanceof ApiError ? caught.message : 'Could not delete the machine.',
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
        <ErrorNote message="Create a site first — a machine has to stand somewhere." />
      ) : (
        <Toolbar open={adding} onToggle={startAdd} addLabel="Add machine">
          <ApiForm
            onSubmit={createMachineWithPosition}
            onDone={done}
            submitLabel="Create machine"
          >
            <TextInput label="Name" value={name} onChange={setName} required />
            <Select
              label="Site"
              value={siteId}
              onChange={setSiteId}
              options={(sites.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
              placeholder="Choose a site"
            />
            <Select
              label="Type"
              value={type}
              onChange={setType}
              options={TYPE_OPTIONS}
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
            onSubmit={() => api.updateMachine(editing.id, { name, site_id: siteId })}
            onDone={done}
            onCancel={() => setEditing(null)}
          >
            <TextInput label="Name" value={name} onChange={setName} required />
            <Select
              label="Site"
              value={siteId}
              onChange={setSiteId}
              options={(sites.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
            />
          </ApiForm>
        </Card>
      )}

      {rowError && <ErrorNote message={rowError} />}

      <Card title={`Machines (${rows.length})`}>
        {machines.error ? (
          <ErrorNote message={machines.error} />
        ) : machines.loading ? (
          <Loading />
        ) : rows.length === 0 ? (
          <Empty>No machines yet.</Empty>
        ) : (
          <Table head={['Name', 'Type', 'Site', 'Positions', 'Units', '']}>
            {rows.map((machine) => (
              <tr key={machine.id}>
                <td className="px-3 py-2 font-medium">{machine.name}</td>
                <td className="px-3 py-2 text-slate-600">{TYPE_LABEL[machine.type]}</td>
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
