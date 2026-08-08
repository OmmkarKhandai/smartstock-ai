import { useState } from 'react'
import { ApiError, api } from '../api/client'
import type {
  Product,
  PurchaseOrder,
  PurchaseOrderStatus,
  StoragePosition,
  Supplier,
} from '../api/types'
import { ApiForm, NumberInput, Select, TextInput, Toolbar } from '../components/form'
import { Button, Card, Empty, ErrorNote, Loading, Table } from '../components/ui'
import { useFetch } from '../hooks'

const STATUS_STYLE: Record<PurchaseOrderStatus, string> = {
  draft: 'bg-slate-100 text-slate-700',
  placed: 'bg-blue-100 text-blue-800',
  received: 'bg-emerald-100 text-emerald-800',
  cancelled: 'bg-slate-100 text-slate-500',
}

export function Procurement() {
  const suppliers = useFetch<Supplier[]>(() => api.suppliers(), [])
  const orders = useFetch<PurchaseOrder[]>(() => api.purchaseOrders(), [])
  const products = useFetch<Product[]>(() => api.products(), [])
  const positions = useFetch<StoragePosition[]>(() => api.positions(), [])

  const [addingSupplier, setAddingSupplier] = useState(false)
  const [addingOrder, setAddingOrder] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)

  const [supplierName, setSupplierName] = useState('')
  const [leadTime, setLeadTime] = useState(7)

  const [orderSupplier, setOrderSupplier] = useState('')
  const [orderProduct, setOrderProduct] = useState('')
  const [orderQuantity, setOrderQuantity] = useState(100)
  const [orderPosition, setOrderPosition] = useState('')

  async function step(
    id: string,
    action: (id: string) => Promise<unknown>,
  ) {
    setBusyId(id)
    setActionError(null)
    try {
      await action(id)
      orders.reload()
    } catch (caught) {
      setActionError(
        caught instanceof ApiError ? caught.message : 'Could not update the order.',
      )
    } finally {
      setBusyId(null)
    }
  }

  const productSku = new Map((products.data ?? []).map((p) => [p.id, p.sku]))
  const supplierName_ = new Map((suppliers.data ?? []).map((s) => [s.id, s.name]))
  const activeSuppliers = (suppliers.data ?? []).filter((s) => s.is_active)

  return (
    <div className="space-y-6">
      <section className="space-y-3">
        <Toolbar
          open={addingSupplier}
          onToggle={() => {
            setSupplierName('')
            setLeadTime(7)
            setAddingSupplier((open) => !open)
          }}
          addLabel="Add supplier"
        >
          <ApiForm
            onSubmit={() =>
              api.createSupplier({ name: supplierName, lead_time_days: leadTime })
            }
            onDone={() => {
              setAddingSupplier(false)
              suppliers.reload()
            }}
            submitLabel="Create supplier"
          >
            <TextInput label="Name" value={supplierName} onChange={setSupplierName} required />
            <NumberInput
              label="Lead time (days)"
              value={leadTime}
              onChange={setLeadTime}
              min={0}
            />
          </ApiForm>
        </Toolbar>

        <Card title={`Suppliers (${(suppliers.data ?? []).length})`}>
          {suppliers.loading ? (
            <Loading />
          ) : (suppliers.data ?? []).length === 0 ? (
            <Empty>No suppliers yet.</Empty>
          ) : (
            <Table head={['Name', 'Lead time', 'Active', '']}>
              {(suppliers.data ?? []).map((supplier) => (
                <tr key={supplier.id}>
                  <td className="px-3 py-2 font-medium">{supplier.name}</td>
                  <td className="px-3 py-2 tabular-nums text-slate-600">
                    {supplier.lead_time_days} days
                  </td>
                  <td className="px-3 py-2 text-slate-600">
                    {supplier.is_active ? 'yes' : 'no'}
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex justify-end">
                      {/* Deactivate, never delete: a supplier with orders
                          cannot be removed without orphaning history. */}
                      <Button
                        variant="ghost"
                        onClick={async () => {
                          await api.updateSupplier(supplier.id, {
                            is_active: !supplier.is_active,
                          })
                          suppliers.reload()
                        }}
                      >
                        {supplier.is_active ? 'Deactivate' : 'Reactivate'}
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
      </section>

      <section className="space-y-3">
        {activeSuppliers.length === 0 || (products.data ?? []).length === 0 ? (
          <ErrorNote message="An order needs an active supplier and at least one product." />
        ) : (
          <Toolbar
            open={addingOrder}
            onToggle={() => {
              setOrderSupplier(activeSuppliers[0]?.id ?? '')
              setOrderProduct(products.data?.[0]?.id ?? '')
              setOrderPosition(positions.data?.[0]?.id ?? '')
              setOrderQuantity(100)
              setAddingOrder((open) => !open)
            }}
            addLabel="Raise purchase order"
          >
            <ApiForm
              onSubmit={() =>
                api.createPurchaseOrder({
                  supplier_id: orderSupplier,
                  destination_position_id: orderPosition || null,
                  lines: [
                    { product_id: orderProduct, quantity_ordered: orderQuantity },
                  ],
                })
              }
              onDone={() => {
                setAddingOrder(false)
                orders.reload()
              }}
              submitLabel="Create draft"
            >
              <Select
                label="Supplier"
                value={orderSupplier}
                onChange={setOrderSupplier}
                options={activeSuppliers.map((s) => ({ value: s.id, label: s.name }))}
              />
              <Select
                label="Product"
                value={orderProduct}
                onChange={setOrderProduct}
                options={(products.data ?? []).map((p) => ({
                  value: p.id,
                  label: `${p.sku} — ${p.name}`,
                }))}
              />
              <NumberInput
                label="Quantity"
                value={orderQuantity}
                onChange={setOrderQuantity}
                min={1}
              />
              <Select
                label="Deliver to"
                value={orderPosition}
                onChange={setOrderPosition}
                options={(positions.data ?? []).map((p) => ({
                  value: p.id,
                  label: p.code,
                }))}
                placeholder="Decide on receipt"
              />
            </ApiForm>
          </Toolbar>
        )}

        {actionError && <ErrorNote message={actionError} />}

        <Card title={`Purchase orders (${(orders.data ?? []).length})`}>
          {orders.error ? (
            <ErrorNote message={orders.error} />
          ) : orders.loading ? (
            <Loading />
          ) : (orders.data ?? []).length === 0 ? (
            <Empty>No purchase orders yet.</Empty>
          ) : (
            <Table head={['Supplier', 'Lines', 'Status', '']}>
              {(orders.data ?? []).map((order) => (
                <tr key={order.id}>
                  <td className="px-3 py-2 font-medium">
                    {supplierName_.get(order.supplier_id) ?? '—'}
                  </td>
                  <td className="px-3 py-2 text-slate-600">
                    {order.lines
                      .map(
                        (line) =>
                          `${productSku.get(line.product_id) ?? '?'} ×${
                            line.quantity_ordered
                          }${
                            order.status === 'received'
                              ? ` (got ${line.quantity_received})`
                              : ''
                          }`,
                      )
                      .join(', ')}
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${
                        STATUS_STYLE[order.status]
                      }`}
                    >
                      {order.status}
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex justify-end gap-2">
                      {/* Only the transitions the backend actually allows
                          from here — offering a dead button teaches the
                          user the app is unreliable. */}
                      {order.status === 'draft' && (
                        <Button
                          disabled={busyId === order.id}
                          onClick={() => step(order.id, api.placePurchaseOrder)}
                        >
                          Place
                        </Button>
                      )}
                      {order.status === 'placed' && (
                        <Button
                          disabled={busyId === order.id}
                          onClick={() => step(order.id, api.receivePurchaseOrder)}
                        >
                          Receive
                        </Button>
                      )}
                      {(order.status === 'draft' || order.status === 'placed') && (
                        <Button
                          variant="ghost"
                          disabled={busyId === order.id}
                          onClick={() => step(order.id, api.cancelPurchaseOrder)}
                        >
                          Cancel
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
      </section>
    </div>
  )
}
