import { beforeEach, describe, expect, test, vi } from 'vitest'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { card, openCard, openPageWithFiles, startButton, startServer } from './testHelpers'

const cards = () => [...document.querySelectorAll<HTMLElement>('.result-card')]
const editor = () => screen.queryByRole<HTMLTextAreaElement>('textbox')
const close = (user: UserEvent) => user.click(screen.getByRole('button', { name: 'Close' }))
const remove = (user: UserEvent, element: HTMLElement) => user.click(element.querySelector('.result-remove')!)

async function run(user: UserEvent) {
  await user.click(await startButton())
  await startButton() // it's called Stop until the run is over
}

async function type(user: UserEvent, text: string) {
  await user.clear(editor()!)
  await user.click(editor()!)
  await user.paste(text)
}

const readText = (file: Blob) => new Promise<string>(resolve => {
  const reader = new FileReader()
  reader.onload = () => resolve(reader.result as string)
  reader.readAsText(file)
})

/** Would the browser ask before closing the page? */
const asksBeforeLeaving = () => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))

let answer = true // what the user clicks when the page asks something
const questions: string[] = []

beforeEach(() => {
  answer = true
  questions.length = 0
  vi.stubGlobal('confirm', (question: string) => {
    questions.push(question)
    return answer
  })
})

describe('results and edits stay', () => {
  test('a new run keeps earlier results, with the edits in them', async () => {
    startServer()
    const user = await openPageWithFiles('a.png')
    await run(user)
    await openCard(user, 'a.png')
    await type(user, '{"corrected": true}')
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    await close(user)

    await run(user)
    expect(screen.getByText('Results (2/2)')).toBeTruthy()
    await user.click(cards()[0].querySelector('.result-content')!)
    expect(editor()!.value).toContain('a.png')
    await close(user)
    await user.click(cards()[1].querySelector('.result-content')!)
    expect(editor()!.value).toContain('"corrected": true')
    expect(questions).toEqual([])
  })

  test('after Stop, unfinished files say so, and running them again replaces their cards', async () => {
    const server = startServer({ hold: 'b.png' })
    const user = await openPageWithFiles('a.png', 'b.png', 'c.png')
    await user.click(await startButton())
    await waitFor(() => expect(server.requests).toContain('/api/ocr/process b.png'))
    await user.click(screen.getByRole('button', { name: 'Stop' }))
    await startButton()
    expect(card('a.png').className).toContain('status-success')
    expect(card('b.png').textContent).toContain('Stopped')
    expect(card('c.png').textContent).toContain('Stopped')

    server.release()
    await run(user)
    expect(screen.getByText('Results (4/4)')).toBeTruthy() // the three new ones, and the first a.png
  })

  test('running a failed file again replaces its card', async () => {
    let failing = true
    startServer({ before: path => { if (failing && path === '/api/ocr/process') throw new Error('made up') } })
    const user = await openPageWithFiles('a.png')
    await run(user)
    expect(card('a.png').className).toContain('status-error')
    failing = false
    await run(user)
    expect(screen.getByText('Results (1/1)')).toBeTruthy()
  })

  test('a failed card of another file stays', async () => {
    let failing = true
    startServer({ before: path => { if (failing && path === '/api/ocr/process') throw new Error('made up') } })
    const user = await openPageWithFiles('a.png')
    await run(user)
    failing = false
    await user.click(screen.getByRole('button', { name: 'Remove a.png' }))
    await user.upload(document.querySelector<HTMLInputElement>('#file-input')!, new File(['x'], 'b.png', { type: 'image/png' }))
    await run(user)
    expect(card('a.png').className).toContain('status-error')
    expect(card('b.png').className).toContain('status-success')
  })

  test('closing the editor asks before it drops changes', async () => {
    startServer()
    const user = await openPageWithFiles('a.png')
    await run(user)
    await openCard(user, 'a.png')
    await close(user)
    expect(questions).toEqual([])

    await openCard(user, 'a.png')
    await type(user, '{"half": "done"}')
    answer = false
    await close(user)
    expect(questions).toHaveLength(1)
    expect(editor()!.value).toBe('{"half": "done"}')

    answer = true
    await close(user)
    expect(editor()).toBeNull()
    await openCard(user, 'a.png')
    expect(editor()!.value).toContain('a.png')
  })

  test('removing asks first when edits would be lost', async () => {
    startServer()
    const user = await openPageWithFiles('a.png', 'b.png')
    await run(user)
    await openCard(user, 'a.png')
    await type(user, '{"corrected": true}')
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    await close(user)
    expect(card('a.png').textContent).toContain('Not saved')

    answer = false
    await remove(user, card('a.png'))
    await user.click(screen.getByRole('button', { name: 'Remove all' }))
    expect(cards()).toHaveLength(2)
    expect(questions).toEqual([
      "Remove a.png? You made changes that aren't saved as a file yet.",
      "Remove all 2 results? You made changes that aren't saved as a file yet (1)."
    ])

    await remove(user, card('b.png')) // nothing to lose there
    expect(questions).toHaveLength(2)
    answer = true
    await remove(user, card('a.png'))
    expect(cards()).toHaveLength(0)
  })

  test('the browser asks before the page closes while there are edits', async () => {
    startServer()
    const user = await openPageWithFiles('a.png')
    await run(user)
    await openCard(user, 'a.png')
    expect(asksBeforeLeaving()).toBe(false)
    await type(user, '{"corrected": true}')
    expect(asksBeforeLeaving()).toBe(true)
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    expect(asksBeforeLeaving()).toBe(true)
    HTMLAnchorElement.prototype.click = () => {}
    await user.click(screen.getByRole('button', { name: 'Save JSON' }))
    expect(asksBeforeLeaving()).toBe(false)
  })

  test('the memory of a preview is given back when its card goes', async () => {
    let made = 0
    const released: string[] = []
    URL.createObjectURL = () => `blob:${++made}`
    URL.revokeObjectURL = url => { released.push(url) }
    startServer({ hold: 'c.png' })
    const user = await openPageWithFiles('a.png', 'b.png', 'c.png')
    await user.click(await startButton())
    await screen.findByText('Results (2/3)')
    await remove(user, card('a.png'))
    expect(released).toEqual(['blob:1'])

    await user.click(screen.getByRole('button', { name: 'Stop' }))
    await user.click(await startButton()) // makes three new cards, and only c.png had no result
    expect(released).toEqual(['blob:1', 'blob:3'])
    await user.click(screen.getByRole('button', { name: 'Stop' }))
    await user.click(await screen.findByRole('button', { name: 'Remove all' }))
    expect(released.sort()).toEqual(['blob:1', 'blob:2', 'blob:3', 'blob:4', 'blob:5', 'blob:6'])
  })
})

