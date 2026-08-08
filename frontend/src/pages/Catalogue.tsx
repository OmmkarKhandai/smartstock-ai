import { useState } from 'react'
import { ApiError, api } from '../api/client'
import type { Product } from '../api/types'
import { ApiForm, TextInput, Toolbar } from '../components/form'
import { Button, Card, Empty, ErrorNote, Loading, Table } from '../components/ui'
import { useFetch } from '../hooks'

export function Catalogue() {
  const products = useFetch<Product[]>(() => api.products(), [])
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<Product | null>(null)
  const [rowError, setRowError] = useState<string | null>(null)

  const [sku, setSku] = useState('')
  const [name, setName] = useState('')
  const [barcode, setBarcode] = useState('')

  function startAdd() {
    setSku('')
    setName('')
    setBarcode('')
    setEditing(null)
    setAdding((open) => !open)
  }

  function startEdit(product: Product) {
    setEditing(product)
    setAdding(false)
    setSku(product.sku)
    setName(product.name)
    setBarcode(product.barcode ?? '')
  }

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
            api.createProduct({ sku, name, barcode: barcode || null })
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
          <Table head={['SKU', 'Name', 'Barcode', '']}>
            {(products.data ?? []).map((product) => (
              <tr key={product.id}>
                <td className="px-3 py-2 font-mono text-xs">{product.sku}</td>
                <td className="px-3 py-2 font-medium">{product.name}</td>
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
