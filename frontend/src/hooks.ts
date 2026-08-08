import { useCallback, useEffect, useState } from 'react'
import { ApiError } from './api/client'

interface Fetched<T> {
  data: T | null
  error: string | null
  loading: boolean
  reload: () => void
}

/**
 * Run an API call and track its three real states.
 *
 * Loading, loaded and failed are separate on purpose. Collapsing them —
 * treating "no data yet" as "no data" — is what produces a screen that
 * confidently reports zero alerts while the request is still in flight.
 */
export function useFetch<T>(fetcher: () => Promise<T>, deps: unknown[] = []): Fetched<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [nonce, setNonce] = useState(0)

  const reload = useCallback(() => setNonce((n) => n + 1), [])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)

    fetcher()
      .then((result) => {
        // A response that arrives after the component moved on must not
        // be written into state — that is the classic React memory leak
        // warning, and worse, it can show stale data.
        if (!cancelled) setData(result)
      })
      .catch((caught: unknown) => {
        if (cancelled) return
        setError(caught instanceof ApiError ? caught.message : 'Something went wrong.')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })

    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, nonce])

  return { data, error, loading, reload }
}
