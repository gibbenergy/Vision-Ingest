import { describe, expect, test } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import App from './App'
import { version } from '../package.json'
import { card, dataOnCard, openPageWithFiles, startButton, startServer } from './testHelpers'

test.each(['Performance', 'Batch', 'Low VRAM'])('%s mode puts the right data on every card', async mode => {
  const server = startServer()
  const user = await openPageWithFiles('a.png', 'b.png')
  await user.click(screen.getByText(mode))
  await user.click(await startButton())
  await waitFor(() => expect(screen.getByText('Results (2/2)')).toBeTruthy())
  await startButton()

  expect(await dataOnCard(user, 'a.png')).toBe('a.png')
  expect(await dataOnCard(user, 'b.png')).toBe('b.png')
  expect(server.requests.includes('/api/ocr/unload')).toBe(mode !== 'Performance')
})

test.each([
  ['Resume', ['business_card', 'invoice', 'resume'], 'resume'],
  ['the first type if there is no Resume', ['business_card', 'invoice'], 'business_card']
])('the page starts on %s', async (_name, templates, expected) => {
  startServer({ templates })
  render(<App />)
  const option = await screen.findByRole<HTMLOptionElement>('option', { name: 'business_card' })
  expect(option.closest('select')!.value).toBe(expected)
})

test('the page shows the version of the app', () => {
  startServer()
  render(<App />)
  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(`VisionIngest v${version}`)
})

test('a file over 10 MB is not added, and the page says why', async () => {
  startServer()
  const user = await openPageWithFiles('small.png')
  const large = new File(['x'], 'large.png', { type: 'image/png' })
  Object.defineProperty(large, 'size', { value: 10 * 1024 * 1024 + 1 })
  await user.upload(document.querySelector<HTMLInputElement>('#file-input')!, large)

  expect(screen.getByRole('alert').textContent).toContain('large.png')
  expect([...document.querySelectorAll('.file-name[title]')].map(e => e.textContent)).toEqual(['small.png'])
})

test.each(['Performance', 'Batch', 'Low VRAM'])('%s mode shows why a file failed', async mode => {
  startServer({ failure: () => Response.json({ detail: "Ollama isn't running." }, { status: 502 }) })
  const user = await openPageWithFiles('a.png')
  await user.click(screen.getByText(mode))
  await user.click(await startButton())
  expect((await screen.findByRole('alert')).textContent).toBe("Ollama isn't running.")
  expect(card('a.png').className).toContain('status-error')
})

test.each([
  ['the server is closed', () => new Response('', { status: 500 }), "The server isn't answering"],
  ['the page is cut off', () => { throw new TypeError('Failed to fetch') }, "The app can't be reached"]
])('there is a readable reason when %s', async (_name, failure, reason) => {
  startServer({ failure })
  const user = await openPageWithFiles('a.png')
  await user.click(await startButton())
  expect((await screen.findByRole('alert')).textContent).toContain(reason)
})

test('without AI models the page says so, blocks Start and offers Retry', async () => {
  let answer: object = { status: 'error', models: [] }
  startServer({ models: () => answer })
  const user = userEvent.setup()
  render(<App />)
  expect((await screen.findByRole('alert')).textContent).toContain("Ollama isn't running")
  await user.upload(document.querySelector<HTMLInputElement>('#file-input')!, new File(['x'], 'a.png', { type: 'image/png' }))
  const start = await startButton() as HTMLButtonElement
  expect(start.disabled).toBe(true)

  answer = { status: 'success', models: [] }
  await user.click(screen.getByRole('button', { name: 'Retry' }))
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('no AI models yet'))

  answer = { status: 'success', models: [{ name: 'made-up-model', size: 1, modified: '' }] }
  await user.click(screen.getByRole('button', { name: 'Retry' }))
  await screen.findByRole('option', { name: /made-up-model/ })
  expect(screen.queryByRole('alert')).toBeNull()
  expect(start.disabled).toBe(false)
})

test('pressing Stop tells the server to cancel the active job', async () => {
  const server = startServer({ hold: 'a.png' })
  const user = await openPageWithFiles('a.png', 'b.png')
  await user.click(await startButton())
  await waitFor(() => expect(server.requests).toContain('/api/ocr/process a.png'))

  await user.click(screen.getByRole('button', { name: 'Stop' }))
  await waitFor(() => expect(server.requests).toContain('/api/ocr/cancel'))
  server.release()
  await startButton()
})

