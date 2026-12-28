import { afterEach, describe, expect, test, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import { card, dataOnCard, openPageWithFiles, startButton, startServer } from './testHelpers'

const MODES = ['Performance', 'Batch', 'Low VRAM']

afterEach(() => vi.restoreAllMocks())

describe.each(MODES)('removing a card during a run in %s mode', mode => {
  // b.png is being read at that moment: a.png is done, or waits for the AI step, and c.png hasn't started
  test.each(['a.png', 'b.png', 'c.png'])('without %s, the others keep their own data', async gone => {
    const server = startServer({ hold: 'b.png' })
    const user = await openPageWithFiles('a.png', 'b.png', 'c.png')
    await user.click(screen.getByText(mode))
    await user.click(await startButton())
    await waitFor(() => expect(server.requests.some(request => request.endsWith(' b.png'))).toBe(true))

    await user.click(card(gone).querySelector('.result-remove')!)
    server.release()
    await screen.findByText('Results (2/2)')
    await startButton()

    for (const name of ['a.png', 'b.png', 'c.png'].filter(name => name !== gone)) {
      expect(await dataOnCard(user, name)).toBe(name)
    }
    expect(server.requests.some(request => request.endsWith(' c.png'))).toBe(gone !== 'c.png')
  })
})

test.each(['Batch', 'Low VRAM'])('a run in %s mode sends nothing more after Stop', async mode => {
  const server = startServer({ hold: '/api/ocr/unload' })
  const user = await openPageWithFiles('a.png')
  await user.click(screen.getByText(mode))
  await user.click(await startButton())
  await waitFor(() => expect(server.requests).toContain('/api/ocr/unload'))

  await user.click(screen.getByRole('button', { name: 'Stop' }))
  await user.click(await startButton())
  await waitFor(() => expect(server.requests.filter(path => path === '/api/ocr/unload')).toHaveLength(2))
  server.release()
  await screen.findByText('Results (1/1)')
  await startButton()

  expect(server.requests.filter(path => path === '/api/llm/parse')).toHaveLength(1)
  expect(server.requests.filter(path => path === '/api/ocr/extract a.png')).toHaveLength(2)
})

test.each([
  ['Batch', ['llm/unload', 'ocr/extract a.png', 'ocr/extract b.png', 'ocr/unload', 'llm/parse', 'llm/parse']],
  ['Low VRAM', ['llm/unload', 'ocr/extract a.png', 'ocr/unload', 'llm/parse', 'llm/unload', 'ocr/extract b.png', 'ocr/unload', 'llm/parse']]
])('%s mode never keeps both models in graphics memory', async (mode, expected) => {
  const server = startServer()
  const user = await openPageWithFiles('a.png', 'b.png')
  await user.click(screen.getByText(mode))
  await user.click(await startButton())
  await screen.findByText('Results (2/2)')
  expect(server.requests.filter(path => /unload|extract|parse/.test(path)).map(path => path.replace('/api/', ''))).toEqual(expected)
})

test.each(MODES)('the chosen context window is sent in %s mode', async mode => {
  startServer()
  const send = vi.fn(fetch)
  vi.stubGlobal('fetch', send)
  const user = await openPageWithFiles('a.png')
  const list = screen.getByRole<HTMLSelectElement>('combobox', { name: 'Context Window (tokens):' })
  expect(list.value).toBe('8192')
  await user.selectOptions(list, '32768')
  await user.click(screen.getByText(mode))
  await user.click(await startButton())
  await screen.findByText('Results (1/1)')

  const [url, options] = send.mock.calls.find(([url]) => /process|parse/.test(String(url)))!
  const sent = mode === 'Performance'
    ? new URLSearchParams(String(url).split('?')[1]).get('context_window')
    : JSON.parse(options!.body as string).context_window
  expect(Number(sent)).toBe(32768)
})

test('a new run waits until the server has stopped the last one', async () => {
  const server = startServer({ hold: ['a.png', '/api/ocr/cancel'] })
  const started = () => server.requests.filter(path => path === '/api/ocr/process a.png').length
  const user = await openPageWithFiles('a.png')
  await user.click(await startButton())
  await waitFor(() => expect(started()).toBe(1))

  await user.click(screen.getByRole('button', { name: 'Stop' }))
  await user.click(await startButton())
  await new Promise(resolve => setTimeout(resolve, 50))
  expect(started()).toBe(1)

  server.release()
  await screen.findByText('Results (1/1)')
  expect(started()).toBe(2)
})

test.each([['Performance', '4.0s'], ['Batch', '5.0s'], ['Low VRAM', '5.0s']])(
  'the time on a card in %s mode is only for that file', async (mode, expected) => {
    let clock = 1_000_000
    const seconds: Record<string, number> = { '/api/ocr/process': 4, '/api/ocr/extract': 2, '/api/ocr/unload': 60, '/api/llm/parse': 3 }
    startServer({ before: path => { clock += (seconds[path] ?? 0) * 1000 } })
    vi.spyOn(Date, 'now').mockImplementation(() => clock)
    const user = await openPageWithFiles('a.png', 'b.png', 'c.png')
    await user.click(screen.getByText(mode))
    await user.click(await startButton())
    await screen.findByText('Results (3/3)')
    expect([...document.querySelectorAll('.result-time')].map(e => e.textContent)).toEqual([expected, expected, expected])
  }
)
