import { useCallback, useState } from 'react'

/** Small `useState`-with-localStorage-persistence hook, scoped to this page
 * only (`web/src/labelling/`): the dashboard never reads these keys. */
export function useLocalStorage(key: string, initial = '') {
  const [value, setValue] = useState<string>(() => {
    try {
      return window.localStorage.getItem(key) ?? initial
    } catch {
      return initial
    }
  })

  const update = useCallback(
    (next: string) => {
      setValue(next)
      try {
        if (next) {
          window.localStorage.setItem(key, next)
        } else {
          window.localStorage.removeItem(key)
        }
      } catch {
        // localStorage can throw in private-browsing/quota-exceeded cases;
        // the in-memory value above still works for this session.
      }
    },
    [key],
  )

  return [value, update] as const
}
