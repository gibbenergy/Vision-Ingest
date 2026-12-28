/** True when a request ended because you pressed Stop. */
export const wasStopped = (err: unknown) => (err as Error | null)?.name === 'AbortError'

/** Sends a request to the local server. Every failure becomes an Error with a message for the user. */
export async function askServer(url: string, options: RequestInit) {
  const response = await fetch(url, options).catch(err => {
    if (wasStopped(err)) throw err
    throw new Error("The app can't be reached. Is it still running?")
  })
  const data = await response.json().catch(err => {
    if (wasStopped(err)) throw err
    return null // not an answer from the server itself, for example because it's closed
  })
  // The server knows every address this page uses, unless it was started before an update
  if (response.status === 404) {
    throw new Error("The app was updated, but its server is still the old version. Close the app's two windows and run start.bat again.")
  }
  if (!response.ok || !data) {
    const reason = data?.detail
    throw new Error(typeof reason === 'string' ? reason : "The server isn't answering. Its window may show why.")
  }
  return data
}
