import { useState } from 'react'
import { ApiError, api } from '../api/client'
import type { Tenant, User } from '../api/types'
import { ApiForm, TextInput } from '../components/form'
import { Card } from '../components/ui'

/**
 * Your own account, and the one thing you could never do to it.
 *
 * A password used to be set once — by an admin creating the user — and
 * never changed by anyone. Someone who suspected theirs was known had
 * no way to act on it. This is the screen that fixes that.
 *
 * The warning below is not decoration. Changing a password ends every
 * session the account has, which is the point when the reason for
 * changing it is that the password leaked; but it also signs the person
 * out of their own till and phone, and being surprised by that at a
 * counter mid-shift is worse than being told first.
 */
export function Account({
  user,
  tenant,
  onTenantChange,
}: {
  user: User
  tenant: Tenant | null
  onTenantChange: (tenant: Tenant) => void
}) {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [done, setDone] = useState(false)
  const [zone, setZone] = useState(tenant?.timezone ?? 'UTC')
  const [zoneSaved, setZoneSaved] = useState(false)

  // Checked here as well as by the server, because the server cannot
  // check it at all — it never sees the second copy. This is the one
  // validation that genuinely belongs in the browser.
  const mismatch = confirm.length > 0 && next !== confirm

  return (
    <div className="space-y-4">
      <Card title="Your account">
        <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[auto_1fr]">
          <dt className="font-medium text-slate-700">Email</dt>
          <dd className="text-slate-600">{user.email}</dd>
          <dt className="font-medium text-slate-700">Name</dt>
          <dd className="text-slate-600">{user.full_name ?? '—'}</dd>
          <dt className="font-medium text-slate-700">Role</dt>
          <dd className="text-slate-600">{user.role}</dd>
        </dl>
      </Card>

      {user.role === 'admin' && (
        <Card title="Shop settings">
          <div className="space-y-3">
            <p className="text-sm text-slate-600">
              Your timezone decides which day a sale counts towards. Takings
              are totalled by your own calendar days, not UTC — so an evening
              sale lands on the evening it happened.
            </p>
            <ApiForm
              submitLabel="Save timezone"
              onSubmit={async () => {
                // Handled here rather than in onDone, which takes no
                // argument — the updated tenant has to reach App so the
                // rest of the app is not left showing the old zone.
                const updated = await api.updateTenant({ timezone: zone })
                onTenantChange(updated)
                setZoneSaved(true)
              }}
              onDone={() => undefined}
            >
              <TextInput
                label="Timezone"
                value={zone}
                onChange={(value) => {
                  setZone(value)
                  setZoneSaved(false)
                }}
                required
                placeholder="Asia/Kolkata"
              />
              <p className="text-xs text-slate-500">
                An IANA name such as <code>Asia/Kolkata</code> or{' '}
                <code>UTC</code>. Not an offset like +05:30, which would be
                wrong for half the year anywhere the clocks change.
              </p>
              {zoneSaved && (
                <p className="text-sm text-green-700">Timezone saved.</p>
              )}
            </ApiForm>
          </div>
        </Card>
      )}

      <Card title="Change password">
        {done ? (
          <p className="text-sm text-slate-600">
            Password changed. Every other device signed in to this account has
            been signed out.
          </p>
        ) : (
          <div className="space-y-3">
            <p className="text-sm text-slate-600">
              Changing your password signs out every other device using this
              account. You will stay signed in here.
            </p>
            <ApiForm
              submitLabel="Change password"
              onSubmit={() => {
                if (next !== confirm) {
                  // An ApiError rather than a plain one: ApiForm shows
                  // an ApiError's own message and replaces anything
                  // else with "Something went wrong", which would hide
                  // the one thing the person needs to be told. 422 is
                  // what the server would answer if it could see both.
                  throw new ApiError(422, 'The two new passwords do not match.')
                }
                return api.changePassword(current, next)
              }}
              onDone={() => {
                setCurrent('')
                setNext('')
                setConfirm('')
                setDone(true)
              }}
            >
              <TextInput
                label="Current password"
                type="password"
                value={current}
                onChange={setCurrent}
                required
              />
              <TextInput
                label="New password"
                type="password"
                value={next}
                onChange={setNext}
                required
                placeholder="At least 8 characters"
              />
              <TextInput
                label="Confirm new password"
                type="password"
                value={confirm}
                onChange={setConfirm}
                required
              />
              {mismatch && (
                <p className="text-sm text-red-600">
                  The two new passwords do not match.
                </p>
              )}
            </ApiForm>
          </div>
        )}
      </Card>
    </div>
  )
}
