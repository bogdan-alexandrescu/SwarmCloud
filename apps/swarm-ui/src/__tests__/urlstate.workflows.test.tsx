/* eslint-disable testing-library/no-node-access -- the grid's chips, the list's rows, the Changes matrix and the inspector dock are read by their classes, as workflow.page.split.test.tsx and changes.matrix.test.tsx do */
/**
 * WORK › WORKFLOWS KEEPS WHAT THE READER IS LOOKING AT IN THE URL (issue 523,
 * epic 529). An opened item -- the Table at a stage from its tally, a picked
 * step, a list row in the inspector, a Changes file -- is pushed, so Back
 * undoes it; a step chip and paging replace. A tab, state or sort the screen
 * will not take is said once ('Ignored x=y') and the default is drawn, and
 * `older=<n>` reads the same older pages again on a reload.
 *
 * Mounted as the existing workflow.*.test.tsx files mount it: with a `view`
 * and a recording `onView(view, opts)`, App's router left out.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Result } from '../fetch'
import type { WorkflowBoard, WorkflowUsage } from '../api'
import type { ArtifactContent, GitSummary, Task, TaskState, Workflow, WorkflowPage, WorkflowStep } from '../types'
import { attempt, task as baseTask } from './runfixture'
import { ownFromBoard } from './workflowsById'

const api = vi.hoisted(() => ({
  loadWorkflowBoard: vi.fn(),
  loadWorkflowUsage: vi.fn(),
  loadWorkflow: vi.fn(),
  loadOlderWorkflows: vi.fn(),
  loadAttempts: vi.fn(),
  loadArtifactContent: vi.fn(),
  loadTask: vi.fn(),
  loadTaskEventsPage: vi.fn(),
}))
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>()
  return { ...real, ...api }
})

const { WorkflowsScreen } = await import('../Workflows')
const { workflowQueryRefused } = await import('../workflowlist')

const T0 = Date.parse('2026-12-08T12:00:00.000Z')
const iso = (offsetSeconds: number) => new Date(T0 + offsetSeconds * 1000).toISOString()

function step(step_id: string, depends_on: string[], task_id: string | null = null): WorkflowStep {
  return { step_id, runner_profile: 'claude-code', resource_class: 'standard', depends_on, input_from: {}, task_id }
}

function task(id: string, wf: string, stepId: string, state: TaskState, over: Partial<Task> = {}): Task {
  return baseTask({
    id,
    tenant_id: 'eng',
    state,
    workflow_id: wf,
    step_id: stepId,
    created_at: iso(-600),
    updated_at: iso(-60),
    started_at: iso(-500),
    completed_at: state === 'RUNNING' ? null : iso(-100),
    ...over,
  })
}

function workflow(id: string, state: TaskState, steps: WorkflowStep[], ageSeconds = 3000): Workflow {
  return {
    workflow_id: id,
    state,
    tenant_id: 'eng',
    stored_state: state,
    state_source: 'derived',
    rollup: { state, complete: true, reason: 'test', counts: {}, unreadable_steps: [], unstarted_steps: [], steps_read: steps.length },
    created_at: iso(-ageSeconds),
    updated_at: iso(-60),
    submitted_by: 'priya@example.com',
    priority: 0,
    on_step_failure: 'continue',
    cancel_requested: false,
    steps,
  }
}

// ---------------------------------------------------------------- the patches the Changes tab reads

const PATCH = 'swarm-work.patch'
function section(path: string, at: number): string {
  return [`diff --git a/${path} b/${path}`, `--- a/${path}`, `+++ b/${path}`, `@@ -${at},1 +${at},1 @@`, '-a', '+b'].join('\n') + '\n'
}
const fileRow = (path: string) => ({ path, old_path: null, status: 'M' as const, insertions: 1, deletions: 1, binary: false })
const IMPL_GIT: GitSummary = { base: 'abc', patch: PATCH, files: [fileRow('src/one.ts'), fileRow('src/two.ts')] }
const FIX_GIT: GitSummary = { base: 'def', patch: PATCH, files: [fileRow('src/one.ts')] }
const PATCHES: Record<string, string> = { t_impl: section('src/one.ts', 1) + section('src/two.ts', 3), t_fix: section('src/one.ts', 5) }

function served(taskId: string, content: string): ArtifactContent {
  return {
    task_id: taskId,
    tenant_id: 'eng',
    attempt_id: 'att_1',
    artifact: { name: PATCH, bytes: content.length, uri: null },
    status: 'ok',
    detail: null,
    key: 'k',
    uri: null,
    content,
    total_bytes: content.length,
    offset: 0,
    returned_bytes: content.length,
    next_offset: null,
    truncated: false,
    redacted: true,
    redaction_count: 0,
    redaction: { applied_at_read_time: true, rules: 9 },
  }
}

/** Two workflows: wf_build (two stages) and wf_chg (two steps that changed files). */
function fixture(nextPageToken: string | null = null): WorkflowBoard {
  const build = workflow('wf_build', 'RUNNING', [step('build-login', [], 't_bl'), step('build-search', [], 't_bs'), step('review-login', ['build-login'], 't_rl')])
  const chg = workflow('wf_chg', 'SUCCEEDED', [step('implement', [], 't_impl'), step('fix', ['implement'], 't_fix')], 4000)
  const tasks = new Map<string, Task>([
    ['t_bl', task('t_bl', 'wf_build', 'build-login', 'SUCCEEDED')],
    ['t_bs', task('t_bs', 'wf_build', 'build-search', 'FAILED')],
    ['t_rl', task('t_rl', 'wf_build', 'review-login', 'RUNNING')],
    ['t_impl', task('t_impl', 'wf_chg', 'implement', 'SUCCEEDED', { result_summary: { git: IMPL_GIT, artifacts: [{ name: PATCH, bytes: 100, uri: 'gs://b/p' }] } })],
    ['t_fix', task('t_fix', 'wf_chg', 'fix', 'SUCCEEDED', { result_summary: { git: FIX_GIT, artifacts: [{ name: PATCH, bytes: 100, uri: 'gs://b/p' }] } })],
  ])
  return { workflows: [build, chg], taskById: tasks, statesDetail: null, nextPageToken }
}

