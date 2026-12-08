// TIMELINE AND OUTCOMES KEEP WHAT THE READER OPENED IN THE ADDRESS (issue 523, rows 13-16).
//
// Lanes: opening a lane in the inspector is an opened item, so it PUSHES
// `lane=` (Back closes it); a span, a filter or a zoom REPLACES. Outcomes: a
// figure's or a Reliability cell's rows are an opened list, so they push
// `rows=`, `at=` and `rows_key=`; every filter replaces. A value either page
// will not take is said once, as one 'Ignored x=y' notice, and the page draws
// its default.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'

import type { Result } from '../fetch'
import type { WorkflowRead } from '../api'
import { ledgerFixture } from '../outcomes.fixture'
import type { AttemptRow, Task, TaskPage, Tenant, Me } from '../types'
import { lanesRefused } from '../lanes'
import { ledgerRefused } from '../outcomes'

const api = vi.hoisted(() => ({
  loadAttemptsPage: vi.fn(),
  loadTaskEventsPage: vi.fn(),
  loadTasks: vi.fn(),
  loadTask: vi.fn(),
  loadWorkflow: vi.fn(),
  loadWorkflowsById: vi.fn(),
  loadOutcomes: vi.fn(),
  loadMe: vi.fn(),
  loadRunnerProfiles: vi.fn(),
  loadStats: vi.fn(),
  loadTasksInState: vi.fn(),
  loadTenants: vi.fn(),
  loadTaskWindow: vi.fn(),
}))
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>()
  return { ...real, ...api }
})

const { TimelineLanesScreen } = await import('../TimelineLanes')
const { ActivityScreen } = await import('../Activity')

const ok = <T,>(data: T): Result<T> => ({ status: 'ok', data, fetchedAt: Date.now() })
const NOW = Date.now()
const ago = (min: number) => new Date(NOW - min * 60_000).toISOString()

function task(id: string): Task {
  return {
    id, tenant_id: 'eng', state: 'SUCCEEDED', runner_profile: 'claude-code', resource_class: 'standard', provider: null,
    priority: 0, created_at: ago(300), updated_at: ago(100), started_at: ago(290), completed_at: ago(100),
    submitted_by: 'operator@example.com', attempt_count: 1, max_attempts: 3, park_reason: null, blocked_by: null,
    workflow_id: null, step_id: null, depends_on: null, cancel_requested: false, repository_url: null,
    current_generation: 1, current_lease_id: null,
  } as Task
}

function attempt(taskId: string): AttemptRow {
  return {
    attempt_id: `att_${taskId}_1`, task_id: taskId, tenant_id: 'eng', generation: 1, lease_id: 'l1',
    backend: 'cloud_run', execution_name: null, created_at: ago(240), started_at: ago(239),
    completed_at: ago(160), exit_code: 0, error: null, peak_rss_bytes: null, peak_disk_bytes: null,
    oom_near_miss: false, checkpoints: [], input_tokens: null, output_tokens: null, cache_read_input_tokens: null,
    cache_creation_input_tokens: null, cost_usd: null,
  }
}

function me(): Me {
  return {
    tenant: {
      tenant_id: 'eng', kind: 'group', principal: 'eng@example.com', display_name: null,
      created_at: '2026-09-01T00:00:00Z', max_active: 10, capacity_units: 20, monthly_budget_usd: null,
      enabled: true, credentials: [], service_account: null, gcs_prefix: null, namespace: null,
    },
    principal: { email: 'a@example.com', domain: 'example.com', groups: [], is_admin: false },
    environment: 'dev',
    environment_declared: true,
  }
}

beforeEach(() => {
  window.localStorage.clear()
  api.loadAttemptsPage.mockResolvedValue(
    ok({ tenant_id: 'eng', read_at: new Date(NOW).toISOString(), attempts: [attempt('task_solo')], next_page_token: null, coverage: { scope: 'page' } }),
  )
  api.loadTaskEventsPage.mockResolvedValue(ok({ events: [], next_page_token: null }))
  api.loadTasks.mockResolvedValue(ok({ tasks: [task('task_solo')] }))
  api.loadTask.mockResolvedValue({ status: 'error', error: { kind: 'server', httpStatus: 404, code: null, message: 'no' } })
  api.loadWorkflow.mockResolvedValue(ok({ workflow: { workflow_id: 'wf_x', state: 'SUCCEEDED', steps: [] }, tasks: [] } as unknown as WorkflowRead))
  api.loadWorkflowsById.mockResolvedValue(new Map())
  api.loadOutcomes.mockResolvedValue(ok(ledgerFixture()))
  api.loadMe.mockResolvedValue(ok(me()))
  api.loadRunnerProfiles.mockResolvedValue(ok(['claude-code', 'codex']))
  api.loadStats.mockResolvedValue(
    ok({ tenant_id: 'eng', dispatch_paused: false, tasks_by_state: {}, limits: {}, generated_at: new Date().toISOString() }),
  )
  api.loadTasksInState.mockResolvedValue(ok<TaskPage>({ tasks: [], next_page_token: null }))
  api.loadTenants.mockResolvedValue(ok({ tenants: [{ tenant_id: 'eng' } as Tenant] }))
  api.loadTaskWindow.mockResolvedValue(ok({ tasks: [], next_page_token: null }))
})

