import { useEffect } from 'react'

/** While `unsaved` is true, the browser asks before it closes or reloads the page. */
export function useLeaveQuestion(unsaved: boolean) {
  useEffect(() => {
    if (!unsaved) return
    const ask = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', ask)
    return () => window.removeEventListener('beforeunload', ask)
  }, [unsaved])
}