let clock: { mockRestore: () => void } | null = null

beforeEach(() => {
  clock = vi.spyOn(Date, 'now').mockReturnValue(T0)
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: 1440 })
  api.loadWorkflowBoard.mockResolvedValue({ status: 'ok', data: fixture(), fetchedAt: T0 } satisfies Result<WorkflowBoard>)
  api.loadWorkflow.mockImplementation(ownFromBoard(api.loadWorkflowBoard))
  api.loadWorkflowUsage.mockResolvedValue({ status: 'empty', fetchedAt: T0 } satisfies Result<WorkflowUsage>)
  api.loadAttempts.mockResolvedValue({ status: 'ok', data: { attempts: [attempt(1)] }, fetchedAt: T0 })
  api.loadArtifactContent.mockImplementation((id: string) => Promise.resolve({ status: 'ok', data: served(id, PATCHES[id] ?? ''), fetchedAt: T0 }))
  api.loadTask.mockImplementation((id: string) => {
    const t = fixture().taskById?.get(id)
    return Promise.resolve(
      t === undefined
        ? { status: 'error', error: { kind: 'not_found', httpStatus: 404, code: null, message: 'no such task' } }
        : { status: 'ok', data: t, fetchedAt: T0 },
    )
  })
  api.loadTaskEventsPage.mockResolvedValue({ status: 'empty', fetchedAt: T0 })
  api.loadOlderWorkflows.mockReset()
  try {
    window.localStorage.clear()
  } catch {
    /* storage refused */
  }
})

afterEach(() => {
  // The screen is unmounted by the runner's own cleanup; only the clock is put back here.
  clock?.mockRestore()
})

type Call = [string, { push?: boolean } | undefined]
const lastCall = (onView: ReturnType<typeof vi.fn>): Call => onView.mock.calls.at(-1) as Call
const pushed = (c: Call) => c[1]?.push === true
const params = (c: Call) => new URLSearchParams(c[0])

const dock = () => document.querySelector<HTMLElement>('.wi-dock')
const chip = (stepId: string) => document.querySelector<HTMLButtonElement>(`.sg [data-step="${stepId}"]`)

async function pageOf(view: string, onView = vi.fn()) {
  render(<WorkflowsScreen view={view} onView={onView} />)
  await waitFor(() => expect(document.querySelector('.wi[data-screen="workflow"] .wi-main')).toBeTruthy())
  return onView
}

/** A router that keeps the view it is given, as App's does, and records every write. */
function Routed({ initial, onView }: Readonly<{ initial: string; onView: (view: string, opts?: { push?: boolean }) => void }>) {
  const [view, setView] = useState(initial)
  return (
    <WorkflowsScreen
      view={view}
      onView={(v, opts) => {
        onView(v, opts)
        setView(v)
      }}
    />
  )
}

async function listOf(view: string, onView = vi.fn()) {
  render(<WorkflowsScreen view={view} onView={onView} />)
  await waitFor(() => expect(document.querySelector('.wfg-table tbody tr')).toBeTruthy())
  return onView
}

