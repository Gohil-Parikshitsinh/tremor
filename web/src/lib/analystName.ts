import { useCallback, useEffect, useState } from 'react'

const STORAGE_KEY = 'tremor.analystName'

function readStoredName(): string {
  try {
    return window.localStorage.getItem(STORAGE_KEY) ?? ''
  } catch {
    return ''
  }
}

/** The analyst's display name, kept in `localStorage`.
 *
 * There is no login yet (see the header's note to the user): this is the
 * only identity the app has, and it is what `reviewed_by` / the audit log
 * "actor" are filled in with when an alert is reviewed.
 */
export function useAnalystName(): [string, (name: string) => void] {
  const [name, setNameState] = useState<string>(() => readStoredName())

  useEffect(() => {
    function onStorage(event: StorageEvent) {
      if (event.key === STORAGE_KEY) {
        setNameState(event.newValue ?? '')
      }
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  const setName = useCallback((next: string) => {
    setNameState(next)
    try {
      if (next) {
        window.localStorage.setItem(STORAGE_KEY, next)
      } else {
        window.localStorage.removeItem(STORAGE_KEY)
      }
    } catch {
      // localStorage can throw (private mode / quota); the in-memory state
      // still works for the rest of the session.
    }
  }, [])

  return [name, setName]
}
