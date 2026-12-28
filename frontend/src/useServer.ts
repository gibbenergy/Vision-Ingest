import { useEffect, useState } from 'react'
import { askServer } from './api'

/**
 * connecting: the server hasn't answered yet, silent: not for half a minute,
 * loading: it works, but the OCR model isn't ready, failed: the OCR model couldn't be loaded.
 */
export type ServerState = 'connecting' | 'silent' | 'loading' | 'failed' | 'ready'

export interface Hardware {
  cuda_available: boolean
  gpu_name?: string
  vram_total?: number
  vram_used?: number
  ram_total?: number
  ram_used?: number
}

/** Follows the server for as long as the page is open, however long it takes to start. */
export function useServer() {
  const [state, setState] = useState<ServerState>('connecting')
  const [hardware, setHardware] = useState<Hardware | null>(null)

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>
    let ended = false
    let missed = 0
    let wasReady = false

    const look = async () => {
      const health = await askServer('/api/health', {}).catch(() => null)
      if (ended) return
      let now: ServerState
      if (health) {
        missed = 0
        setHardware(health)
        now = health.ocr_model === 'loading' || health.ocr_model === 'failed' ? health.ocr_model : 'ready'
        // Batch and Low VRAM mode load it again and again. The card of the file shows that already
        if (now === 'ready') wasReady = true
        else if (now === 'loading' && wasReady) now = 'ready'
      } else {
        now = ++missed > 30 ? 'silent' : 'connecting'
      }
      setState(now)
      timer = setTimeout(look, health && now !== 'loading' ? 5000 : 1000)
    }
    look()
    return () => {
      ended = true
      clearTimeout(timer)
    }
  }, [])

  return { state, hardware }
}
