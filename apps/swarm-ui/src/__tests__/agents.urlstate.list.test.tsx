/* eslint-disable testing-library/no-node-access, testing-library/no-container -- a row is read by its `data-task-id` and its opener is an empty link laid over it (`.cr-open`), as agents.workredesign.test.tsx reads them */
// THE AGENTS LIST CARRIES ITS QUERY (issue 522, step 2: the list half).
//
// WHAT EACH CASE HOLDS:
//   * an agent row's opener, a Live wall tile and each list tab is an <a href>
//     to its /agents address (a row and a tile under the tab shown, with the
//     list's query), so cmd-click, middle-click and copy-link work;
//   * a plain left click still calls the screen's handler (onOpen, the tab
//     choice), and a click with a modifier or another button does not: the
//     browser takes it;
//   * the list opened with profile=x&q=abc&owner=me&sort=spent draws those
//     four controls set and the rows filtered and sorted by them;
//   * changing the profile, the search, the owner, the sort, the Browsers
//     switch and the Needs-you kind each writes its key with replace;
//   * needs=<kind> picks the strip's kind, and an unknown kind picks none.
//
// The route is a RouteParamsProvider with a fixed view and a spy for onView,
// as App hands it. Stubbed reads only; no network, no credentials.

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Result } from '../fetch'
import type { Task, TaskPage, TaskState } from '../types'

const api = vi.hoisted(() => ({
  loadTasks: vi.fn(),
  loadAttempts: vi.fn(() => Promise.resolve({ status: 'error', error: { kind: 'unreachable', httpStatus: null, code: null, message: 'no' } })),
}))

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  return { ...actual, ...api }
})

// The still opens a live socket; here it is a marked box.
vi.mock('../LiveThumb', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../LiveThumb')>()
  return { ...actual, LiveThumb: ({ taskId }: { taskId: string }) => <span className="still-stub" data-still={taskId} /> }
})

import { AgentsScreen } from '../Agents'
import { resetListSnap } from '../listSnap'
import { RouteParamsProvider } from '../routeParam'
import type { AgentList } from '../agentlist'

const NOW = '2026-09-23T12:00:00.000Z'
const THEN = '2026-09-23T10:00:00.000Z'

function task(id: string, state: TaskState, over: Partial<Task> = {}): Task {
  return {
    id,
    tenant_id: 'acme',
    state,
    runner_profile: 'claude-code',
    resource_class: 'standard',
    provider: 'anthropic',
    priority: 5,
    created_at: THEN,
    updated_at: NOW,
    started_at: THEN,
    completed_at: ['SUCCEEDED', 'FAILED', 'CANCELLED'].includes(state) ? NOW : null,
    submitted_by: 'alex@acme.test',
    attempt_count: 1,
    max_attempts: 3,
    park_reason: state === 'PARKED' ? 'QUOTA_EXHAUSTED' : null,
    blocked_by: null,
    workflow_id: null,
    step_id: null,
    depends_on: null,
    cancel_requested: false,
    repository_url: null,
    model: null,
    timeout_seconds: 3600,
    next_eligible_at: null,
    metadata: {},
    repository_ref: null,
    input: {},
    last_error: null,
    result_summary: null,
    latest_checkpoint: null,
    current_generation: 1,
    current_lease_id: null,
    ...over,
  }
}

const BROWSER = task('task_aaaaaaaa00000000000a', 'RUNNING', {
  runner_profile: 'claude-code-browser',
  metadata: { title: 'Book the demo' },
  cost_usd_total: 1.5,
})
const PLAIN = task('task_bbbbbbbb00000000000b', 'RUNNING', { metadata: { title: 'Plain one' }, cost_usd_total: 0.25 })

// The view's rows: three on profile `x`, owned by `me`, two of them matching `abc`.
const X_CHEAP = task('task_cccccccc00000000000c', 'RUNNING', { runner_profile: 'x', submitted_by: 'me', metadata: { title: 'abc cheap' }, cost_usd_total: 0.5 })
const X_DEAR = task('task_dddddddd00000000000d', 'RUNNING', { runner_profile: 'x', submitted_by: 'me', metadata: { title: 'abc dear' }, cost_usd_total: 9 })
const X_OTHER = task('task_eeeeeeee00000000000e', 'RUNNING', { runner_profile: 'x', submitted_by: 'me', metadata: { title: 'zzz other' }, cost_usd_total: 5 })
const Y_ABC = task('task_ffffffff00000000000f', 'RUNNING', { runner_profile: 'y', submitted_by: 'me', metadata: { title: 'abc on y' }, cost_usd_total: 7 })
const X_THEM = task('task_aaaabbbb00000000000a', 'RUNNING', { runner_profile: 'x', submitted_by: 'them', metadata: { title: 'abc theirs' }, cost_usd_total: 8 })

