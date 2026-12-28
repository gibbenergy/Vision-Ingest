import { beforeEach, expect, test, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { UserEvent } from '@testing-library/user-event'
import App from './App'
import { openCard, openPageWithFiles, startButton, startServer } from './testHelpers'

const focused = () => document.activeElement as HTMLElement
const nameOf = (element: Element) => element.getAttribute('aria-label') ?? element.textContent!.trim()

/** Presses Tab until something with this name is reached. */
async function tabTo(user: UserEvent, name: RegExp) {
  const passed: string[] = []
  for (let i = 0; i < 40; i++) {
    await user.tab()
    if (name.test(nameOf(focused()))) return
    passed.push(nameOf(focused()).slice(0, 40))
  }
  throw new Error(`Tab never reaches ${name}. It passes: ${passed.join(' | ')}`)
}

const ask = vi.fn(() => true)

beforeEach(() => {
  ask.mockReset().mockReturnValue(true)
  vi.stubGlobal('confirm', ask)
})

test('a file can be processed, corrected and saved without a mouse', async () => {
  const saved: string[] = []
  HTMLAnchorElement.prototype.click = function () { saved.push(this.download) }
  const server = startServer()
  const user = await openPageWithFiles('a.png')

  await tabTo(user, /^Low VRAM/)
  await user.keyboard(' ')
  expect(focused().getAttribute('aria-pressed')).toBe('true')
  await tabTo(user, /^Start Processing$/)
  await user.keyboard('{Enter}')
  await screen.findByText('Results (1/1)')
  await startButton()
  expect(server.requests).toContain('/api/ocr/unload') // Low VRAM mode was really chosen

  await tabTo(user, /^Open a\.png$/)
  await user.keyboard('{Enter}')
  expect(focused()).toBe(screen.getByRole('textbox', { name: 'Parsed JSON' }))
  await user.keyboard('{Control>}a{/Control}')
  await user.paste('{"corrected": true}')
  await user.tab({ shift: true })
  expect(nameOf(focused())).toBe('Apply')
  await user.keyboard('{Enter}')
  screen.getByRole('button', { name: 'Save JSON' }).focus()
  await user.keyboard('{Enter}')
  expect(saved).toEqual(['a_parsed.json'])

  await user.keyboard('{Escape}')
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(nameOf(focused())).toBe('Open a.png') // back where you were
  await user.tab()
  expect(nameOf(focused())).toBe('Remove result of a.png')
  await user.keyboard('{Enter}')
  expect(screen.queryByText(/^Results/)).toBeNull()
  expect(ask).not.toHaveBeenCalled()
})

test.each([['without files', []], ['with a file', ['a.png']]])('Enter opens the file window %s', async (_name, files) => {
  startServer()
  const user = await openPageWithFiles(...files)
  const opened = vi.spyOn(HTMLInputElement.prototype, 'click').mockImplementation(() => {})
  await tabTo(user, files.length ? /Add more/ : /Drop files here or click to browse/)
  await user.keyboard('{Enter}')
  expect(opened).toHaveBeenCalledTimes(1)
  opened.mockRestore()
})

test('Escape asks before it drops changes', async () => {
  startServer()
  const user = await openPageWithFiles('a.png')
  await user.click(await startButton())
  await screen.findByText('Results (1/1)')
  await openCard(user, 'a.png')
  await user.keyboard('x')
  ask.mockReturnValue(false)
  await user.keyboard('{Escape}')
  expect(ask).toHaveBeenCalledTimes(1)
  expect(screen.getByRole('dialog')).toBeTruthy()
  ask.mockReturnValue(true)
  await user.keyboard('{Escape}')
  expect(screen.queryByRole('dialog')).toBeNull()
})

test('a click beside the window closes it, but letting go there after selecting text does not', async () => {
  startServer()
  const user = await openPageWithFiles('a.png')
  await user.click(await startButton())
  await screen.findByText('Results (1/1)')
  await openCard(user, 'a.png')
  const dialog = screen.getByRole('dialog')
  fireEvent.mouseDown(screen.getByRole('textbox'))
  fireEvent.click(dialog)
  expect(screen.queryByRole('dialog')).toBe(dialog)
  fireEvent.mouseDown(dialog)
  fireEvent.click(dialog)
  expect(screen.queryByRole('dialog')).toBeNull()
})

test('the arrow keys move the picture', async () => {
  startServer()
  const user = await openPageWithFiles('a.png')
  await user.click(await startButton())
  await screen.findByText('Results (1/1)')
  await openCard(user, 'a.png')
  screen.getByRole('group', { name: /^Original picture/ }).focus()
  await user.keyboard('{ArrowRight}{ArrowDown}{ArrowDown}')
  expect(screen.getByAltText('Original').style.transform).toBe('translate(-50px, -100px) scale(1)')
})

test('the lists have names, and Escape closes the window with AI models', async () => {
  startServer({ ollama: path => Response.json(path.includes('library') ? { models: [] } : { state: 'idle' }) })
  const user = userEvent.setup()
  render(<App />)
  await screen.findByRole('option', { name: /made-up-model/ })
  for (const name of ['Document Type:', 'LLM Model:', 'Context Window (tokens):']) {
    expect(screen.getByRole('combobox', { name })).toBeTruthy()
  }
  await tabTo(user, /^Get more AI models$/)
  await user.keyboard('{Enter}')
  expect(screen.getByRole('dialog', { name: 'Get AI models' })).toBeTruthy()
  await user.tab()
  await user.keyboard('{Escape}')
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(nameOf(focused())).toBe('Get more AI models')
})
