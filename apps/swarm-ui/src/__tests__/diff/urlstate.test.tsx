// THE DIFF VIEWER'S STATE IN THE URL (issue 522, rows 17 and 18).
//
// The viewer is drawn on several pages, so its keys are the shared prefix's:
// `diff.view` (unified or split), `diff.filter` (the file list's path filter)
// and `diff.find` (Find in diff), each written with replace. The mode is read
// from the URL first, then the reader's stored choice, then unified; changing
// it writes both. Without a RouteParamsProvider (a screen mounted on its own)
// the viewer keeps the stored choice and its own state, as it always did.
//
// MUTATIONS, one per block: read the stored mode before the URL's; stop
// writing localStorage when the URL is written; write the view with push;
// keep the filter or Find in local state only; drop the local fallback
// without a provider.

import { fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { DiffView } from '../../diff/DiffView'
import { VIEW_KEY } from '../../diff/storage'
import { RouteParamsProvider } from '../../routeParam'
import { REAL_GIT_DIFF } from './fixture'

let store: Map<string, string>
let writes: Array<{ view: string; push: boolean }>

beforeEach(() => {
  store = new Map()
  writes = []
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => {
      store.set(k, v)
    },
    removeItem: (k: string) => {
      store.delete(k)
    },
  })
  vi.stubGlobal('innerWidth', 1280)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

/** The viewer under a provider that keeps the view it is handed, as App does. */
function Routed({ start, routeKey = 'work/running' }: Readonly<{ start: string; routeKey?: string }>) {
  const [view, setView] = useState(start)
  return (
    <RouteParamsProvider
      value={{
        routeKey,
        view,
        notice: null,
        onView: (next, opts) => {
          writes.push({ view: next, push: opts.push })
          setView(next)
        },
      }}
    >
      <DiffView patch={REAL_GIT_DIFF} />
      <output data-testid="view">{view}</output>
    </RouteParamsProvider>
  )
}

function mode(): string | null {
  return document.querySelector('.diff-rows')?.getAttribute('data-mode') ?? null
}

function shownView(): URLSearchParams {
  return new URLSearchParams(screen.getByTestId('view').textContent ?? '')
}

function layoutButton(name: 'Unified' | 'Split'): HTMLElement {
  return screen.getByRole('button', { name })
}

describe('diff.view: the URL wins over the stored choice', () => {
  it('opens split with diff.view=split while localStorage says unified', () => {
    store.set(VIEW_KEY, 'unified')
    render(<Routed start="diff.view=split" />)
    expect(mode()).toBe('split')
    expect(layoutButton('Split').getAttribute('aria-pressed')).toBe('true')
  })

  it('opens unified with diff.view=unified while localStorage says split, on a closed route too', () => {
    store.set(VIEW_KEY, 'split')
    render(<Routed start="diff.view=unified" routeKey="capacity/pools" />)
    expect(mode()).toBe('unified')
  })

  it('opens with the stored choice when the URL names none', () => {
    store.set(VIEW_KEY, 'split')
    render(<Routed start="" />)
    expect(mode()).toBe('split')
  })
})

describe('changing the mode writes the URL with replace and still writes localStorage', () => {
  it('Split writes diff.view=split (push false) and the stored choice', () => {
    render(<Routed start="" />)
    expect(mode()).toBe('unified')
    fireEvent.click(layoutButton('Split'))
    expect(mode()).toBe('split')
    expect(store.get(VIEW_KEY)).toBe('split')
    expect(shownView().get('diff.view')).toBe('split')
    expect(writes).toEqual([{ view: 'diff.view=split', push: false }])
  })

  it('Unified removes the key when the stored choice was not split', () => {
    render(<Routed start="diff.view=split" />)
    fireEvent.click(layoutButton('Unified'))
    expect(mode()).toBe('unified')
    expect(store.get(VIEW_KEY)).toBe('unified')
    expect(shownView().has('diff.view')).toBe(false)
    expect(writes.every((w) => w.push === false)).toBe(true)
  })

  it('Unified writes diff.view=unified when the stored choice was split, so a pasted link reproduces it', () => {
    store.set(VIEW_KEY, 'split')
    render(<Routed start="" />)
    expect(mode()).toBe('split')
    fireEvent.click(layoutButton('Unified'))
    expect(mode()).toBe('unified')
    expect(store.get(VIEW_KEY)).toBe('unified')
    expect(shownView().get('diff.view')).toBe('unified')
    expect(writes).toEqual([{ view: 'diff.view=unified', push: false }])
  })
})

describe('diff.filter and diff.find: read from the URL and written with replace', () => {
  it('reads the filter and the Find query from the view', () => {
    render(<Routed start="diff.filter=src&diff.find=zone" />)
    expect(screen.getByRole<HTMLInputElement>('searchbox', { name: 'Filter files by path' }).value).toBe('src')
    expect(screen.getByRole<HTMLInputElement>('searchbox', { name: 'Find in diff' }).value).toBe('zone')
    expect(screen.getByText(/of 10 shown|no path matches/)).toBeTruthy()
  })

  it('writes the filter as diff.filter and Find as diff.find, push false, and clearing removes them', () => {
    render(<Routed start="" />)
    const filter = screen.getByRole('searchbox', { name: 'Filter files by path' })
    fireEvent.change(filter, { target: { value: 'src' } })
    expect(shownView().get('diff.filter')).toBe('src')
    expect((filter as HTMLInputElement).value).toBe('src')
    const find = screen.getByRole('searchbox', { name: 'Find in diff' })
    fireEvent.change(find, { target: { value: 'line' } })
    expect(shownView().get('diff.find')).toBe('line')
    expect((find as HTMLInputElement).value).toBe('line')
    expect(writes.length).toBeGreaterThan(0)
    expect(writes.every((w) => w.push === false)).toBe(true)
    fireEvent.change(filter, { target: { value: '' } })
    fireEvent.change(find, { target: { value: '' } })
    expect(shownView().toString()).toBe('')
  })
})

describe('without a RouteParamsProvider', () => {
  it('opens with the stored mode and still switches it, storing the choice', () => {
    store.set(VIEW_KEY, 'split')
    render(<DiffView patch={REAL_GIT_DIFF} />)
    expect(mode()).toBe('split')
    fireEvent.click(layoutButton('Unified'))
    expect(mode()).toBe('unified')
    expect(store.get(VIEW_KEY)).toBe('unified')
    fireEvent.click(layoutButton('Split'))
    expect(mode()).toBe('split')
    expect(store.get(VIEW_KEY)).toBe('split')
  })

  it('keeps the filter and Find in its own state', () => {
    render(<DiffView patch={REAL_GIT_DIFF} />)
    const filter = screen.getByRole<HTMLInputElement>('searchbox', { name: 'Filter files by path' })
    fireEvent.change(filter, { target: { value: 'src' } })
    expect(filter.value).toBe('src')
    const find = screen.getByRole<HTMLInputElement>('searchbox', { name: 'Find in diff' })
    fireEvent.change(find, { target: { value: 'line' } })
    expect(find.value).toBe('line')
  })
})