function media(): void {
  vi.stubGlobal('innerWidth', 1440)
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  }))
}

interface Landed {
  container: HTMLElement
  onOpen: ReturnType<typeof vi.fn>
  onList: ReturnType<typeof vi.fn>
  onView: ReturnType<typeof vi.fn>
}

async function land(tasks: Task[], view = '', list: AgentList = { tab: 'live', state: null }): Promise<Landed> {
  media()
  api.loadTasks.mockResolvedValue({ status: 'ok', data: { tasks, tenant_id: 'acme' }, fetchedAt: Date.now() } satisfies Result<TaskPage>)
  const onOpen = vi.fn()
  const onList = vi.fn()
  const onView = vi.fn()
  const { container } = render(
    <RouteParamsProvider value={{ routeKey: 'work/running', view, onView, notice: null }}>
      <AgentsScreen onOpen={onOpen} taskId={null} list={list} onList={onList} />
    </RouteParamsProvider>,
  )
  await waitFor(() => expect(container.querySelector('.ag-list-tabs [role="tab"]')).not.toBeNull())
  return { container, onOpen, onList, onView }
}

function rowOpener(container: HTMLElement, id: string): HTMLElement {
  const opener = container.querySelector<HTMLElement>(`.row.is-compact[data-task-id="${id}"] > .cr-open`)
  expect(opener, `no row for ${id}`).not.toBeNull()
  return opener!
}

function names(container: HTMLElement): string[] {
  return [...container.querySelectorAll<HTMLElement>('.row.is-compact')].map((r) => r.getAttribute('data-task-id') ?? '')
}

/** The view the last onView call wrote, and whether it pushed. */
function lastWrite(onView: ReturnType<typeof vi.fn>): { view: URLSearchParams; push: boolean } {
  expect(onView).toHaveBeenCalled()
  const [view, opts] = onView.mock.lastCall as [string, { push: boolean }]
  return { view: new URLSearchParams(view), push: opts.push }
}

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
  resetListSnap()
  api.loadTasks.mockReset()
})