afterEach(() => {
  vi.clearAllMocks()
})

// ---------------------------------------------------------------- the pure refusals

describe('lanesRefused: what a Lanes link carried that the page will not take', () => {
  const since = '2026-09-02T00:00:00.000Z'
  const until = '2026-09-01T00:00:00.000Z'
  it.each([
    ['span=bogus', [['span', 'bogus']]],
    ['kind=nope', [['kind', 'nope']]],
    ['by=colour', [['by', 'colour']]],
    ['state=RUNNING&state=ASLEEP', [['state', 'ASLEEP']]],
    // A range needs both ends: with one malformed, the other is not drawn either, and is said.
    ['since=yesterday&until=2026-09-01T00%3A00%3A00Z', [['since', 'yesterday'], ['until', '2026-09-01T00:00:00Z']]],
    ['since=2026-09-01T00%3A00%3A00Z', [['since', '2026-09-01T00:00:00Z']]],
    [`since=${encodeURIComponent(since)}&until=${encodeURIComponent(until)}`, [['since', since], ['until', until]]],
    ['span=7d&kind=steps&by=profile&state=FAILED&lane=task_x', []],
    [`since=${encodeURIComponent(until)}&until=${encodeURIComponent(since)}`, []],
    ['', []],
  ])('%s refuses %j', (view, pairs) => {
    expect(lanesRefused(view)).toEqual(pairs)
  })
})

describe('ledgerRefused: what an Outcomes link carried that the page will not take', () => {
  it.each([
    ['span=bogus', [['span', 'bogus']]],
    ['bucket=bogus', [['bucket', 'bogus']]],
    ['kind=nope', [['kind', 'nope']]],
    ['group=colour', [['group', 'colour']]],
    ['rows=exploded', [['rows', 'exploded']]],
    ['tenant=Not_A_Tenant', [['tenant', 'Not_A_Tenant']]],
    ['profile=-bad', [['profile', '-bad']]],
    ['span=30d&bucket=day&kind=steps&group=model&rows=failed&tenant=eng&profile=codex', []],
    ['', []],
  ])('%s refuses %j', (view, pairs) => {
    expect(ledgerRefused(view)).toEqual(pairs)
  })
})

// ---------------------------------------------------------------- Lanes

/** A lane's name, the button that opens and closes it in the inspector (its title ends in the task id). */
async function laneButton(id: string): Promise<HTMLElement> {
  const named = await screen.findAllByRole('button', { pressed: false })
  const all = [...named, ...screen.queryAllByRole('button', { pressed: true })]
  const hit = all.find((b) => b.getAttribute('title')?.endsWith(` · ${id}`) === true)
  expect(hit, `no lane button for ${id}`).toBeTruthy()
  return hit!
}

/** The page's 'Ignored x=y' statuses. */
const ignored = (): HTMLElement[] => screen.queryAllByRole('status').filter((s) => /Ignored/.test(s.textContent ?? ''))

/** The second argument onView was last called with. */
function lastOpts(onView: ReturnType<typeof vi.fn>): { push?: boolean } | undefined {
  return onView.mock.calls.at(-1)![1] as { push?: boolean } | undefined
}

describe('Lanes: an opened lane pushes, a filter replaces', () => {
  it('opening a lane calls onView with push true and lane=, closing pushes its removal', async () => {
    const onView = vi.fn()
    const { rerender } = render(<TimelineLanesScreen view={null} onView={onView} />)
    await waitFor(() => expect(api.loadTaskEventsPage).toHaveBeenCalled())
    fireEvent.click(await laneButton('task_solo'))
    expect(onView).toHaveBeenLastCalledWith('lane=task_solo', { push: true })
    rerender(<TimelineLanesScreen view="lane=task_solo" onView={onView} />)
    fireEvent.click(await laneButton('task_solo'))
    expect(onView).toHaveBeenLastCalledWith('', { push: true })
  })

  it('a span press writes the view without push', () => {
    const onView = vi.fn()
    render(<TimelineLanesScreen view={null} onView={onView} />)
    const span = screen.getByRole('group', { name: 'Span' })
    fireEvent.click(within(span).getByRole('button', { name: '7d' }))
    expect(onView).toHaveBeenCalledTimes(1)
    expect(onView.mock.calls[0]![0]).toBe('span=7d')
    expect(lastOpts(onView)?.push).not.toBe(true)
  })
})