const noticesSaying = (words: string) => [...document.querySelectorAll('[role="status"]')].filter((n) => n.textContent === words)

describe('row 1: a stage tally opens the Table at that stage as a pushed entry', () => {
  it('calls onView with push and a view holding tab=table, the stage and its state', async () => {
    const onView = await pageOf('wf=wf_build')
    await waitFor(() => expect(document.querySelector('.sg button.sg-tally')).toBeTruthy())
    fireEvent.click(document.querySelector<HTMLButtonElement>('.sg button.sg-tally')!)
    const c = lastCall(onView)
    expect(pushed(c)).toBe(true)
    expect(params(c).get('wf')).toBe('wf_build')
    expect(params(c).get('tab')).toBe('table')
    expect(params(c).get('stage')).toBe('0')
    expect(params(c).get('stepstate')).not.toBeNull()
  })
})

describe('row 2: the picked step is ?pick=<step_id>, pushed', () => {
  it('a grid pick writes pick= with push, and closing removes it with push', async () => {
    const onView = vi.fn()
    render(<Routed initial="wf=wf_build" onView={onView} />)
    await waitFor(() => expect(chip('build-login')).toBeTruthy())
    fireEvent.click(chip('build-login')!)
    const c = lastCall(onView)
    expect(pushed(c)).toBe(true)
    expect(params(c).get('pick')).toBe('build-login')
    expect(params(c).get('wf')).toBe('wf_build')
    // The view the router now holds opens the inspector on it.
    await waitFor(() => expect(dock()!.getAttribute('aria-label')).toBe('Step build-login'))
    fireEvent.click(within(dock()!).getByRole('button', { name: 'Close the inspector' }))
    const closed = lastCall(onView)
    expect(pushed(closed)).toBe(true)
    expect(params(closed).get('pick')).toBeNull()
  })

  it('a view carrying pick= opens the step inspector on that step', async () => {
    await pageOf('wf=wf_build&pick=build-search')
    await waitFor(() => expect(dock()!.getAttribute('aria-label')).toBe('Step build-search'))
  })

  it('a pick= the workflow does not have says so once and opens no inspector', async () => {
    await pageOf('wf=wf_build&pick=no-such-step')
    await waitFor(() => expect(noticesSaying('Step in this link not found.')).toHaveLength(1))
    expect(dock()!.getAttribute('aria-label')).toBe('Workflow overview')
  })

  it('a step picked on the Table writes pick= with push', async () => {
    const onView = await pageOf('wf=wf_build&tab=table')
    await waitFor(() => expect(document.querySelector('.wi-main button.wf-pick[data-step="build-search"]')).toBeTruthy())
    fireEvent.click(document.querySelector<HTMLElement>('.wi-main button.wf-pick[data-step="build-search"]')!)
    const c = lastCall(onView)
    expect(pushed(c)).toBe(true)
    expect(params(c).get('pick')).toBe('build-search')
    expect(params(c).get('tab')).toBe('table')
  })
})

describe('row 3: the row picked on the list is ?open=<wf_id>, pushed', () => {
  it('a list pick writes open= with push', async () => {
    const onView = await listOf('')
    fireEvent.click(document.querySelector<HTMLElement>('tr[data-workflow="wf_build"]')!)
    const c = lastCall(onView)
    expect(pushed(c)).toBe(true)
    expect(c[0]).toBe('open=wf_build')
  })

  it('a view carrying open= draws the workflow inspector on that row', async () => {
    await listOf('open=wf_build')
    await waitFor(() => expect(document.querySelector('tr[data-workflow="wf_build"]')!.getAttribute('aria-current')).toBe('true'))
    expect(document.querySelector('.wfg.has-inspector')).toBeTruthy()
    expect(document.querySelector<HTMLAnchorElement>('a.wfg-open')!.getAttribute('href')).toContain('/workflows/wf_build')
  })

  it('a filter change keeps the opened row', async () => {
    const onView = await listOf('open=wf_build')
    fireEvent.click(within(document.querySelector<HTMLElement>('.wfg-seg')!).getByText('Failed').closest('button, a')!)
    const c = lastCall(onView)
    expect(pushed(c)).toBe(false)
    expect(params(c).get('open')).toBe('wf_build')
    expect(params(c).get('state')).toBe('failed')
  })
})