describe('rows, wall tiles and tabs are links', () => {
  it('draws a row opener as an anchor to the agent under the tab shown, with the list query', async () => {
    const { container } = await land([PLAIN], 'q=Plain&owner=alex&agent.stream=x', { tab: 'live', state: null, grouped: true })
    const a = rowOpener(container, PLAIN.id)
    expect(a.tagName).toBe('A')
    const href = new URL(a.getAttribute('href')!, 'https://console.test')
    expect(href.pathname).toBe(`/agents/live/${PLAIN.id}`)
    expect(href.searchParams.get('group')).toBe('wf')
    expect(href.searchParams.get('q')).toBe('Plain')
    expect(href.searchParams.get('owner')).toBe('alex')
    // A pane's own key is not the list's: it does not ride into another agent.
    expect(href.searchParams.has('agent.stream')).toBe(false)
  })

  it('a plain click on a row opens it; a meta or middle click leaves it to the browser', async () => {
    const { container, onOpen } = await land([PLAIN])
    const a = rowOpener(container, PLAIN.id)
    fireEvent.click(a, { metaKey: true })
    fireEvent.click(a, { button: 1 })
    fireEvent.click(a, { ctrlKey: true })
    expect(onOpen).not.toHaveBeenCalled()
    const plain = fireEvent.click(a)
    expect(plain).toBe(false) // default prevented: the app opens it, not the browser
    expect(onOpen).toHaveBeenCalledWith(PLAIN.id)
  })

  it('keeps the whole row a click target', async () => {
    const { container, onOpen } = await land([PLAIN])
    const row = container.querySelector<HTMLElement>(`.row.is-compact[data-task-id="${PLAIN.id}"]`)!
    fireEvent.click(row.querySelector('.cr-name')!)
    expect(onOpen).toHaveBeenCalledWith(PLAIN.id)
  })

  it('draws a wall tile as an anchor to its agent, opened by a plain click only', async () => {
    const { onOpen } = await land([BROWSER, PLAIN], 'profile=claude-code-browser')
    const dock = screen.getByRole('complementary', { name: 'Live browsers' })
    const tile = within(dock).getByRole('link', { name: /Book the demo/ })
    const href = new URL(tile.getAttribute('href')!, 'https://console.test')
    expect(href.pathname).toBe(`/agents/live/${BROWSER.id}`)
    expect(href.searchParams.get('profile')).toBe('claude-code-browser')
    fireEvent.click(tile, { metaKey: true })
    fireEvent.click(tile, { button: 1 })
    expect(onOpen).not.toHaveBeenCalled()
    fireEvent.click(tile)
    expect(onOpen).toHaveBeenCalledWith(BROWSER.id)
  })

  it('draws each list tab as an anchor to /agents/<tab>, chosen by a plain click only', async () => {
    const { container, onList } = await land([PLAIN])
    const tabs = [...container.querySelectorAll<HTMLElement>('.ag-list-tabs > [role="tab"]')]
    expect(tabs.map((t) => t.tagName)).toEqual(['A', 'A', 'A'])
    expect(tabs.map((t) => t.getAttribute('href'))).toEqual(['/agents/live', '/agents/waiting', '/agents/recent'])
    expect(tabs.map((t) => t.getAttribute('aria-selected'))).toEqual(['true', 'false', 'false'])
    onList.mockClear()
    fireEvent.click(tabs[2]!, { metaKey: true })
    fireEvent.click(tabs[2]!, { button: 1 })
    expect(onList).not.toHaveBeenCalled()
    fireEvent.click(tabs[2]!)
    expect(onList).toHaveBeenLastCalledWith(expect.objectContaining({ tab: 'recent' }))
    expect(tabs[2]!.getAttribute('aria-selected')).toBe('true')
  })
})

describe('the list reads its controls from the URL', () => {
  it('opens profile=x&q=abc&owner=me&sort=spent with the four controls set and the rows filtered and sorted', async () => {
    const { container } = await land([X_CHEAP, X_DEAR, X_OTHER, Y_ABC, X_THEM], 'profile=x&q=abc&owner=me&sort=spent')
    expect(container.querySelector<HTMLSelectElement>('.ag-filter-profile select')!.value).toBe('x')
    expect(screen.getByRole<HTMLInputElement>('searchbox', { name: 'Find by name or task id' }).value).toBe('abc')
    expect(screen.getByRole<HTMLSelectElement>('combobox', { name: 'Owner' }).value).toBe('me')
    expect(screen.getByRole<HTMLInputElement>('checkbox', { name: 'Most spent first' }).checked).toBe(true)
    expect(names(container)).toEqual([X_DEAR.id, X_CHEAP.id])
  })

  it('keeps a profile the options no longer hold as the chosen one', async () => {
    const { container } = await land([PLAIN], 'profile=gone')
    const select = container.querySelector<HTMLSelectElement>('.ag-filter-profile select')!
    expect(select.value).toBe('gone')
    expect(names(container)).toEqual([])
  })

  it('reads sort=started-asc and started-desc as the Started sort, and a value outside the three as none', async () => {
    const first = await land([PLAIN], 'sort=started-asc')
    expect(first.container.querySelector('.ag-sort')!.textContent).toBe('Started, oldest first')
    first.container.remove()
    const second = await land([PLAIN], 'sort=bogus')
    expect(second.container.querySelector('.ag-sort')!.getAttribute('aria-pressed')).toBe('false')
    expect(screen.getAllByRole<HTMLInputElement>('checkbox', { name: 'Most spent first' }).at(-1)!.checked).toBe(false)
  })

  it('reads only=browsers as the Browsers switch', async () => {
    const { container } = await land([BROWSER, PLAIN], 'only=browsers')
    expect(names(container)).toEqual([BROWSER.id])
  })
})