describe('Lanes: a bad value is said once and the default drawn', () => {
  it('span=bogus draws exactly one status, "Ignored span=bogus", and the 24h span', async () => {
    render(<TimelineLanesScreen view="span=bogus" onView={() => {}} />)
    await waitFor(() => expect(api.loadAttemptsPage).toHaveBeenCalled())
    const said = ignored()
    expect(said).toHaveLength(1)
    expect(said[0]!.textContent).toBe('Ignored span=bogus')
    const span = screen.getByRole('group', { name: 'Span' })
    expect(within(span).getByRole('button', { name: '24h' }).getAttribute('aria-pressed')).toBe('true')
    const args = api.loadAttemptsPage.mock.calls[0]![0] as { since: string; until: string }
    expect(Date.parse(args.until) - Date.parse(args.since)).toBe(24 * 3_600_000)
  })

  it('an inverted since/until is reported, and the default range is drawn', async () => {
    const since = '2026-09-02T00:00:00.000Z'
    const until = '2026-09-01T00:00:00.000Z'
    render(<TimelineLanesScreen view={`since=${encodeURIComponent(since)}&until=${encodeURIComponent(until)}`} onView={() => {}} />)
    await waitFor(() => expect(api.loadAttemptsPage).toHaveBeenCalled())
    const said = ignored()
    expect(said).toHaveLength(1)
    expect(said[0]!.textContent).toBe(`Ignored since=${since}, until=${until}`)
    const args = api.loadAttemptsPage.mock.calls[0]![0] as { since: string; until: string }
    expect(Date.parse(args.until) - Date.parse(args.since)).toBe(24 * 3_600_000)
  })

  it('a bad value and an Outcomes key are one notice, not two', async () => {
    render(<TimelineLanesScreen view="span=bogus&table=1" onView={() => {}} />)
    await waitFor(() => expect(api.loadAttemptsPage).toHaveBeenCalled())
    const said = ignored()
    expect(said).toHaveLength(1)
    expect(said[0]!.textContent).toBe('Ignored span=bogus, table=1')
    expect(screen.getByRole('link', { name: /Open it on Outcomes/ })).toBeTruthy()
  })

  it('goes when dismissed, and when the bad key leaves the view', () => {
    const { rerender } = render(<TimelineLanesScreen view="span=bogus" onView={() => {}} />)
    expect(screen.getByText('Ignored span=bogus')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByText('Ignored span=bogus')).toBeNull()
    rerender(<TimelineLanesScreen view="kind=nope" onView={() => {}} />)
    expect(screen.getByText('Ignored kind=nope')).toBeTruthy()
    rerender(<TimelineLanesScreen view="span=7d" onView={() => {}} />)
    expect(ignored()).toHaveLength(0)
  })
})

// ---------------------------------------------------------------- Outcomes

async function outcomes(view: string | null, onView: (q: string, o?: { push?: boolean }) => void = () => {}): Promise<void> {
  render(<ActivityScreen view={view} onView={onView} />)
  await waitFor(() => expect(api.loadOutcomes).toHaveBeenCalled())
}

describe('Outcomes: an opened figure pushes', () => {
  it("opening a figure's rows calls onView with push true and rows=", async () => {
    const onView = vi.fn()
    await outcomes('', onView)
    const [link] = await screen.findAllByRole('link', { name: /failed in the span/ })
    fireEvent.click(link!)
    expect(lastOpts(onView)?.push).toBe(true)
    expect(new URLSearchParams(onView.mock.calls.at(-1)![0] as string).get('rows')).toBe('failed')
  })

  it('closing the rows pushes their removal; a filter does not push', async () => {
    const onView = vi.fn()
    await outcomes('span=7d&rows=failed&at=2026-09-22T00%3A00%3A00%2B03%3A00', onView)
    fireEvent.click(await screen.findByRole('button', { name: 'close' }))
    expect(onView.mock.calls.at(-1)![0]).toBe('span=7d')
    expect(lastOpts(onView)?.push).toBe(true)
    onView.mockClear()
    fireEvent.click(within(screen.getByRole('group', { name: 'Span' })).getByRole('button', { name: '30d' }))
    expect(onView).toHaveBeenCalled()
    expect(lastOpts(onView)?.push).not.toBe(true)
  })
})

describe('Outcomes: a bad value is said once and the default drawn', () => {
  it('bucket=bogus draws one "Ignored bucket=bogus" notice and the auto bucket', async () => {
    await outcomes('bucket=bogus')
    const said = ignored()
    expect(said).toHaveLength(1)
    expect(said[0]!.textContent).toBe('Ignored bucket=bogus')
    const bucket = screen.getAllByRole('combobox').find((c) => within(c).queryByRole('option', { name: 'week' }) !== null)
    expect(bucket, 'no bucket control').toBeTruthy()
    expect((bucket as HTMLSelectElement).value).toBe('auto')
    const q = api.loadOutcomes.mock.calls[0]![0] as URLSearchParams
    expect(q.get('bucket') ?? 'auto').toBe('auto')
  })
})
