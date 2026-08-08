import { api } from '../api/client'
import type { Machine, StockRow } from '../api/types'
import { Card, Empty, ErrorNote, Loading, Table } from '../components/ui'
import { useFetch } from '../hooks'

const TYPE_LABEL: Record<Machine['type'], string> = {
  vending_machine: 'Vending machine',
  smart_shelf: 'Smart shelf',
  warehouse: 'Warehouse',
}

export function Machines() {
  const machines = useFetch<Machine[]>(() => api.machines(), [])
  const stock = useFetch<StockRow[]>(() => api.stock(), [])

  if (machines.error) return <ErrorNote message={machines.error} />
  if (machines.loading) return <Loading />

  const unitsByMachine = new Map<string, number>()
  for (const row of stock.data ?? []) {
    unitsByMachine.set(
      row.machine_id,
      (unitsByMachine.get(row.machine_id) ?? 0) + row.quantity,
    )
  }

  const rows = machines.data ?? []

  return (
    <Card title={`Machines (${rows.length})`}>
      {rows.length === 0 ? (
        <Empty>No machines yet. Run the simulator to create some.</Empty>
      ) : (
        <Table head={['Name', 'Type', 'Units on hand']}>
          {rows.map((machine) => (
            <tr key={machine.id}>
              <td className="px-3 py-2 font-medium">{machine.name}</td>
              <td className="px-3 py-2 text-slate-600">
                {TYPE_LABEL[machine.type]}
              </td>
              <td className="px-3 py-2 tabular-nums">
                {stock.loading
                  ? '…'
                  : (unitsByMachine.get(machine.id) ?? 0).toLocaleString()}
              </td>
            </tr>
          ))}
        </Table>
      )}
    </Card>
  )
}
