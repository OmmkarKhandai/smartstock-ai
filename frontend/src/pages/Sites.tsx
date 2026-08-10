import { useState } from 'react'
import { ApiError, api } from '../api/client'
import type { Machine, Site } from '../api/types'
import type { BusinessProfile } from '../businessProfile'
import { ApiForm, TextInput, Toolbar } from '../components/form'
import { Button, Card, Empty, ErrorNote, Loading, Table } from '../components/ui'
import { useFetch } from '../hooks'

export function Sites({ profile }: { profile: BusinessProfile }) {
  const sites = useFetch<Site[]>(() => api.sites(), [])
  const machines = useFetch<Machine[]>(() => api.machines(), [])

  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<Site | null>(null)
  const [rowError, setRowError] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [address, setAddress] = useState('')

  function done() {
    setAdding(false)
    setEditing(null)
    sites.reload()
  }

  async function remove(site: Site) {
    setRowError(null)
    try {
      await api.deleteSite(site.id)
      sites.reload()
    } catch (caught) {
      setRowError(
        caught instanceof ApiError
          ? caught.message
          : `Could not delete the ${profile.siteSingular}.`,
      )
    }
  }

  const machineCount = new Map<string, number>()
  for (const machine of machines.data ?? []) {
    machineCount.set(machine.site_id, (machineCount.get(machine.site_id) ?? 0) + 1)
  }
  const rows = sites.data ?? []

  const fields = (
    <>
      <TextInput label="Name" value={name} onChange={setName} required />
      <TextInput label="Address (optional)" value={address} onChange={setAddress} />
    </>
  )

  return (
    <div className="space-y-4">
      <Toolbar
        open={adding}
        onToggle={() => {
          setName('')
          setAddress('')
          setEditing(null)
          setAdding((open) => !open)
        }}
        addLabel={`Add ${profile.siteSingular}`}
      >
        <ApiForm
          onSubmit={() => api.createSite({ name, address: address || null })}
          onDone={done}
          submitLabel={`Create ${profile.siteSingular}`}
        >
          {fields}
        </ApiForm>
      </Toolbar>

      {editing && (
        <Card title={`Editing ${editing.name}`}>
          <ApiForm
            onSubmit={() =>
              api.updateSite(editing.id, { name, address: address || null })
            }
            onDone={done}
            onCancel={() => setEditing(null)}
          >
            {fields}
          </ApiForm>
        </Card>
      )}

      {rowError && <ErrorNote message={rowError} />}

      <Card title={`${profile.siteTab} (${rows.length})`}>
        {sites.error ? (
          <ErrorNote message={sites.error} />
        ) : sites.loading ? (
          <Loading />
        ) : rows.length === 0 ? (
          <Empty>
            No {profile.siteTab.toLowerCase()} yet. Everything else hangs off one
            of these.
          </Empty>
        ) : (
          <Table head={['Name', 'Address', profile.unitTab, '']}>
            {rows.map((site) => (
              <tr key={site.id}>
                <td className="px-3 py-2 font-medium">{site.name}</td>
                <td className="px-3 py-2 text-slate-600">{site.address ?? '—'}</td>
                <td className="px-3 py-2 tabular-nums text-slate-600">
                  {machineCount.get(site.id) ?? 0}
                </td>
                <td className="px-3 py-2">
                  <div className="flex justify-end gap-2">
                    <Button
                      variant="ghost"
                      onClick={() => {
                        setEditing(site)
                        setAdding(false)
                        setName(site.name)
                        setAddress(site.address ?? '')
                      }}
                    >
                      Edit
                    </Button>
                    <Button variant="ghost" onClick={() => remove(site)}>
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
