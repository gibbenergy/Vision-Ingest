import { afterEach, beforeAll, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { UserEvent } from '@testing-library/user-event'
import App from './App'

/** Fails when the page stops the request, the same as a real one. */
const stopped = (signal?: AbortSignal | null) => new Promise<never>((_, fail) => {
  signal?.addEventListener('abort', () => fail(new DOMException('Stopped', 'AbortError')))
})

/**
 * Stand-in for the local server. The JSON for each file holds that file's own name, so a
 * test can see whose data a card shows. Requests for the files or addresses in `hold` wait for `release`.
 * `before` runs before every answer.
 */
export function startServer({ hold, before, failure, models, templates = ['business_card', 'invoice', 'resume'], ocrModel = () => 'ready', ollama }: {
  hold?: string | string[]
  before?: (path: string) => void
  failure?: () => Response
  models?: () => object
  templates?: string[]
  ocrModel?: () => string
  ollama?: (path: string, body?: { name: string }) => Response
} = {}) {
  const requests: string[] = []
  let release = () => {}
  const held = new Promise<void>(resolve => { release = resolve })

  vi.stubGlobal('fetch', async (url: string, options?: RequestInit) => {
    const path = url.split('?')[0]
    const upload = options?.body instanceof FormData ? (options.body.get('file') as File).name : ''
    requests.push(`${path} ${upload}`.trim())
    if ([hold].flat().some(held => held && (held === upload || held === path))) await Promise.race([held, stopped(options?.signal)])
    before?.(path)
    if (ollama && /library|download/.test(path)) return ollama(path, options?.body ? JSON.parse(options.body as string) : undefined)
    if (failure && options?.method === 'POST' && !path.endsWith('/unload')) return failure()

    switch (path) {
      case '/api/health':
        return Response.json({ cuda_available: false, ocr_model: ocrModel() })
      case '/api/ollama/models':
        if (models) return Response.json(models())
        return Response.json({ status: 'success', models: [{ name: 'made-up-model', size: 1, modified: '' }] })
      case '/api/ollama/download':
        return Response.json({ name: '', state: 'idle', problem: '', done: 0, total: 0 })
      case '/api/templates':
        return Response.json({
          status: 'success',
          templates: templates.map(id => ({ id, name: id, category: 'Made up' })),
          categories: { 'Made up': templates.map(id => ({ id, name: id })) }
        })
      case '/api/ocr/process':
        return Response.json({ raw_output: `Text of ${upload}`, parsed_data: { file: upload } })
      case '/api/ocr/extract':
        return Response.json({ markdown: `Text of ${upload}` })
      case '/api/ocr/unload':
      case '/api/llm/unload':
        return Response.json({ status: 'success' })
      case '/api/ocr/cancel':
        return Response.json({ status: 'success' })
      case '/api/llm/parse':
        return Response.json({ parsed_data: { file: JSON.parse(options!.body as string).filename } })
      default:
        throw new Error(`The stand-in server doesn't know ${path}`)
    }
  })
  return { requests, release }
}

export async function openPageWithFiles(...names: string[]) {
  const user = userEvent.setup()
  render(<App />)
  await screen.findByRole('option', { name: /made-up-model/ })
  const input = document.querySelector<HTMLInputElement>('#file-input')!
  await user.upload(input, names.map(name => new File(['made up'], name, { type: 'image/png' })))
  return user
}

export const startButton = () => screen.findByRole('button', { name: 'Start Processing' })

export function card(name: string) {
  const found = [...document.querySelectorAll<HTMLElement>('.result-card')]
    .find(element => element.textContent!.includes(name))
  if (!found) throw new Error(`There is no card for ${name}`)
  return found
}

export const openCard = (user: UserEvent, name: string) =>
  user.click(screen.getByRole('button', { name: new RegExp(`^Open ${name}`) }))

/** Opens a card and returns the file name inside its JSON. */
export async function dataOnCard(user: UserEvent, name: string) {
  await openCard(user, name)
  const { file } = JSON.parse(screen.getByRole<HTMLTextAreaElement>('textbox').value)
  await user.click(screen.getByRole('button', { name: 'Close' }))
  return file
}

beforeAll(() => {
  // The test browser can't make preview links for files
  URL.createObjectURL = () => 'blob:made-up'
  URL.revokeObjectURL = () => {}

  // It doesn't know windows over the page either, so this only does what the page needs
  let before: Element | null = null
  HTMLDialogElement.prototype.showModal = function () { before = document.activeElement; this.open = true }
  HTMLDialogElement.prototype.close = function () { this.open = false; (before as HTMLElement | null)?.focus() }
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})
