/**
 * Recording a sale — M13 step 2.
 *
 * Until this screen existed the interface could not put a row in the
 * ledger at all: receiving a purchase order was the only route, which
 * is a strange thing to tell a shopkeeper who has just sold a bag of
 * rice. The onboarding checklist said "get some stock on the record"
 * for exactly that reason, and now says what it always meant to.
 *
 * **You sell a line that is already on the shelf, not a product from
 * the catalogue.** That is the important decision here. A transaction
 * names one exact stock row — machine, position, product *and batch* —
 * and the engine deliberately does not pick a batch for you. Offering a
 * plain product list would mean guessing a batch, and guessing `null`
 * fails outright for any shop whose stock arrived against a lot: the
 * sale would be recorded from a row holding nothing while the goods sat
 * in the batch beside it. Choosing a real shelf line makes that
 * impossible to get wrong, and stops anyone selling what is not there.
 *
 * **The person types a positive number.** Quantities in the ledger are
 * signed deltas, and a sale is negative — that is what keeps a stock
 * level equal to the sum of its own transactions. Nobody standing at a
 * counter should have to know that, so the negation happens here, once,
 * on the way out.
 *
 * **Recent sales say who served them** (M13 step 3). The name is
 * resolved by the API rather than looked up here on purpose: GET /users
 * is admin/manager only, and the person standing at the counter is
 * usually STAFF, so this screen could fetch an id and never a name.
 */

import { useState } from 'react'
import { api } from '../api/client'
import type { Batch, Machine, Product, StockRow, StoragePosition, Transaction } from '../api/types'
import { UNIT_LABEL } from '../api/types'
import type { BusinessProfile } from '../businessProfile'
import { ApiForm, NumberInput, Select } from '../components/form'
import { Card, Empty, ErrorNote, Loading, Table } from '../components/ui'
import { formatMoment, formatMoney } from '../format'
import { useFetch } from '../hooks'

/** How many of a unit to show — "3" for tins, "1.75 kg" for rice. */
function amountLabel(quantity: number, product: Product | undefined): string {
  const rounded = Number(quantity.toFixed(3))
  if (!product || product.unit === 'each') return rounded.toLocaleString()
  return `${rounded.toLocaleString()} ${product.unit}`
}

