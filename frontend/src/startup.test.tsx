import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import App from './App'
import { startServer } from './testHelpers'

const banner = () => screen.queryByRole('status')?.textContent ?? ''
const menu = (name: string) => screen.getByRole<HTMLSelectElement>('combobox', { name })
const wait = (seconds: number) => act(() => vi.advanceTimersByTimeAsync(seconds * 1000))

let running = false // whether the server answers at all
let ocrModel = 'loading'

beforeEach(() => {
  vi.useFakeTimers()
  running = false
  ocrModel = 'loading'
  startServer({
    before: () => { if (!running) throw new TypeError('Failed to fetch') },
    ocrModel: () => ocrModel
  })
})

afterEach(() => { vi.useRealTimers() })

test('a server that takes long is waited for, and then fills the menus by itself', async () => {
  render(<App />)
  await wait(5)
  expect(banner()).toContain('Connecting to the server')
  await wait(90)
  expect(banner()).toContain("The server isn't answering")
  expect(menu('LLM Model:').disabled).toBe(true)

  running = true
  await wait(1)
  expect(banner()).toContain('Loading the OCR model')
  expect(menu('Document Type:').value).toBe('resume')
  expect(menu('LLM Model:').value).toBe('made-up-model')

  await wait(90)
  expect(banner()).toContain('Loading the OCR model')
  ocrModel = 'ready'
  await wait(1)
  expect(banner()).toBe('')
})

test('a model that could not be loaded is shown', async () => {
  running = true
  ocrModel = 'failed'
  render(<App />)
  await wait(1)
  expect(banner()).toContain("The OCR model couldn't be loaded")
})

test('nothing is shown when the model only made room for the AI model', async () => {
  running = true
  ocrModel = 'away'
  render(<App />)
  await wait(1)
  expect(banner()).toBe('')

  ocrModel = 'loading' // back for the next file
  await wait(5)
  expect(banner()).toBe('')
})

test('a server that was closed and started again is noticed, and your choices stay', async () => {
  running = true
  ocrModel = 'ready'
  render(<App />)
  await wait(1)
  await act(async () => {
    const list = menu('Document Type:')
    list.value = 'invoice'
    list.dispatchEvent(new Event('change', { bubbles: true }))
  })
  running = false
  await wait(6)
  expect(banner()).toContain('Connecting to the server')
  running = true
  await wait(2)
  expect(banner()).toBe('')
  expect(menu('Document Type:').value).toBe('invoice')
})
