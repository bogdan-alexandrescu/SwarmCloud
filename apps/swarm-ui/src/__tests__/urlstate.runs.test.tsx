// /runs FROM THE ROUTE (issue 523, rows 9, 10, 11 and the /runs half of 12).
//
//   * The list's filter and search are the route's: a chip or a keystroke is
//     written through the router with push false, never by the screen into the
//     browser's history, and a view without them is the unfiltered list.
//   * An unknown state= is one 'Ignored state=...' notice, and every run.
//   * ?older=<n> is how many older pages are shown: a link with older=2 reads
//     two, and 'Show older runs' writes n+1 in place.
//   * On a run's Changes tab a step chip replaces and opening a file pushes.
//
// MUTATIONS: bring back the useState copy of the filter (the empty-view
// test); drop the refusedPairs notice (state=nope); read one page for older=2;
// write a file choice with push false (the Changes test).

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Result } from '../fetch'
import type { IssueRunSummaryPage } from '../types'
import { RouteParamsProvider } from '../routeParam'
import { issueRun } from './runfixture'

const api = vi.hoisted(() => ({ loadRuns: vi.fn<(token?: string | null) => Promise<unknown>>(), loadRun: vi.fn() }))

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  return { ...actual, ...api }
})

// The run's Changes tab, reduced to the two choices it hands back: a step
// chip (the step changes, the file stays) and a file (the file changes).
vi.mock('../WorkflowChanges', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../WorkflowChanges')>()
  return {
    ...actual,
    RunChangesTab: ({ at, onAt }: { at?: { step: string | null; file: string | null }; onAt?: (at: { step: string | null; file: string | null }) => void }) => (
      <div>
        <button type="button" onClick={() => onAt?.({ step: 'fix', file: at?.file ?? null })}>chip fix</button>
        <button type="button" onClick={() => onAt?.({ step: at?.step ?? null, file: 'src/b.ts' })}>file b</button>
      </div>
    ),
  }
})

const { RunsScreen } = await import('../Runs')

const WAIT = { timeout: 4000 }

function ok<T>(data: T): Result<T> {
  return { status: 'ok', data, fetchedAt: Date.now() }
}

function summary(id: string, state: string, terminal: boolean) {
  return { ...issueRun({ id, state, terminal }), workflow_id: null, issue_read: { title: `title of ${id}`, state: 'open' } }
}

const FIRST: IssueRunSummaryPage = {
  runs: [summary('run_a', 'FAILED', true), summary('run_b', 'DONE', true)],
  next_page_token: 'tok_1',
  tenant_id: 'eng',
} as unknown as IssueRunSummaryPage

const PAGES: Record<string, IssueRunSummaryPage> = {
  tok_1: { runs: [summary('run_c', 'DONE', true)], next_page_token: 'tok_2', tenant_id: 'eng' } as unknown as IssueRunSummaryPage,
  tok_2: { runs: [summary('run_d', 'FAILED', true)], next_page_token: 'tok_3', tenant_id: 'eng' } as unknown as IssueRunSummaryPage,
  tok_3: { runs: [summary('run_e', 'DONE', true)], next_page_token: null, tenant_id: 'eng' } as unknown as IssueRunSummaryPage,
}

type Write = { view: string; push: boolean }

function mount(view: string) {
  const writes: Write[] = []
  const onView = vi.fn((v: string, opts: { push: boolean }) => writes.push({ view: v, push: opts.push }))
  const tree = (v: string): ReactNode => (
    <RouteParamsProvider value={{ routeKey: 'work/runs', view: v, onView, notice: null }}>
      <RunsScreen view={v === '' ? null : v} go={vi.fn()} />
    </RouteParamsProvider>
  )
  const utils = render(<>{tree(view)}</>)
  return { ...utils, writes, onView, show: (v: string) => utils.rerender(<>{tree(v)}</>) }
}

function rowIds(): string[] {
  return [...document.querySelectorAll('.rn-row td[data-label="Run"] > span:first-child')].map((el) => (el.textContent ?? '').trim())
}

const olderReads = (): string[] => api.loadRuns.mock.calls.flatMap((c) => (typeof c[0] === 'string' ? [c[0]] : []))

