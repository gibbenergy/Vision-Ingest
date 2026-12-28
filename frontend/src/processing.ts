import { askServer, wasStopped } from './api'
import type { ResultItem, RunSettings } from './types'

/** How a run talks to the page. */
interface Page {
  signal: AbortSignal // stops this run, and only this one
  isRemoved: (id: number) => boolean
  change: (id: number, changes: Partial<ResultItem>) => void
}

const upload = (file: File) => {
  const form = new FormData()
  form.append('file', file)
  return form
}

/**
 * Sends the files of one run to the server, one after the other.
 * Nothing is sent any more after `signal` is stopped, and a file whose card was removed is left out.
 */
export async function runFiles(items: ResultItem[], settings: RunSettings, { signal, isRemoved, change }: Page) {
  const { model, template, contextWindow, mode } = settings
  const wanted = (item: ResultItem) => !signal.aborted && !isRemoved(item.id)
  const spent = new Map<number, number>() // milliseconds per file, without waiting for the others

  /** One request for one file. The answer is null if it failed or was stopped, and the card then shows it. */
  const send = async (item: ResultItem, url: string, body: BodyInit, headers?: HeadersInit) => {
    change(item.id, { status: 'processing' })
    const start = Date.now()
    try {
      const answer = await askServer(url, { method: 'POST', body, headers, signal })
      spent.set(item.id, (spent.get(item.id) ?? 0) + Date.now() - start)
      return answer
    } catch (err) {
      change(item.id, wasStopped(err)
        ? { status: 'stopped' }
        : { status: 'error', error: err instanceof Error ? err.message : String(err) })
      return null
    }
  }

  const finish = (item: ResultItem, rawMarkdown: string, data: object) => change(item.id, {
    status: 'success', rawMarkdown, json: JSON.stringify(data, null, 2), processingTime: spent.get(item.id)
  })

  /** Takes a model out of graphics memory. If this fails, the next step may still work, only slower. */
  const makeRoom = (url: string) => fetch(url, { method: 'POST', signal }).catch(() => {})

  if (mode === 'performance') {
    // Both models stay in graphics memory, so the server does both steps in one go
    const choices = new URLSearchParams({ llm_model: model, template, context_window: String(contextWindow) })
    for (const item of items) {
      if (!wanted(item)) continue
      const answer = await send(item, `/api/ocr/process?${choices}`, upload(item.file))
      if (answer) finish(item, answer.raw_output, answer.parsed_data)
    }
    return
  }

  // Batch reads all files before the AI step. Low VRAM finishes one file at a time
  const groups = mode === 'batch' ? [items] : items.map(item => [item])
  for (const group of groups) {
    if (!group.some(wanted)) continue
    // Make room for the OCR model. Ollama keeps the AI model of the last file or run for 5 minutes
    await makeRoom('/api/llm/unload')
    const texts = new Map<ResultItem, string>()
    for (const item of group) {
      if (!wanted(item)) continue
      const answer = await send(item, '/api/ocr/extract', upload(item.file))
      if (!answer) continue
      texts.set(item, answer.markdown)
      change(item.id, { rawMarkdown: answer.markdown, ...(mode === 'batch' && { status: 'pending' }) })
    }
    if (signal.aborted || texts.size === 0) continue

    await makeRoom('/api/ocr/unload')

    for (const [item, markdown] of texts) {
      if (!wanted(item)) continue
      const question = { markdown, filename: item.file.name, llm_model: model, template, context_window: contextWindow }
      const answer = await send(item, '/api/llm/parse', JSON.stringify(question), { 'Content-Type': 'application/json' })
      if (answer) finish(item, markdown, answer.parsed_data)
    }
  }
}