describe('changing a control writes its key with replace', () => {
  it('the profile', async () => {
    const { container, onView } = await land([X_CHEAP, Y_ABC], 'q=abc')
    fireEvent.change(container.querySelector('.ag-filter-profile select')!, { target: { value: 'x' } })
    const w = lastWrite(onView)
    expect(w.push).toBe(false)
    expect(w.view.get('profile')).toBe('x')
    expect(w.view.get('q')).toBe('abc')
  })

  it('the search, without re-reading the list', async () => {
    const { onView } = await land([X_CHEAP])
    const reads = api.loadTasks.mock.calls.length
    fireEvent.change(screen.getByRole('searchbox', { name: 'Find by name or task id' }), { target: { value: 'ab' } })
    const w = lastWrite(onView)
    expect(w.push).toBe(false)
    expect(w.view.get('q')).toBe('ab')
    await screen.findByRole('searchbox', { name: 'Find by name or task id' })
    expect(api.loadTasks.mock.calls).toHaveLength(reads)
  })

  it('the owner', async () => {
    const { onView } = await land([X_CHEAP, X_THEM])
    fireEvent.change(screen.getByRole('combobox', { name: 'Owner' }), { target: { value: 'them' } })
    const w = lastWrite(onView)
    expect(w.push).toBe(false)
    expect(w.view.get('owner')).toBe('them')
  })

  it('the sort: Started cycles started-desc, started-asc, none; Most spent first writes spent', async () => {
    const desc = await land([PLAIN])
    fireEvent.click(desc.container.querySelector('.ag-sort')!)
    expect(lastWrite(desc.onView)).toEqual({ view: new URLSearchParams('sort=started-desc'), push: false })
    desc.container.remove()

    const asc = await land([PLAIN], 'sort=started-desc')
    fireEvent.click(asc.container.querySelector('.ag-sort')!)
    expect(lastWrite(asc.onView).view.get('sort')).toBe('started-asc')
    asc.container.remove()

    const off = await land([PLAIN], 'sort=started-asc&q=x')
    fireEvent.click(off.container.querySelector('.ag-sort')!)
    const w = lastWrite(off.onView)
    expect(w.push).toBe(false)
    expect(w.view.has('sort')).toBe(false)
    expect(w.view.get('q')).toBe('x')
    off.container.remove()

    const spent = await land([PLAIN])
    fireEvent.click(within(spent.container).getByRole('checkbox', { name: 'Most spent first' }))
    expect(lastWrite(spent.onView)).toEqual({ view: new URLSearchParams('sort=spent'), push: false })
  })

  it('the Browsers switch', async () => {
    const { onView } = await land([BROWSER, PLAIN])
    const group = screen.getByRole('group', { name: 'All live agents or the browser agents among them' })
    fireEvent.click(within(group).getByRole('button', { name: /Browsers/ }))
    const w = lastWrite(onView)
    expect(w.push).toBe(false)
    expect(w.view.get('only')).toBe('browsers')
  })

  it('the Needs-you kind', async () => {
    const failed = ['1', '2', '3'].map((n) => task(`task_${n.repeat(8)}00000000000${n}`, 'FAILED', { metadata: { title: `broke ${n}` } }))
    const { onView } = await land(failed, '', { tab: 'recent', state: null })
    const strip = screen.getByRole('region', { name: 'Needs you' })
    fireEvent.click(within(strip).getByRole('button', { expanded: false }))
    fireEvent.click(within(strip).getByRole('button', { name: '1 more failed' }))
    const w = lastWrite(onView)
    expect(w.push).toBe(false)
    expect(w.view.get('needs')).toBe('failed')
  })
})

describe('needs=<kind> picks the strip\'s kind', () => {
  const failed = ['1', '2', '3'].map((n) => task(`task_${n.repeat(8)}00000000000${n}`, 'FAILED', { metadata: { title: `broke ${n}` } }))

  it('a known kind filters the strip to it', async () => {
    const { container } = await land(failed, 'needs=failed', { tab: 'recent', state: null })
    const list = container.querySelector('.ny .ny-list')!
    expect(list.getAttribute('aria-label')).toBe('Needs you: Failed')
    // Picked, the kind is not folded into "N more".
    expect(list.querySelectorAll('li')).toHaveLength(3)
  })

  it('an unknown kind picks none', async () => {
    const { container } = await land(failed, 'needs=bogus', { tab: 'recent', state: null })
    expect(container.querySelector('.ny .ny-list')!.getAttribute('aria-label')).toBe('Needs you')
  })
})