beforeEach(() => {
  api.loadRuns.mockImplementation((token: string | null = null) => Promise.resolve(ok(token === null ? FIRST : PAGES[token]!)))
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('the list’s filter and search are the route’s (row 10)', () => {
  it('writes a chip and a keystroke with push false, never through window.history', async () => {
    const replace = vi.spyOn(window.history, 'replaceState')
    const push = vi.spyOn(window.history, 'pushState')
    const m = mount('')
    await waitFor(() => expect(rowIds()).toEqual(['run_a', 'run_b']), WAIT)
    fireEvent.click(within(screen.getByRole('group', { name: 'Which runs' })).getByRole('button', { name: /^Failed/ }))
    expect(m.writes.at(-1)).toEqual({ view: 'state=failed', push: false })
    m.show('state=failed')
    await waitFor(() => expect(rowIds()).toEqual(['run_a']))
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'title' } })
    expect(m.writes.at(-1)).toEqual({ view: 'state=failed&q=title', push: false })
    m.show('state=failed&q=title')
    expect(screen.getByRole<HTMLInputElement>('searchbox').value).toBe('title')
    expect(replace).not.toHaveBeenCalled()
    expect(push).not.toHaveBeenCalled()
    replace.mockRestore()
    push.mockRestore()
  })

  it('draws the unfiltered list when re-rendered with an empty view after a filter was set', async () => {
    const m = mount('state=failed&q=run_a')
    await waitFor(() => expect(rowIds()).toEqual(['run_a']), WAIT)
    expect(screen.getByRole<HTMLInputElement>('searchbox').value).toBe('run_a')
    m.show('')
    await waitFor(() => expect(rowIds()).toEqual(['run_a', 'run_b']))
    expect(screen.getByRole<HTMLInputElement>('searchbox').value).toBe('')
    expect(within(screen.getByRole('group', { name: 'Which runs' })).getByRole('button', { name: /^All/ }).getAttribute('aria-pressed')).toBe('true')
  })
})

describe('an unknown state= (row 11)', () => {
  it('draws one notice and shows all', async () => {
    mount('state=nope')
    await waitFor(() => expect(rowIds()).toEqual(['run_a', 'run_b']), WAIT)
    expect(screen.getAllByText('Ignored state=nope')).toHaveLength(1)
  })

  it('draws no notice for a state it takes', async () => {
    mount('state=not-ready')
    await screen.findByRole('group', { name: 'Which runs' }, WAIT)
    expect(screen.queryByText(/^Ignored/)).toBeNull()
  })
})

describe('?older=<n> is how many older pages are shown (row 12, /runs)', () => {
  it('reads two older pages in turn for older=2', async () => {
    mount('older=2')
    await waitFor(() => expect(rowIds()).toEqual(['run_a', 'run_b', 'run_c', 'run_d']), WAIT)
    expect(olderReads()).toEqual(['tok_1', 'tok_2'])
    // Still a way on: the third page is not read until asked.
    expect(screen.getByRole('button', { name: 'Show older runs' })).toBeTruthy()
  })

  it('writes n+1 in place on Show older runs, and reads the page', async () => {
    const m = mount('')
    await waitFor(() => expect(rowIds()).toEqual(['run_a', 'run_b']), WAIT)
    expect(olderReads()).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Show older runs' }))
    expect(m.writes.at(-1)).toEqual({ view: 'older=1', push: false })
    m.show('older=1')
    await waitFor(() => expect(rowIds()).toEqual(['run_a', 'run_b', 'run_c']))
    expect(olderReads()).toEqual(['tok_1'])
    fireEvent.click(screen.getByRole('button', { name: 'Show older runs' }))
    expect(m.writes.at(-1)).toEqual({ view: 'older=2', push: false })
    m.show('older=2')
    await waitFor(() => expect(rowIds()).toEqual(['run_a', 'run_b', 'run_c', 'run_d']))
    expect(olderReads()).toEqual(['tok_1', 'tok_2'])
  })

  it('stops when no page is left', async () => {
    mount('older=9')
    await waitFor(() => expect(rowIds()).toEqual(['run_a', 'run_b', 'run_c', 'run_d', 'run_e']), WAIT)
    expect(olderReads()).toEqual(['tok_1', 'tok_2', 'tok_3'])
    expect(screen.queryByRole('button', { name: 'Show older runs' })).toBeNull()
  })
})

describe('a run’s Changes tab (row 9)', () => {
  beforeEach(() => {
    api.loadRun.mockResolvedValue(ok({ run: { ...issueRun({ id: 'run_a' }), workflow_id: 'wf_1' } }))
  })

  it('replaces for a step chip and pushes for a file, keeping run= and tab=changes', async () => {
    const m = mount('run=run_a&tab=changes&file=src%2Fa.ts')
    const chip = await screen.findByRole('button', { name: 'chip fix' }, WAIT)
    fireEvent.click(chip)
    const step = m.writes.at(-1)!
    expect(step.push).toBe(false)
    const sp = new URLSearchParams(step.view)
    expect([sp.get('run'), sp.get('tab'), sp.get('step'), sp.get('file')]).toEqual(['run_a', 'changes', 'fix', 'src/a.ts'])
    fireEvent.click(screen.getByRole('button', { name: 'file b' }))
    const file = m.writes.at(-1)!
    expect(file.push).toBe(true)
    const fp = new URLSearchParams(file.view)
    expect([fp.get('run'), fp.get('tab'), fp.get('file')]).toEqual(['run_a', 'changes', 'src/b.ts'])
  })
})
