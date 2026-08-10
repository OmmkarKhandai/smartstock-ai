import { api } from '../api/client'
import type { Machine, Product, StockRow } from '../api/types'
import type { BusinessProfile } from '../businessProfile'
import { titleCase } from '../businessProfile'
import { Card, Empty, ErrorNote, Loading, Table } from '../components/ui'
import { useFetch } from '../hooks'

export function Stock({ profile }: { profile: BusinessProfile }) {
  const stock = useFetch<StockRow[]>(() => api.stock(), [])
  const machines = useFetch<Machine[]>(() => api.machines(), [])
  const products = useFetch<Product[]>(() => api.products(), [])

  const error = stock.error ?? machines.error ?? products.error
  if (error) return <ErrorNote message={error} />
  if (stock.loading || machines.loading || products.loading) return <Loading />

  const machineName = new Map((machines.data ?? []).map((m) => [m.id, m.name]))
  const productSku = new Map((products.data ?? []).map((p) => [p.id, p.sku]))

  // Batches are a stock-keeping detail, not something a person scanning
  // a list wants a row for. Summed per machine and product; the batch
  // split is still there in the API for anything that needs it.
  const summary = new Map<string, { machine: string; product: string; units: number }>()
  for (const row of stock.data ?? []) {
    const key = `${row.machine_id}:${row.product_id}`
    const existing = summary.get(key)
    if (existing) {
      existing.units += row.quantity
    } else {
      summary.set(key, {
        machine: machineName.get(row.machine_id) ?? row.machine_id.slice(0, 8),
        product: productSku.get(row.product_id) ?? row.product_id.slice(0, 8),
        units: row.quantity,
      })
    }
  }

  const rows = [...summary.values()].sort(
    (a, b) => a.machine.localeCompare(b.machine) || a.product.localeCompare(b.product),
  )

  return (
    <Card title={`Stock on hand (${rows.length} lines)`}>
      {rows.length === 0 ? (
        <Empty>No stock recorded yet.</Empty>
      ) : (
        <Table head={[titleCase(profile.unitSingular), 'Product', 'Units']}>
          {rows.map((row) => (
            <tr key={`${row.machine}:${row.product}`}>
              <td className="px-3 py-2 font-medium">{row.machine}</td>
              <td className="px-3 py-2 font-mono text-xs text-slate-600">
                {row.product}
              </td>
              <td
                className={`px-3 py-2 tabular-nums ${
                  row.units === 0 ? 'text-red-600' : ''
                }`}
              >
                {row.units.toLocaleString()}
              </td>
            </tr>
          ))}
        </Table>
      )}
    </Card>
  )
}
