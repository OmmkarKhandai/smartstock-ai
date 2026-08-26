import { useState, type FormEvent, type ReactNode } from 'react'
import { ApiError } from '../api/client'
import { Button, ErrorNote } from './ui'

const FIELD =
  'mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-500'

export function Field({
  label,
  children,
}: {
  label: string
  children: ReactNode
}) {
  return (
    <label className="block text-sm">
      <span className="font-medium text-slate-700">{label}</span>
      {children}
    </label>
  )
}

export function TextInput({
  label,
  value,
  onChange,
  required,
  placeholder,
  type = 'text',
}: {
  label: string
  value: string
  onChange: (value: string) => void
  required?: boolean
  placeholder?: string
  type?: string
}) {
  return (
    <Field label={label}>
      <input
        type={type}
        value={value}
        required={required}
        placeholder={placeholder}
        onChange={(e) => onChange(e.target.value)}
        className={FIELD}
      />
    </Field>
  )
}

export function NumberInput({
  label,
  value,
  onChange,
  min,
  // A number input rejects 1.5 while its step is the default 1, so
  // anything sold by weight has to pass "any". Leaving the default
  // alone keeps every existing caller behaving exactly as before.
  step,
  hint,
}: {
  label: string
  value: number
  onChange: (value: number) => void
  min?: number
  step?: number | 'any'
  hint?: string
}) {
  return (
    <Field label={label}>
      <input
        type="number"
        value={value}
        min={min}
        step={step}
        onChange={(e) => onChange(Number(e.target.value))}
        className={FIELD}
      />
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </Field>
  )
}

export function Checkbox({
  label,
  hint,
  checked,
  onChange,
}: {
  label: string
  hint?: string
  checked: boolean
  onChange: (checked: boolean) => void
}) {
  return (
    <label className="flex items-start gap-2 text-sm">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 h-4 w-4 rounded border-slate-300"
      />
      <span>
        <span className="font-medium text-slate-700">{label}</span>
        {hint && <span className="block text-xs text-slate-500">{hint}</span>}
      </span>
    </label>
  )
}

export function Select<T extends string>({
  label,
  value,
  onChange,
  options,
  placeholder,
}: {
  label: string
  value: T | ''
  onChange: (value: T) => void
  options: { value: T; label: string }[]
  placeholder?: string
}) {
  return (
    <Field label={label}>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value as T)}
        className={FIELD}
      >
        {placeholder && <option value="">{placeholder}</option>}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </Field>
  )
}

/**
 * A form that submits to the API and reports what came back.
 *
 * The error is shown where the user is looking — beside the fields they
 * just filled in — because a 409 from a duplicate SKU is information
 * about *this form*, not a system fault to bury in a toast. The API's
 * own message is used verbatim: it already says which field clashed.
 */
export function ApiForm({
  children,
  onSubmit,
  onDone,
  submitLabel = 'Save',
  onCancel,
}: {
  children: ReactNode
  onSubmit: () => Promise<unknown>
  onDone: () => void
  submitLabel?: string
  onCancel?: () => void
}) {
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await onSubmit()
      onDone()
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'Something went wrong.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="space-y-3">
      {error && <ErrorNote message={error} />}
      {children}
      <div className="flex gap-2 pt-1">
        <Button type="submit" disabled={busy}>
          {busy ? 'Saving…' : submitLabel}
        </Button>
        {onCancel && (
          <Button variant="ghost" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  )
}

export function Toolbar({
  open,
  onToggle,
  addLabel,
  children,
}: {
  open: boolean
  onToggle: () => void
  addLabel: string
  children: ReactNode
}) {
  return (
    <div className="space-y-3">
      <Button variant={open ? 'ghost' : 'primary'} onClick={onToggle}>
        {open ? 'Cancel' : addLabel}
      </Button>
      {open && (
        <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          {children}
        </div>
      )}
    </div>
  )
}
