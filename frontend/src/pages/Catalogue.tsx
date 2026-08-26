import { useState } from 'react'
import { ApiError, api } from '../api/client'
import type { Product, UnitOfMeasure } from '../api/types'
import { UNIT_LABEL } from '../api/types'
import { ApiForm, Checkbox, Select, TextInput, Toolbar } from '../components/form'
import { Button, Card, Empty, ErrorNote, Loading, Table } from '../components/ui'
import { formatMoney } from '../format'
import { useFetch } from '../hooks'

const UNIT_OPTIONS = (Object.keys(UNIT_LABEL) as UnitOfMeasure[]).map((value) => ({
  value,
  label: UNIT_LABEL[value],
}))

export function Catalogue({ currency }: { currency: string }) {
  const products = useFetch<Product[]>(() => api.products(), [])
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<Product | null>(null)
  const [rowError, setRowError] = useState<string | null>(null)

  const [sku, setSku] = useState('')
  const [name, setName] = useState('')
  const [barcode, setBarcode] = useState('')
  const [unit, setUnit] = useState<UnitOfMeasure>('each')
  const [soldLoose, setSoldLoose] = useState(false)
  // Held as a string, not a number, because "" and 0 are different
  // answers here: blank means nobody has priced this, zero means it is
  // genuinely given away. A numeric state would collapse the two.
  const [price, setPrice] = useState('')

  function startAdd() {
    setSku('')
    setName('')
    setBarcode('')
    setUnit('each')
    setSoldLoose(false)
    setPrice('')
    setEditing(null)
    setAdding((open) => !open)
  }

  function startEdit(product: Product) {
    setEditing(product)
    setAdding(false)
    setSku(product.sku)
    setName(product.name)
    setBarcode(product.barcode ?? '')
    setUnit(product.unit)
    setSoldLoose(product.sold_loose)
    setPrice(product.sale_price === null ? '' : String(product.sale_price))
  }

  /** Blank clears the price; anything else is sent as a number. */
  const priceForApi = () => (price.trim() === '' ? null : Number(price))

  function done() {
    setAdding(false)
    setEditing(null)
    products.reload()
  }

  async function remove(product: Product) {
    setRowError(null)
    try {
      await api.deleteProduct(product.id)
      products.reload()
    } catch (caught) {
      setRowError(
        caught instanceof ApiError ? caught.message : 'Could not delete the product.',
      )
    }
  }

  const fields = (
    <>
      <TextInput label="SKU" value={sku} onChange={setSku} required />
      <TextInput label="Name" value={name} onChange={setName} required />
      <TextInput
        label="Barcode (optional)"
        value={barcode}
        onChange={setBarcode}
        placeholder="EAN / UPC"
      />
      <Select label="Sold by" value={unit} onChange={setUnit} options={UNIT_OPTIONS} />
      <TextInput
        label="Price per unit (optional)"
        value={price}
        onChange={setPrice}
        type="number"
        placeholder="Leave blank if not priced yet"
      />
      <Checkbox
        label="Sold loose"
        hint="Scooped or poured out, so the amount is never exact — rice from a sack, oil from a tin. A sealed 1 kg packet is not loose."
        checked={soldLoose}
        onChange={setSoldLoose}
      />
    </>
  )

  return (
    <div className="space-y-4">
      <Toolbar open={adding} onToggle={startAdd} addLabel="Add product">
        <ApiForm
          onSubmit={() =>
            // Empty string means "no barcode", not an empty barcode —
            // the column is nullable and unique per tenant, so sending
            // "" would make a second blank product collide.
            api.createProduct({
              sku,
              name,
              barcode: barcode || null,
              unit,
              sold_loose: soldLoose,
              sale_price: priceForApi(),
            })
          }
          onDone={done}
          submitLabel="Create product"
        >
          {fields}
        </ApiForm>
      </Toolbar>

      {editing && (
        <Card title={`Editing ${editing.sku}`}>
          <ApiForm
            onSubmit={() =>
              api.updateProduct(editing.id, {
                sku,
                name,
                barcode: barcode || null,
                unit,
                sold_loose: soldLoose,
                sale_price: priceForApi(),
              })
            }
            onDone={done}
            onCancel={() => setEditing(null)}
          >
            {fields}
          </ApiForm>
        </Card>
      )}

      {rowError && <ErrorNote message={rowError} />}

      <Card title={`Products (${(products.data ?? []).length})`}>
        {products.error ? (
          <ErrorNote message={products.error} />
        ) : products.loading ? (
          <Loading />
        ) : (products.data ?? []).length === 0 ? (
          <Empty>No products yet.</Empty>
        ) : (
          <Table head={['SKU', 'Name', 'Sold by', 'Price', 'Barcode', '']}>
            {(products.data ?? []).map((product) => (
              <tr key={product.id}>
                <td className="px-3 py-2 font-mono text-xs">{product.sku}</td>
                <td className="px-3 py-2 font-medium">{product.name}</td>
                <td className="px-3 py-2 text-slate-600">
                  {product.unit === 'each' ? 'Each' : UNIT_LABEL[product.unit]}
                  {product.sold_loose && (
                    <span className="ml-1 rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800">
                      loose
                    </span>
                  )}
                </td>
                <td className="px-3 py-2 tabular-nums">
                  {product.sale_price === null ? (
                    // Not the same as free, and not shown as though it
                    // were: an unpriced product sells without a price
                    // and leaves that day's takings untotalled.
                    <span className="text-amber-700">Not priced</span>
                  ) : (
                    formatMoney(product.sale_price, currency)
                  )}
                </td>
                <td className="px-3 py-2 font-mono text-xs text-slate-500">
                  {product.barcode ?? '—'}
                </td>
                <td className="px-3 py-2">
                  <div className="flex justify-end gap-2">
                    <Button variant="ghost" onClick={() => startEdit(product)}>
                      Edit
                    </Button>
                    <Button variant="ghost" onClick={() => remove(product)}>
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