describe('getting an AI model', () => {
  const GB = 1024 ** 3
  const idle = { name: '', state: 'idle', problem: '', done: 0, total: 0 }
  const library = {
    models: [{
      name: 'good', about: 'A made-up model', downloads: '5M', updated: 'Oct 2026',
      sizes: [
        { name: 'good:8b', label: '8b', bytes: 5 * GB, fit: 'every' },
        { name: 'good:20b', label: '20b', bytes: 13 * GB, fit: 'batch' }
      ]
    }]
  }

  /** Stand-in for Ollama. `now` is how far the download is; a test changes it to let time pass. */
  function startOllama({ list = () => Response.json(library), refusal = '' } = {}) {
    const state = { now: { ...idle } as typeof idle, installed: [] as { name: string, size: number, modified: string }[] }
    const server = startServer({
      models: () => ({ status: 'success', models: state.installed }),
      ollama: (path, body) => {
        if (path === '/api/ollama/library') return list()
        if (path.endsWith('/stop')) state.now = { ...state.now, state: 'stopped' }
        else if (body && refusal) return Response.json({ detail: refusal }, { status: 400 })
        else if (body) state.now = { ...idle, name: body.name, state: 'running' }
        return Response.json(state.now)
      }
    })
    return { ...server, state }
  }

  async function openList() {
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Get more AI models' }))
    return user
  }

  test('a chosen model is downloaded and then selected', async () => {
    const { state } = startOllama()
    const user = await openList()
    await user.click(await screen.findByRole('button', { name: '20b · 13.0 GB' }))
    expect(screen.getByRole('dialog').textContent).toContain('Fits on your graphics card in Batch and Low VRAM mode.')
    expect(state.now.state).toBe('idle')

    await user.click(screen.getByRole('button', { name: 'Download 13.0 GB' }))
    await screen.findByText(/Downloading good:20b: starting/)
    state.now = { ...state.now, done: 6.5 * GB, total: 13 * GB }
    await screen.findByText(/Downloading good:20b: 50% of 13.0 GB/, {}, { timeout: 2500 })

    state.installed = ['newer:1b', 'good:20b'].map(name => ({ name, size: GB, modified: '' }))
    state.now = { ...state.now, state: 'finished' }
    const chosen = await screen.findByRole('option', { name: /good:20b/ }, { timeout: 2500 }) as HTMLOptionElement
    expect(chosen.selected).toBe(true)
    expect(screen.queryByRole('dialog')).toBeNull()

    await user.click(screen.getByRole('button', { name: 'Get more AI models' }))
    expect((await screen.findByRole('button', { name: '20b · installed' }) as HTMLButtonElement).disabled).toBe(true)
  })

  test('a running download can be followed after closing the list, and stopped', async () => {
    const { requests, state } = startOllama()
    state.now = { ...idle, name: 'good:8b', state: 'running', done: 1 * GB, total: 5 * GB }
    render(<App />)
    await screen.findByText(/Downloading good:8b: 20% of 5.0 GB/)
    await userEvent.click(screen.getByRole('button', { name: 'Stop download' }))
    await waitFor(() => expect(screen.queryByText(/Downloading/)).toBeNull())
    expect(requests).toContain('/api/ollama/download/stop')
  })

  test('without the list you can still type a name, and a refusal is explained', async () => {
    const list = () => Response.json({ detail: 'Are you online?' }, { status: 502 })
    startOllama({ list, refusal: 'Your documents would leave this computer.' })
    const user = await openList()
    await screen.findByText('Are you online?')
    await user.type(screen.getByRole('textbox', { name: 'Name of another model' }), 'big:cloud')
    await user.click(screen.getByRole('button', { name: 'Download' }))
    await screen.findByText('Your documents would leave this computer.')
  })

  test('a server that is not running is not asked every second', async () => {
    const { requests } = startServer({ ollama: () => { throw new Error('not running') } })
    render(<App />)
    await new Promise(resolve => setTimeout(resolve, 2500))
    expect(requests.filter(path => path === '/api/ollama/download')).toHaveLength(1)
  })

  test('a server from before an update is explained', async () => {
    startOllama({ list: () => Response.json({ detail: 'Not Found' }, { status: 404 }) })
    await openList()
    await screen.findByText(/server is still the old version.*run start.bat again/)
  })
})