export function Sell({
  profile,
  currency,
}: {
  profile: BusinessProfile
  currency: string
}) {
  const stock = useFetch<StockRow[]>(() => api.stock(), [])
  const machines = useFetch<Machine[]>(() => api.machines(), [])
  const positions = useFetch<StoragePosition[]>(() => api.positions(), [])
  const products = useFetch<Product[]>(() => api.products(), [])
  const batches = useFetch<Batch[]>(() => api.batches(), [])
  const recent = useFetch<Transaction[]>(() => api.transactions({ limit: 50 }), [])

  const [where, setWhere] = useState('')
  const [lineId, setLineId] = useState('')
  const [quantity, setQuantity] = useState(1)
  const [receipt, setReceipt] = useState<string | null>(null)

  const error =
    stock.error ?? machines.error ?? positions.error ?? products.error ?? batches.error
  if (error) return <ErrorNote message={error} />
  if (stock.loading || machines.loading || positions.loading || products.loading) {
    return <Loading />
  }

  const machineName = new Map((machines.data ?? []).map((m) => [m.id, m.name]))
  const positionCode = new Map((positions.data ?? []).map((p) => [p.id, p.code]))
  const productById = new Map((products.data ?? []).map((p) => [p.id, p]))
  const batchCode = new Map((batches.data ?? []).map((b) => [b.id, b.batch_code]))

  // Only lines that actually hold something. A zeroed row is a real
  // record and belongs in the stock view, but it is not a thing anyone
  // can sell, and offering it would only produce a rejected sale.
  const sellable = (stock.data ?? []).filter((row) => row.quantity > 0)

  const placeOf = (row: StockRow) => `${row.machine_id}:${row.storage_position_id}`
  const placeLabel = (row: StockRow) =>
    `${machineName.get(row.machine_id) ?? 'Unknown'} · ${
      positionCode.get(row.storage_position_id) ?? 'Unknown'
    }`

  const places = new Map<string, string>()
  for (const row of sellable) places.set(placeOf(row), placeLabel(row))

  const here = sellable.filter((row) => placeOf(row) === where)
  const line = here.find((row) => row.id === lineId) ?? null
  const product = line ? productById.get(line.product_id) : undefined

  const lineLabel = (row: StockRow) => {
    const item = productById.get(row.product_id)
    const lot = row.batch_id ? ` · lot ${batchCode.get(row.batch_id) ?? '—'}` : ''
    return `${item?.sku ?? 'Unknown'} — ${amountLabel(row.quantity, item)} on hand${lot}`
  }

  // A loose or weighed product sells in fractions; a number input would
  // refuse 1.75 while its step is a whole 1.
  const step = product && (product.sold_loose || product.unit !== 'each') ? 'any' : 1
  const total =
    product && product.sale_price !== null ? quantity * product.sale_price : null
  const tooMany = line !== null && quantity > line.quantity

  function reset() {
    setQuantity(1)
    setLineId('')
    stock.reload()
    recent.reload()
  }

  const sales = (recent.data ?? []).filter((row) => row.type === 'sale')

  return (
    <div className="space-y-4">
      <Card title="Record a sale">
        {places.size === 0 ? (
          <Empty>
            Nothing is on the shelf yet. Receive a purchase order, or record a restock,
            and what arrives becomes sellable here.
          </Empty>
        ) : (
          <div className="space-y-3">
            {receipt && (
              <p className="rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
                {receipt}
              </p>
            )}

            <Select
              label={`Where (${profile.unitSingular} and position)`}
              value={where}
              onChange={(value) => {
                setWhere(value)
                // The chosen line belongs to the old place; keeping it
                // would leave a sale pointed at a shelf nobody is
                // looking at.
                setLineId('')
              }}
              options={[...places].map(([value, label]) => ({ value, label }))}
              placeholder="Choose where you sold from…"
            />

            {where !== '' && (
              <Select
                label="What sold"
                value={lineId}
                onChange={setLineId}
                options={here.map((row) => ({ value: row.id, label: lineLabel(row) }))}
                placeholder="Choose what sold…"
              />
            )}

            {line !== null && (
              <ApiForm
                onSubmit={async () => {
                  const sale = await api.createTransaction({
                    machine_id: line.machine_id,
                    storage_position_id: line.storage_position_id,
                    product_id: line.product_id,
                    // Carried from the shelf line, never chosen
                    // separately — see the note at the top of the file.
                    batch_id: line.batch_id,
                    type: 'sale',
                    // The one place the sign is applied.
                    quantity: -quantity,
                  })
                  setReceipt(
                    `Recorded ${amountLabel(quantity, product)} of ${
                      product?.sku ?? 'product'
                    }` +
                      (sale.unit_price === null
                        ? ' — no price recorded, so it will not be counted in takings.'
                        : ` for ${formatMoney(quantity * sale.unit_price, currency)}.`),
                  )
                }}
                onDone={reset}
                submitLabel="Record sale"
              >
                <NumberInput
                  label={`How many${
                    product && product.unit !== 'each'
                      ? ` (${UNIT_LABEL[product.unit].toLowerCase()})`
                      : ''
                  }`}
                  value={quantity}
                  onChange={setQuantity}
                  min={0}
                  step={step}
                  hint={`${amountLabel(line.quantity, product)} on hand.`}
                />

                {tooMany && (
                  <p className="text-sm text-amber-700">
                    That is more than this shelf holds. Recording it will be refused —
                    count the shelf and record an adjustment if the two disagree.
                  </p>
                )}

                <p className="text-sm text-slate-600">
                  {product?.sale_price === null || product?.sale_price === undefined ? (
                    <span className="text-amber-700">
                      {product?.sku ?? 'This product'} has no price yet. The sale is still
                      recorded, and that day&rsquo;s takings stay untotalled until it has
                      one. Price it in the Catalogue.
                    </span>
                  ) : (
                    <>
                      {amountLabel(quantity, product)} ×{' '}
                      {formatMoney(product.sale_price, currency)} ={' '}
                      <span className="font-medium text-slate-800">
                        {total === null ? '—' : formatMoney(total, currency)}
                      </span>
                    </>
                  )}
                </p>
              </ApiForm>
            )}
          </div>
        )}
      </Card>

      <Card title="Recent sales">
        {recent.error ? (
          <ErrorNote message={recent.error} />
        ) : recent.loading ? (
          <Loading />
        ) : sales.length === 0 ? (
          <Empty>No sales recorded yet.</Empty>
        ) : (
          <Table head={['When', 'Product', 'Amount', 'Taken', 'Served by']}>
            {sales.map((sale) => {
              const item = productById.get(sale.product_id)
              // Ledger quantities are signed, so a sale is negative.
              const sold = Math.abs(sale.quantity)
              return (
                <tr key={sale.id}>
                  <td className="whitespace-nowrap px-3 py-2 text-slate-600">
                    {formatMoment(sale.occurred_at)}
                  </td>
                  <td className="px-3 py-2 font-mono text-xs">{item?.sku ?? '—'}</td>
                  <td className="px-3 py-2 tabular-nums text-slate-600">
                    {amountLabel(sold, item)}
                  </td>
                  <td className="px-3 py-2 tabular-nums">
                    {sale.unit_price === null ? (
                      <span className="text-amber-700">Not priced</span>
                    ) : (
                      formatMoney(sold * sale.unit_price, currency)
                    )}
                  </td>
                  <td className="px-3 py-2 text-slate-600">
                    {/* Blank, not "Unknown": rows predating the column
                        were served by someone, and the ledger simply did
                        not write it down. */}
                    {sale.recorded_by_name ?? <span className="text-slate-400">—</span>}
                  </td>
                </tr>
              )
            })}
          </Table>
        )}
      </Card>
    </div>
  )
}