describe('row 4: on Changes, opening a file pushes and a step chip replaces', () => {
  it('pushes a file change and replaces a chip press', async () => {
    const onView = vi.fn()
    render(<Routed initial="wf=wf_chg&tab=changes" onView={onView} />)
    // The matrix's file rows are links on a routed tab (row 5), a button elsewhere.
    await waitFor(() => expect(document.querySelector('tr[data-file] .chg-mx-file')).toBeTruthy())
    const files = [...document.querySelectorAll<HTMLElement>('tr[data-file] .chg-mx-file')]
    const two = files.find((b) => b.textContent?.includes('two.ts'))!
    fireEvent.click(two)
    const f = lastCall(onView)
    expect(pushed(f)).toBe(true)
    expect(params(f).get('file')).toBe('src/two.ts')
    const chips = [...document.querySelectorAll<HTMLButtonElement>('button.chg-mx-chip')]
    const fix = chips.find((b) => b.textContent === 'fix')!
    fireEvent.click(fix)
    const s = lastCall(onView)
    expect(pushed(s)).toBe(false)
    expect(params(s).get('step')).toBe('fix')
    expect(params(s).get('file')).toBe('src/two.ts')
  })
})

describe('row 7: a tab, state or sort the screen will not take is said once, and the default drawn', () => {
  it('the pure reading names each refused pair and nothing else', () => {
    expect(workflowQueryRefused('tab=bogus&state=nope&sort=bogus&q=x')).toEqual([
      ['tab', 'bogus'],
      ['state', 'nope'],
      ['sort', 'bogus'],
    ])
    expect(workflowQueryRefused('wf=wf_build&tab=table&state=finished&sort=oldest')).toEqual([])
  })

  it('tab=bogus on a page: one notice, and the Graph', async () => {
    await pageOf('wf=wf_build&tab=bogus')
    await waitFor(() => expect(document.querySelector('.wi-main .sg')).toBeTruthy())
    expect(noticesSaying('Ignored tab=bogus')).toHaveLength(1)
  })

  it('state=nope on the list: one notice, and every row', async () => {
    await listOf('state=nope')
    expect(noticesSaying('Ignored state=nope')).toHaveLength(1)
    expect(document.querySelectorAll('.wfg-table tbody tr')).toHaveLength(2)
  })

  it('sort=bogus on the list: one notice, and the default sort', async () => {
    await listOf('sort=bogus')
    expect(noticesSaying('Ignored sort=bogus')).toHaveLength(1)
    expect(document.querySelector('.wfl-foot')!.textContent).toContain('2 of 2 read')
  })
})

describe('row 12: ?older=<n> is the number of older pages read, replaced', () => {
  const older = (id: string, age: number) => workflow(id, 'FAILED', [step('implement', [])], age)
  // Built at runtime: opaque cursors, not credentials.
  const cursor = (n: number) => ['page', String(n)].join('-')

  it('a view with older=2 reads two older pages in turn, and Load 100 older writes older=3 with replace', async () => {
    api.loadWorkflowBoard.mockResolvedValue({ status: 'ok', data: fixture(cursor(1)), fetchedAt: T0 } satisfies Result<WorkflowBoard>)
    api.loadOlderWorkflows.mockImplementation((token: string) => {
      const n = Number(token.split('-')[1])
      return Promise.resolve({ status: 'ok', data: { workflows: [older(`wf_older_${n}`, 90_000 + n * 1000)], next_page_token: cursor(n + 1) }, fetchedAt: T0 } satisfies Result<WorkflowPage>)
    })
    const onView = await listOf('older=2')
    await waitFor(() => expect(document.querySelectorAll('.wfg-table tbody tr')).toHaveLength(4))
    expect(api.loadOlderWorkflows.mock.calls.map((c) => String(c[0]))).toEqual([cursor(1), cursor(2)])
    fireEvent.click(screen.getByRole('button', { name: 'Load 100 older' }))
    const c = lastCall(onView)
    expect(pushed(c)).toBe(false)
    expect(c[0]).toBe('older=3')
    await waitFor(() => expect(api.loadOlderWorkflows).toHaveBeenCalledTimes(3))
  })

  it('stops when no token is left, whatever n says', async () => {
    api.loadWorkflowBoard.mockResolvedValue({ status: 'ok', data: fixture(cursor(1)), fetchedAt: T0 } satisfies Result<WorkflowBoard>)
    api.loadOlderWorkflows.mockResolvedValue({ status: 'ok', data: { workflows: [older('wf_older_1', 91_000)], next_page_token: null }, fetchedAt: T0 })
    await listOf('older=5')
    await waitFor(() => expect(document.querySelectorAll('.wfg-table tbody tr')).toHaveLength(3))
    expect(api.loadOlderWorkflows).toHaveBeenCalledTimes(1)
  })
})