test('the wheel zooms the picture without scrolling the page', async () => {
  startServer()
  const user = await openPageWithFiles('a.png')
  await run(user)
  await openCard(user, 'a.png')
  const pageMayScroll = fireEvent.wheel(document.querySelector('.zoomable')!, { deltaY: -100 })
  expect(pageMayScroll).toBe(false)
  expect(screen.getByText('110%')).toBeTruthy()
})

describe('saving', () => {
  test('the file holds exactly the text in the editor', async () => {
    const files = new Map<string, Blob>()
    const saved: { name: string, text: Promise<string> }[] = []
    URL.createObjectURL = file => {
      files.set(`blob:${files.size}`, file as Blob)
      return `blob:${files.size - 1}`
    }
    HTMLAnchorElement.prototype.click = function () {
      saved.push({ name: this.download, text: readText(files.get(this.href)!) })
    }
    startServer()
    const user = await openPageWithFiles('scan.v2.png')
    await run(user)
    await openCard(user, 'scan.v2.png')
    const text = '{\n\t"kept": "25°C, café, 中文, 🙂, \uFFFD",\n  "price":   1.10,\n  "long": 98765432109876543210\n}\n'
    await type(user, text)
    await user.click(screen.getByRole('button', { name: 'Save JSON' }))

    expect(saved.map(file => file.name)).toEqual(['scan.v2_parsed.json'])
    expect(await saved[0].text).toBe(text)
    await close(user) // saved, so there is nothing to ask
    expect(questions).toEqual([])
    await openCard(user, 'scan.v2.png')
    expect(editor()!.value).toBe(text)
  })

  test('JSON with a mistake in it can not be saved or applied', async () => {
    startServer()
    const user = await openPageWithFiles('a.png')
    await run(user)
    await openCard(user, 'a.png')
    const off = (name: string) => screen.getByRole<HTMLButtonElement>('button', { name }).disabled
    expect(off('Save JSON')).toBe(false)
    for (const wrong of ['{"a": 1,}', '']) {
      await type(user, wrong || ' ')
      expect(off('Save JSON')).toBe(true)
      expect(off('Apply')).toBe(true)
    }
    await type(user, '{"a": 1}')
    expect(off('Save JSON')).toBe(false)
  })
})
