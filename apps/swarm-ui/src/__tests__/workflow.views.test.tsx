// THE WORKFLOW'S OTHER VIEWS, ITS DATA EDGES, AND ITS SCRUBBERS -- AS BEHAVIOUR.
//
// redesign-v2 §2.3: "the view mode is a property of the pane, not a route. The
// same workflow becomes a DAG, a wall-clock timeline and a table without
// navigating." And viz #1 / #9: an edge that stages a file is a different edge
// from one that only orders two steps, and a file the worker really staged is
// drawn back into the graph it came from.
//
// Every claim below is made against the DOM the real screen produced -- since
// the board form was removed (owner's decision, 2026-10-01), that screen is ONE
// WORKFLOW'S PAGE, `WorkflowsScreen` at `wf=<id>`, with its tab in the address. The api
// module is replaced with fixtures built HERE, because the cases this file is
// about -- one step id repeated across three workflows, a parked step that ran
// once before, an input staged from the submission -- are exactly the ones the
// development fixture does not contain.
//
// FOUR GROUPS, one per item:
//
//  U2  one workflow's page offers Timeline and Table beside the Graph, and each is
//      honest about the three kinds of nothing (not started, not read, not
//      recorded) and about time WAITED versus time RUN.
//  U3  an edge that carries a file is drawn differently from one that does not,
//      and whether the file actually arrived is a third, separate fact.
//  U5  the inspector scrubs to the next attempt of a step and to the same step
//      in the next workflow, from the keyboard as well as the pointer.

import STYLES from '../styles.css?raw'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, waitFor, within } from '@testing-library/react'
import { useState } from 'react'

import type { Result } from '../fetch'
import type { StepUsage, WorkflowBoard, WorkflowUsage } from '../api'
import type { AttemptRow, Task, TaskState, Workflow, WorkflowStep } from '../types'
import { elapsed, whyAgent } from '../types'
import { cascade } from './cssgate'
import { colour, resolveSheet, resolveVars, tokenTables, type RGBA } from './spaceprobe'
import { ownFromBoard } from './workflowsById'

const api = vi.hoisted(() => ({
  loadWorkflowBoard: vi.fn(),
  loadWorkflowUsage: vi.fn(),
  loadAttempts: vi.fn(),
  loadWorkflow: vi.fn(),
}))
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>()
  return { ...real, ...api }
})

const { WorkflowCard, WorkflowsScreen } = await import('../Workflows')
const { parseWorkflowQuery } = await import('../workflowlist')
const { inputsByStep, layoutOf, stepDuration } = await import('../dag')

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

const T0 = Date.parse('2026-09-24T12:00:00.000Z')
const iso = (offsetSeconds: number) => new Date(T0 + offsetSeconds * 1000).toISOString()

function step(step_id: string, depends_on: string[], over: Partial<WorkflowStep> = {}): WorkflowStep {
  return {
    step_id,
    runner_profile: 'claude-code',
    resource_class: 'standard',
    depends_on,
    input_from: {},
    task_id: null,
    ...over,
  }
}

function task(id: string, state: TaskState, over: Partial<Task> = {}): Task {
  return {
    id,
    tenant_id: 'u-owner',
    state,
    runner_profile: 'claude-code',
    resource_class: 'standard',
    provider: 'anthropic',
    priority: 0,
    created_at: iso(-600),
    updated_at: iso(-60),
    started_at: null,
    completed_at: null,
    submitted_by: 'alice@example.com',
    attempt_count: 1,
    max_attempts: 3,
    park_reason: null,
    blocked_by: null,
    workflow_id: null,
    step_id: null,
    depends_on: null,
    cancel_requested: false,
    repository_url: null,
    model: null,
    timeout_seconds: null,
    next_eligible_at: null,
    metadata: null,
    repository_ref: null,
    input: null,
    last_error: null,
    result_summary: null,
    latest_checkpoint: null,
    current_generation: 1,
    current_lease_id: null,
    ...over,
  }
}

function workflow(workflow_id: string, createdSecondsAgo: number, steps: WorkflowStep[]): Workflow {
  return {
    workflow_id,
    state: 'RUNNING',
    tenant_id: 'u-owner',
    stored_state: 'RUNNING',
    state_source: 'derived',
    rollup: {
      state: 'RUNNING',
      complete: true,
      reason: 'steps_hold_capacity',
      counts: { RUNNING: 1 },
      unreadable_steps: [],
      unstarted_steps: [],
      steps_read: steps.length,
    },
    created_at: iso(-createdSecondsAgo),
    updated_at: iso(-60),
    submitted_by: 'alice@example.com',
    priority: 0,
    on_step_failure: 'FAIL_WORKFLOW',
    cancel_requested: false,
    steps,
  }
}

/**
 * THREE WORKFLOWS, AND `plan` IS IN ALL OF THEM. Newest first: `wf_new` (ten
 * minutes old), `wf_mid` (an hour), `wf_old` (two hours). The board's own
 * order is deliberately NOT that order, so a scrubber that walked the board's
 * array instead of the workflows' ages would visit them wrongly.
 */
function board(): { board: WorkflowBoard; usage: WorkflowUsage } {
  const wfOld = workflow('wf_old', 7200, [
    step('plan', [], { task_id: 't_plan_old' }),
    step('build', ['plan'], { task_id: 't_build_old', input_from: { plan: 'plan.md' } }),
  ])
  const wfNew = workflow('wf_new', 600, [
    step('plan', [], { task_id: 't_plan' }),
    // A DATA edge: `build` stages `plan.md` out of `plan`.
    step('build', ['plan'], { task_id: 't_build', input_from: { plan: 'plan.md' } }),
    // An ORDER edge: `scan` waits for `plan` and takes nothing from it.
    step('scan', ['plan'], { task_id: 't_scan' }),
    // No task: the workflow has not reached it.
    step('ship', ['build', 'scan'], { runner_profile: 'generic' }),
  ])
  const wfMid = workflow('wf_mid', 3600, [
    step('plan', [], { task_id: 't_plan_mid' }),
    // A task id the task read did not return: state unread.
    step('lost', ['plan'], { task_id: 't_lost' }),
  ])

  const tasks: Task[] = [
    task('t_plan', 'SUCCEEDED', { started_at: iso(-590), completed_at: iso(-500), attempt_count: 3 }),
    // Running: started 400s ago, still going.
    task('t_build', 'RUNNING', { started_at: iso(-400) }),
    // PARKED AFTER AN EARLIER ATTEMPT RAN. `started_at` is overwritten per
    // attempt (control.py:410-413) and survives the park, so a naive reading of
    // it says "running for 7m 30s" about a step that is holding nothing.
    task('t_scan', 'PARKED', {
      started_at: iso(-450),
      attempt_count: 2,
      park_reason: 'QUOTA_EXHAUSTED',
      updated_at: iso(-100),
    }),
    // Terminal with no completion time: when it ended was never written.
    task('t_plan_mid', 'FAILED', { created_at: iso(-3600), started_at: iso(-3500) }),
    task('t_plan_old', 'SUCCEEDED', {
      created_at: iso(-7200),
      started_at: iso(-7190),
      completed_at: iso(-7000),
    }),
    task('t_build_old', 'SUCCEEDED', {
      created_at: iso(-7200),
      started_at: iso(-6990),
      completed_at: iso(-6800),
      result_summary: {
        staged_inputs: [
          { task_id: 't_plan_old', filename: 'plan.md', path: 'plan.md', bytes: 2048 },
          // NO task_id. viz #9: this came from the submission, not from nowhere.
          { filename: 'brief.txt', path: 'brief.txt', bytes: 10 },
        ],
      },
    }),
  ]
  const taskById = new Map(tasks.map((t) => [t.id, t]))

  const usageOf = (costUsd: number | null, attempts = 1): StepUsage => ({
    attempts,
    attemptsWithCost: costUsd === null ? 0 : attempts,
    attemptsWithTokens: 0,
    checkpoints: 0,
    costUsd,
    inputTokens: null,
    outputTokens: null,
    cacheReadTokens: null,
    cacheCreationTokens: null,
  })
  const usage: WorkflowUsage = {
    byTaskId: new Map([
      ['t_plan', usageOf(0.5, 3)],
      ['t_build', usageOf(0.1)],
      ['t_scan', usageOf(null)],
      ['t_plan_mid', usageOf(null)],
      ['t_plan_old', usageOf(null)],
      ['t_build_old', usageOf(0.2)],
    ]),
    notSampled: new Set(),
    failed: new Map(),
    sampleLimit: 12,
    tasksRequested: 7,
  }

  return {
    board: { workflows: [wfOld, wfNew, wfMid], taskById, statesDetail: null },
    usage,
  }
}

function attempt(n: number, over: Partial<AttemptRow> = {}): AttemptRow {
  return {
    attempt_id: `att_${n}`,
    task_id: 't_plan',
    tenant_id: 'u-owner',
    generation: n,
    lease_id: `lease_${n}`,
    backend: 'cloud-run',
    execution_name: null,
    created_at: iso(-600 + n * 5),
    started_at: iso(-598 + n * 5),
    completed_at: iso(-596 + n * 5),
    exit_code: 0,
    error: null,
    peak_rss_bytes: null,
    peak_disk_bytes: null,
    oom_near_miss: false,
    checkpoints: [],
    input_tokens: null,
    output_tokens: null,
    cache_read_input_tokens: null,
    cache_creation_input_tokens: null,
    cost_usd: null,
    ...over,
  }
}

/** `t_plan`'s three attempts, NEWEST FIRST -- the order the route serves them. */
const PLAN_ATTEMPTS: AttemptRow[] = [
  attempt(3, { exit_code: 0, cost_usd: 0.3 }),
  attempt(2, { exit_code: 137, cost_usd: 0.2, error: 'killed: out of memory\nat step 4' }),
  attempt(1, { exit_code: 1, error: 'lease lost' }),
]

// The step inspector is the docked inspector now, a sibling of the page's own
// pane, which starts folded below 1366px (jsdom's default innerWidth is
// 1024): widen the page so picking a step actually shows it.
const realWidth = window.innerWidth

beforeEach(() => {
  vi.spyOn(Date, 'now').mockReturnValue(T0)
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: 1440 })
  const { board: b, usage } = board()
  api.loadWorkflowBoard.mockResolvedValue({ status: 'ok', data: b, fetchedAt: T0 } satisfies Result<WorkflowBoard>)
  // The page reads its own workflow first (live QA CH-21), as the API serves it.
  api.loadWorkflow.mockImplementation(ownFromBoard(api.loadWorkflowBoard))
  api.loadWorkflowUsage.mockResolvedValue({ status: 'ok', data: usage, fetchedAt: T0 } satisfies Result<WorkflowUsage>)
  api.loadAttempts.mockImplementation(async (taskId: string) =>
    taskId === 't_plan'
      ? { status: 'ok', data: { attempts: PLAN_ATTEMPTS }, fetchedAt: T0 }
      : { status: 'empty', fetchedAt: T0 },
  )
})

afterEach(() => {
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: realWidth })
})

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/**
 * THE ADDRESS, AS THE ROUTER HOLDS IT. One workflow's page writes its tab and
 * a same-step scrub's target workflow here (`onView`), so every case below
 * reads where the reader IS from it -- and `visited` is every page the reader
 * was taken to, which is how "the scrubber never visits wf_new" is asserted.
 */
let address = ''
let visited: string[] = []

function Routed({ initial }: { initial: string }) {
  const [view, setView] = useState(initial)
  address = view
  return (
    <WorkflowsScreen
      view={view}
      onView={(v) => {
        // A move to another workflow's page is a visit; a step picked on the
        // same page (`pick=`, issue 523) is not.
        const wf = parseWorkflowQuery(v).wf
        if (wf !== null && wf !== parseWorkflowQuery(view).wf) visited.push(wf)
        setView(v)
      }}
    />
  )
}

/**
 * Open one workflow's page in a tab, and wait for its card and for the attempt
 * read the page starts once the board has landed (the table's cost column
 * sorts on it). Any page already open is unmounted first.
 */
async function openPage(id: string, tab: 'graph' | 'timeline' | 'table' = 'graph'): Promise<HTMLElement> {
  cleanup()
  visited = [id]
  api.loadWorkflowUsage.mockClear()
  render(<Routed initial={tab === 'graph' ? `wf=${id}` : `wf=${id}&tab=${tab}`} />)
  const c = await waitFor(() => cardOf(id))
  await waitFor(() => expect(api.loadWorkflowUsage).toHaveBeenCalled())
  return c
}

/**
 * The page's own frame, asserting the page is `id`'s: its address and its
 * heading. Not `.wf-card` any more -- the Graph Work redesign draws the
 * Graph, Table and Timeline straight into the left pane (`.wfp.wfp-main`,
 * `Board`), with no card wrapping them.
 */
function cardOf(id: string): HTMLElement {
  expect(parseWorkflowQuery(address).wf, `the page open is not ${id}'s`).toBe(id)
  expect(document.querySelector('.head h1')?.textContent, `the page is not headed ${id}`).toBe(id)
  const cards = document.querySelectorAll<HTMLElement>('.wfp.wfp-main')
  expect(cards, `no card for ${id}`).toHaveLength(1)
  return cards[0]!
}

/** The card's own view control: Graph, Timeline, Table. */
/**
 * Press one of the page's view tabs. They are the underline tabs under the
 * title (`nav.wf-tabs`, archived issue 503) -- outside the card -- so `_card` only names the
 * page the caller is on. The Table tab carries its step count after the word.
 */
function chooseTab(_card: HTMLElement, label: string): void {
  // The canonical underline tabs (components.html A): links, one per view, in a tablist (QA2-FIX-20, runs2-13).
  const bar = document.querySelector<HTMLElement>('[role="tablist"][aria-label="Views of this workflow"]')
  expect(bar, 'the page has no view tabs').toBeTruthy()
  const tab = [...bar!.querySelectorAll<HTMLAnchorElement>('a')].find((b) => b.firstChild?.textContent === label)
  expect(tab, `no ${label} tab`).toBeTruthy()
  fireEvent.click(tab!)
}

function track(card: HTMLElement, stepId: string): HTMLElement {
  const t = card.querySelector<HTMLElement>(`.wf-tl-track[data-step="${stepId}"]`)
  expect(t, `no timeline track for ${stepId}`).toBeTruthy()
  return t!
}

const pct = (el: HTMLElement, prop: 'left' | 'width') => parseFloat(el.style[prop])

function rowOrder(card: HTMLElement): string[] {
  return [...card.querySelectorAll<HTMLElement>('.wf-table tbody tr')].map(
    (tr) => tr.getAttribute('data-step') ?? '',
  )
}

function cell(card: HTMLElement, stepId: string, col: string): HTMLElement {
  const td = card.querySelector<HTMLElement>(`.wf-table tr[data-step="${stepId}"] td[data-col="${col}"]`)
  expect(td, `no ${col} cell for ${stepId}`).toBeTruthy()
  return td!
}

/**
 * A step's files: the Inputs column is a count, and its files open in the row
 * under the step (walkthrough A, 2026-10-03). Opens it and returns that row;
 * a step that reads nothing has no control, and its cell is returned.
 */
function inputsOf(card: HTMLElement, stepId: string): HTMLElement {
  const td = cell(card, stepId, 'inputs')
  const toggle = td.querySelector<HTMLButtonElement>('button[aria-expanded]')
  if (toggle === null) return td
  if (toggle.getAttribute('aria-expanded') !== 'true') fireEvent.click(toggle)
  const row = td.closest('tr')!.nextElementSibling as HTMLElement | null
  expect(row?.classList.contains('wf-xrow'), `${stepId}'s files did not open under it`).toBe(true)
  return row!
}

function sortBy(card: HTMLElement, col: string): HTMLElement {
  const th = card.querySelector<HTMLElement>(`.wf-table th[data-col="${col}"]`)
  expect(th, `no ${col} column head`).toBeTruthy()
  const b = th!.querySelector('button')
  expect(b, `the ${col} column head is not a control`).toBeTruthy()
  fireEvent.click(b!)
  return th!
}

// ---------------------------------------------------------------------------
// U2 -- Timeline and Table, beside the Graph, on one workflow's page
// ---------------------------------------------------------------------------

describe('U2: the view modes', () => {
  // THE BOARD'S Rows / Graph / Timeline / Table CONTROL IS GONE with the board
  // form (owner's decision, 2026-10-01): a view is a property of one
  // workflow's page, held in its address. What these cases guard -- the three
  // views exist, each draws only itself, and the table is in dependency order
  // -- is asserted on the page.
  it('offers Table and Timeline beside the Graph, as the page tabs, and no board-wide control', async () => {
    const c = await openPage('wf_new')
    // The page's views are its underline tabs under the title (workflows.html B, archived issue 503).
    const seg = document.querySelector('[role="tablist"][aria-label="Views of this workflow"]')
    expect(seg, 'the page has no view tabs').toBeTruthy()
    const buttons = [...seg!.querySelectorAll<HTMLAnchorElement>('a')]
    expect(buttons.map((b) => b.firstChild?.textContent)).toEqual(['Graph', 'Table', 'Steps over time', 'Changes'])
    expect(c.querySelector('.wf-viewbar .c-seg'), 'the boxed control is still in the card').toBeNull()
    // The Graph is what the page lands on: the stage grid now, not the canvas.
    expect(c.querySelector('.sg')).toBeTruthy()
    expect(document.querySelector('.wf-chrome .c-seg'), 'a board-wide mode control is still drawn').toBeNull()
  })

  it('opens a workflow as a timeline, and draws no canvas', async () => {
    for (const id of ['wf_new', 'wf_mid', 'wf_old']) {
      const c = await openPage(id, 'timeline')
      expect(c.querySelector('.wf-timeline'), `${id} is not drawn as a timeline`).toBeTruthy()
      expect(c.querySelector('.wf-canvas')).toBeNull()
      expect(c.querySelector('.wf-table')).toBeNull()
    }
  })

  it('opens a workflow as a table, one row per step, in dependency order', async () => {
    expect(rowOrder(await openPage('wf_new', 'table'))).toEqual(['plan', 'build', 'scan', 'ship'])
    expect(rowOrder(await openPage('wf_mid', 'table'))).toEqual(['plan', 'lost'])
    expect(document.querySelector('.wf-canvas')).toBeNull()
  })

  it('switches the page between views through its address', async () => {
    const c = await openPage('wf_new')
    chooseTab(c, 'Table')
    expect(parseWorkflowQuery(address).tab).toBe('table')
    expect(cardOf('wf_new').querySelector('.wf-table')).toBeTruthy()
    expect(cardOf('wf_new').querySelector('.sg')).toBeNull()
    chooseTab(cardOf('wf_new'), 'Graph')
    expect(parseWorkflowQuery(address).tab).toBe('graph')
    expect(cardOf('wf_new').querySelector('.sg')).toBeTruthy()
  })

  describe('the timeline', () => {
    it('draws time WAITED apart from time RUN, and the run starts where the wait ends', async () => {
      await openPage('wf_new', 'timeline')
      const t = track(cardOf('wf_new'), 'plan')
      const waited = t.querySelector<HTMLElement>('.wf-tl-span.is-waited')
      const ran = t.querySelector<HTMLElement>('.wf-tl-span.is-ran')
      expect(waited, 'plan has no waited span').toBeTruthy()
      expect(ran, 'plan has no ran span').toBeTruthy()
      expect(pct(waited!, 'left')).toBeCloseTo(0, 3)
      // 10s of a 600s axis, then 90s.
      expect(pct(waited!, 'width')).toBeCloseTo((10 / 600) * 100, 2)
      expect(pct(ran!, 'left')).toBeCloseTo(pct(waited!, 'left') + pct(waited!, 'width'), 2)
      expect(pct(ran!, 'width')).toBeCloseTo((90 / 600) * 100, 2)
      expect(t.getAttribute('role')).toBe('img')
      expect(t.getAttribute('aria-label')).toMatch(/waited/)
      // It retried: three attempts, and the wait is to the LATEST start.
      expect(t.getAttribute('aria-label')).toMatch(/3 attempts/)
    })

    it('draws a running step as open-ended, reaching now, and never with an end', async () => {
      await openPage('wf_new', 'timeline')
      const t = track(cardOf('wf_new'), 'build')
      const running = t.querySelector<HTMLElement>('.wf-tl-span.is-running')
      expect(running, 'build has no running span').toBeTruthy()
      expect(running!.classList.contains('is-open')).toBe(true)
      expect(pct(running!, 'left') + pct(running!, 'width')).toBeCloseTo(100, 2)
      expect(t.querySelector('.wf-tl-span.is-ran')).toBeNull()
    })

    it('never draws a parked step as running, although it has a start time', async () => {
      await openPage('wf_new', 'timeline')
      const t = track(cardOf('wf_new'), 'scan')
      // Its parent `plan` finished 100s after `scan` was submitted, so the
      // wait is split there (archived issue 107): on the parent, then waiting, still open.
      const spans = t.querySelectorAll<HTMLElement>('.wf-tl-span')
      expect(spans).toHaveLength(2)
      expect(spans[0]!.classList.contains('is-parents')).toBe(true)
      expect(spans[1]!.classList.contains('is-waiting')).toBe(true)
      expect(spans[1]!.classList.contains('is-open')).toBe(true)
      expect(t.querySelector('.is-running, .is-ran')).toBeNull()
      expect(t.getAttribute('aria-label')).toMatch(/2 attempts/)
    })

    it('draws the three kinds of nothing as three different words, and no bar for any of them', async () => {
      await openPage('wf_new', 'timeline')
      const unstarted = track(cardOf('wf_new'), 'ship')
      expect(unstarted.querySelector('.wf-tl-span')).toBeNull()
      expect(unstarted.textContent).toContain('not started')

      await openPage('wf_mid', 'timeline')
      const unread = track(cardOf('wf_mid'), 'lost')
      expect(unread.querySelector('.wf-tl-span')).toBeNull()
      expect(unread.textContent).toContain('not joined')

      // FAILED with no completion time: it ran, it ended, nobody wrote when. A
      // bar reaching "now" would say it is still going; a bar of any length
      // would invent an end. The wait up to its start is real and is drawn.
      const unrecorded = track(cardOf('wf_mid'), 'plan')
      expect(unrecorded.querySelector('.wf-tl-span.is-ran, .wf-tl-span.is-running')).toBeNull()
      expect(unrecorded.textContent).toContain('end not recorded')
    })

    it('puts a time axis over the bars, starting at zero', async () => {
      await openPage('wf_new', 'timeline')
      const ticks = cardOf('wf_new').querySelectorAll('.wf-tl-tick')
      expect(ticks.length).toBeGreaterThan(1)
      expect(ticks[0]!.textContent).toBe('0')
    })
  })

  describe('the table', () => {
    it('sorts by cost, and an unmeasured cost is LAST whichever way it is sorted', async () => {
      await openPage('wf_new', 'table')
      const c = cardOf('wf_new')
      await waitFor(() => expect(cell(c, 'plan', 'cost').textContent).toContain('$0.50'))
      expect(cell(c, 'scan', 'cost').textContent).toBe('not reported')
      expect(cell(c, 'ship', 'cost').textContent).toBe('not started')

      const th = sortBy(c, 'cost')
      expect(th.getAttribute('aria-sort')).toBe('ascending')
      expect(rowOrder(c)).toEqual(['build', 'plan', 'scan', 'ship'])

      sortBy(c, 'cost')
      expect(th.getAttribute('aria-sort')).toBe('descending')
      // An absence is not a small number and it is not a large one.
      expect(rowOrder(c)).toEqual(['plan', 'build', 'scan', 'ship'])
    })

    it('sorts by time run, and a parked step is between attempts, not "so far"', async () => {
      await openPage('wf_new', 'table')
      const c = cardOf('wf_new')
      expect(cell(c, 'scan', 'ran').textContent).toBe('between attempts')
      expect(cell(c, 'scan', 'ran').textContent).not.toMatch(/so far/)
      sortBy(c, 'ran')
      expect(rowOrder(c)).toEqual(['plan', 'build', 'scan', 'ship'])
      sortBy(c, 'ran')
      expect(rowOrder(c)).toEqual(['build', 'plan', 'scan', 'ship'])
    })

    it('sorts by attempts and by state', async () => {
      await openPage('wf_new', 'table')
      const c = cardOf('wf_new')
      expect(cell(c, 'plan', 'attempts').textContent).toBe('3 of 3')
      expect(cell(c, 'ship', 'attempts').textContent).toBe('not started')
      sortBy(c, 'attempts')
      expect(rowOrder(c)).toEqual(['build', 'scan', 'plan', 'ship'])
      sortBy(c, 'state')
      // Running, then waiting, then succeeded; the step with no task last.
      expect(rowOrder(c)).toEqual(['build', 'scan', 'plan', 'ship'])
    })
  })
})

// ---------------------------------------------------------------------------
// One step, one story: the node, the timeline, the table and the inspector
// ---------------------------------------------------------------------------
//
// Four places draw a step's time, and each of these cases was a place where one
// of them said something the others did not. The worker code behind each:
//
//   * `control.park()` transitions to PARKED and releases the lease; it never
//     calls `record_attempt_end`, so a parked attempt keeps completed_at and
//     exit_code null for good. Its missing end is NOT "still going".
//   * `scheduler.store.create_attempt` writes the attempt at dispatch with
//     started_at null; the worker fills it in `record_attempt_start`. So a
//     LEASED or DISPATCHED task's newest attempt has no start because it has
//     not started YET -- not because it was fenced, parked or failed.
//   * a task cancelled while it was queued gets a completed_at and never a
//     started_at. Nothing in that span was time run.

function oneStepCard(
  t: Task,
  attempts: AttemptRow[],
  view: 'graph' | 'timeline' | 'table' = 'table',
  extra: { steps?: WorkflowStep[]; tasks?: Task[] } = {},
) {
  const w = workflow('wf_one', 900, [...(extra.steps ?? []), step('work', [], { task_id: t.id })])
  const tasks = new Map<string, Task>([[t.id, t], ...(extra.tasks ?? []).map((x) => [x.id, x] as [string, Task])])
  const load = async (): Promise<Result<{ attempts: AttemptRow[] }>> =>
    attempts.length === 0
      ? { status: 'empty', fetchedAt: T0 }
      : { status: 'ok', data: { attempts }, fetchedAt: T0 }
  return render(
    <WorkflowCard
      workflow={w}
      taskById={tasks}
      usage={{ kind: 'ready', usage: null }}
      openStages={{}}
      onToggleStage={() => {}}
      view={view}
      loadAttempts={load}
      reload={() => {}}
    />,
  )
}

async function inspectWork(t: Task, attempts: AttemptRow[]): Promise<HTMLElement> {
  const { container } = oneStepCard(t, attempts)
  pick(container as HTMLElement, 'work')
  const i = inspector(container as HTMLElement)
  await within(i).findByText(`attempt ${attempts.length} of ${attempts.length} made`)
  return i
}

describe('U2: a step reads the same in every view', () => {
  it('does not call a parked attempt running in the inspector, where the node and the timeline say waiting', async () => {
    // PARKED on QUOTA_EXHAUSTED two hours into its run. The node says
    // `between attempts`, the timeline draws it waiting; the inspector said
    // `2h 0m so far` (a measured, ticking cell) and `still running`.
    const parked = task('t_park', 'PARKED', {
      created_at: iso(-9000),
      started_at: iso(-7200),
      park_reason: 'QUOTA_EXHAUSTED',
      updated_at: iso(-60),
    })
    const i = await inspectWork(parked, [
      attempt(1, { task_id: 't_park', created_at: iso(-7300), started_at: iso(-7200), completed_at: null, exit_code: null }),
    ])
    const took = fact(i, 'took')
    const exit = fact(i, 'exit code')
    expect(took, 'a parked attempt is timed as if it were still running').not.toMatch(/so far/)
    expect(exit, 'a parked attempt is called running').not.toBe('still running')
    expect(took).toMatch(/end not written/)
    // And its figure is an absence, not a measurement.
    const tookLi = [...i.querySelectorAll('.ctl-fact')].find((el) => el.querySelector('b')?.textContent === 'took')!
    expect(tookLi.classList.contains('is-absent')).toBe(true)
  })

  it('says a dispatched attempt has not started YET, not that it never started', async () => {
    // A GKE cold start: DISPATCHED, and the attempt the scheduler wrote at
    // dispatch carries started_at null until the container records it.
    const dispatched = task('t_disp', 'DISPATCHED', { created_at: iso(-120) })
    const i = await inspectWork(dispatched, [
      attempt(1, { task_id: 't_disp', created_at: iso(-60), started_at: null, completed_at: null, exit_code: null }),
    ])
    expect(fact(i, 'took')).toBe('not started yet')
    expect(fact(i, 'exit code'), 'an attempt that has not started is called running').not.toBe('still running')
    expect(i.textContent).not.toMatch(/never started/)
  })

  it('still times a running attempt, and only that one, as "so far"', async () => {
    const running = task('t_run', 'RUNNING', { created_at: iso(-600), started_at: iso(-300), attempt_count: 2 })
    const i = await inspectWork(running, [
      attempt(1, { task_id: 't_run', created_at: iso(-590), started_at: iso(-580), completed_at: null, exit_code: null }),
      attempt(2, { task_id: 't_run', created_at: iso(-310), started_at: iso(-300), completed_at: null, exit_code: null }),
    ])
    expect(fact(i, 'took')).toBe('5m 0s so far')
    expect(fact(i, 'exit code')).toBe('still running')
    // The EARLIER attempt of the same running task stopped without an end: it
    // is over, whatever the task is doing now.
    fireEvent.click(within(i).getByRole('button', { name: 'Previous attempt' }))
    expect(fact(i, 'took')).not.toMatch(/so far/)
    expect(fact(i, 'exit code')).not.toBe('still running')
  })

  it('says a step cancelled before it started never started, in the graph, the timeline and the table alike', () => {
    // Cancelled while queued: a completed_at, no started_at. The node said
    // `ran 3m 0s`; the table said `not started`; the timeline drew no run.
    const plan = task('t_first', 'SUCCEEDED', { created_at: iso(-600), started_at: iso(-590), completed_at: iso(-500) })
    const dropped = task('t_drop', 'CANCELLED', { created_at: iso(-480), completed_at: iso(-300) })
    const { container } = oneStepCard(dropped, [], 'graph', {
      steps: [step('first', [], { task_id: 't_first' })],
      tasks: [plan],
    })
    const root = container as HTMLElement
    // EVERYTHING THE NODE SAYS ABOUT ITS TIME, wherever the tier puts it: the
    // duration line where it is drawn, and the `ran` figure at the Figures tier
    // -- which is where this two-step card lands, and where the line is not
    // drawn for a step that never started because the figure already says so.
    const workNode = nodeNamed(root, 'work')
    const said = [
      ...workNode.querySelectorAll('.node-dur'),
      ...[...workNode.querySelectorAll('.node-num')]
        .filter((n) => n.querySelector('dt')?.textContent === 'ran')
        .map((n) => n.querySelector('dd')!),
    ].map((e) => e.textContent ?? '')
    expect(said.length, 'the node says nothing about its time').toBeGreaterThan(0)
    expect(said.filter((t) => /^ran\b|^\d/.test(t)), 'the node claims run time nothing recorded').toEqual([])
    expect(said).toContain('never started')

    const seg = root.querySelector('.wf-viewbar .c-seg') as HTMLElement
    fireEvent.click(within(seg).getByText('Timeline'))
    const t = track(root, 'work')
    expect(t.querySelector('.wf-tl-span.is-ran, .wf-tl-span.is-running')).toBeNull()
    expect(t.textContent).toContain('never started')

    fireEvent.click(within(seg).getByText('Table'))
    expect(cell(root, 'work', 'ran').textContent).toBe('never started')
  })
})

// ---------------------------------------------------------------------------
// The node's own duration line agrees with the timeline
// ---------------------------------------------------------------------------

describe('a step waiting for its next attempt', () => {
  it('is waiting on the node too, not "running" off a start time that belongs to an attempt that is over', () => {
    // LEASED for attempt 2: `started_at` is attempt 1's, and it survived the
    // reclaim. The node's line read `running 7m 30s` about a step holding
    // nothing -- the same misreading the timeline refuses.
    const retry = task('t_retry', 'LEASED', { started_at: iso(-450), attempt_count: 2 })
    const d = stepDuration({ kind: 'state', state: 'LEASED', task: retry }, T0)
    expect(d.text).not.toMatch(/running/)
    // A step that really is running still says so.
    const live = task('t_live', 'RUNNING', { started_at: iso(-60) })
    expect(stepDuration({ kind: 'state', state: 'RUNNING', task: live }, T0).text).toBe('running 1m 0s')
  })

  // RE-POINTED (archived pull request 145's rule for `elapsed()`, the 2026-09-25 consistency sweep).
  // This asserted `waiting 10m 0s`: the step's age from submission, under the
  // word for a wait. But the age includes the earlier attempt's run -- here 7m
  // 30s of the 10m -- and the task document records no time for the state the
  // step is in now, so there is no figure to give. `elapsed()` settled this for
  // the Agents list: between attempts the text is the state word, no figure,
  // not ticking. The node says what the list says about the same task.
  //
  // MUTATION: time the step from `created_at` again (under `waiting` or its
  // state word), or give the arm a `seconds` a renderer could print.
  it.each(['READY', 'LEASED', 'DISPATCHED'] as const)(
    'gives a %s step between attempts no figure, in the words elapsed() uses for the same task',
    (state) => {
      const retry = task('t_retry', state, { created_at: iso(-600), started_at: iso(-450), attempt_count: 2 })
      const d = stepDuration({ kind: 'state', state, task: retry }, T0)
      expect(d.text, 'the age, which includes the earlier run, presented as a wait').not.toMatch(/^waiting\b/)
      expect(d.text, 'a figure for a span the task document does not hold').not.toMatch(/\d/)
      expect('seconds' in d, 'the arm carries a number a renderer could print').toBe(false)
      const listed = elapsed(retry, T0)
      expect(listed.phase).toBe('waiting')
      expect(d.text, 'the node and the Agents list word the same task differently').toBe(listed.text)
    },
  )
})

// ---------------------------------------------------------------------------
// U3 -- data edges, and the files that actually arrived
// ---------------------------------------------------------------------------

function edgeCard(): { w: Workflow; tasks: Map<string, Task> } {
  const w = workflow('wf_edges', 600, [
    step('plan', [], { task_id: 'tp' }),
    step('build', ['plan'], { task_id: 'tb', input_from: { plan: 'plan.md' } }),
    step('scan', ['plan'], { task_id: 'ts' }),
    step('check', ['build'], { task_id: 'tc', input_from: { build: 'patch.diff' } }),
  ])
  const tasks = new Map<string, Task>([
    ['tp', task('tp', 'SUCCEEDED', { started_at: iso(-590), completed_at: iso(-500) })],
    [
      'tb',
      task('tb', 'SUCCEEDED', {
        started_at: iso(-490),
        completed_at: iso(-300),
        result_summary: {
          staged_inputs: [{ task_id: 'tp', filename: 'plan.md', path: 'plan.md', bytes: 2048 }],
        },
      }),
    ],
    ['ts', task('ts', 'SUCCEEDED', { started_at: iso(-490), completed_at: iso(-400) })],
    // Running: it staged `patch.diff` when it started, and result_summary is
    // written at FINISH, so the staging is not reported yet. Not "not staged".
    ['tc', task('tc', 'RUNNING', { started_at: iso(-200) })],
  ])
  return { w, tasks }
}

function Card({ w, tasks }: { w: Workflow; tasks: Map<string, Task> }) {
  const [stages, setStages] = useState<Record<string, boolean>>({})
  return (
    <WorkflowCard
      workflow={w}
      taskById={tasks}
      usage={{ kind: 'ready', usage: null }}
      openStages={stages}
      onToggleStage={(key, was) => setStages((s) => ({ ...s, [key]: !was }))}
      reload={() => {}}
    />
  )
}

function nodeNamed(root: ParentNode, name: string): HTMLElement {
  const n = [...root.querySelectorAll<HTMLElement>('.node')].find((el) =>
    el.querySelector('.node-id')?.textContent?.startsWith(name),
  )
  expect(n, `no node named ${name}`).toBeTruthy()
  return n!
}

describe('U3: an edge that carries a file', () => {
  it('draws input_from apart from depends_on, one mark per pair either way', () => {
    const { w, tasks } = edgeCard()
    const { container } = render(<Card w={w} tasks={tasks} />)
    // THE MARKS ARE THE GROUPS THAT NAME THEIR PAIR. The halo under each edge
    // is painted in a layer of its own, beneath every stroke, and its group
    // carries the kind class so the sheet can widen a data edge's clearance --
    // but it names no pair, because it is clearance and not a mark.
    const links = container.querySelectorAll('.wf-link[data-edge]')
    expect(links).toHaveLength(3)
    // One path per pair is unchanged: a data edge is a KIND of edge, not a
    // second edge drawn on top of the first.
    // On the canvas; the key's samples (archived issue 108) are drawn with the same class.
    expect(container.querySelectorAll('.wf-edges .wf-edge')).toHaveLength(3)
    for (const l of links) expect(l.querySelectorAll('.wf-edge')).toHaveLength(1)
    expect(container.querySelectorAll('.wf-link.is-order[data-edge]')).toHaveLength(1)
    expect(container.querySelectorAll('.wf-link.is-staged[data-edge]')).toHaveLength(1)
    expect(container.querySelectorAll('.wf-link.is-declared[data-edge]')).toHaveLength(1)
    expect(container.querySelector('.wf-link.is-order[data-edge]')!.getAttribute('data-edge')).toBe('plan->scan')
    expect(container.querySelector('.wf-link.is-staged[data-edge]')!.getAttribute('data-edge')).toBe('plan->build')
    expect(container.querySelector('.wf-link.is-declared[data-edge]')!.getAttribute('data-edge')).toBe('build->check')
  })

  it('names the file on the dependency line, and marks whether it arrived', () => {
    const { w, tasks } = edgeCard()
    const { container } = render(<Card w={w} tasks={tasks} />)
    const build = nodeNamed(container, 'build')
    expect(build.querySelector('.node-dep')!.textContent).toBe('↑ plan (plan.md)')
    expect(build.querySelector('.node-dep-file.is-staged')).toBeTruthy()
    const check = nodeNamed(container, 'check')
    expect(check.querySelector('.node-dep-file.is-declared')).toBeTruthy()
    // The title says which kind of not-yet it is.
    expect(check.querySelector('.node-dep-file')!.getAttribute('title')).toMatch(/finish/)
    const scan = nodeNamed(container, 'scan')
    expect(scan.querySelector('.node-dep')!.textContent).toBe('↑ plan')
    expect(scan.querySelector('.node-dep-file')).toBeNull()
  })

  it('makes the node tall enough for the longer dependency line it now prints', () => {
    // Two roots. A linear chain's nodes were once widened to the column (QA
    // G3-27), which this shape kept out of; VQ-014 dropped that widening, so
    // a chain now wraps the same way (qa.g3.workflow.test.tsx, VQ-014).
    const plain = layoutOf([step('a', []), step('c', []), step('b', ['a'])])
    const withFile = layoutOf([
      step('a', []),
      step('c', []),
      step('b', ['a'], { input_from: { a: 'a-very-long-artifact-name-that-wraps.md' } }),
    ])
    const hOf = (l: typeof plain) => l.nodes.find((n) => n.step.step_id === 'b')!.h
    expect(hOf(withFile)).toBeGreaterThan(hOf(plain))
  })

  it('lists staged files in the table, with their size, and one from the submission as such', async () => {
    const old = await openPage('wf_old', 'table')
    expect(cell(old, 'build', 'inputs').textContent).toBe('2 files')
    const inputs = inputsOf(old, 'build')
    expect(inputs.textContent).toContain('plan.md')
    expect(inputs.textContent).toContain('2 KiB')
    expect(inputs.textContent).toContain('brief.txt')
    expect(inputs.textContent).toContain('submission')
    // A declared input on a step still running is not "not staged".
    await openPage('wf_new', 'table')
    const fresh = inputsOf(cardOf('wf_new'), 'build')
    expect(fresh.textContent).toContain('plan.md')
    expect(fresh.textContent).toContain('reported at finish')
    // A step that declares nothing says so; it is not an absence. 'prompt',
    // the input it does read, since QA1-FIX-29 (overview-agents-72).
    expect(cell(cardOf('wf_new'), 'scan', 'inputs').textContent).toBe('prompt')
  })

  it('does not call a file "not reported" when the report holds an entry it could not read', () => {
    // `build` declared `plan.md` from `plan`, and its result's only staged
    // entry has no filename -- counted as malformed. That entry may BE plan.md.
    // The table said `1 unreadable`; the graph said "its result lists no such
    // file", which the result does not say.
    const w = workflow('wf_bad', 600, [
      step('plan', [], { task_id: 'tp' }),
      step('build', ['plan'], { task_id: 'tb', input_from: { plan: 'plan.md' } }),
    ])
    const tasks = new Map<string, Task>([
      ['tp', task('tp', 'SUCCEEDED', { started_at: iso(-590), completed_at: iso(-500) })],
      [
        'tb',
        task('tb', 'SUCCEEDED', {
          started_at: iso(-490),
          completed_at: iso(-300),
          result_summary: { staged_inputs: [{ task_id: 'tp', path: 'plan.md', bytes: 2048 }] },
        }),
      ],
    ])
    const { container } = render(<Card w={w} tasks={tasks} />)
    const file = nodeNamed(container, 'build').querySelector<HTMLElement>('.node-dep-file')!
    expect(file.getAttribute('title'), 'the graph says the result lists no such file').not.toMatch(/lists no such file/)
    expect(file.getAttribute('title')).toMatch(/could not read/)
    // And the count reaches the card in every view, not only the table cell.
    const mark = container.querySelector<HTMLElement>('.wf-viewbar .wf-unreadable')
    expect(mark, 'the unreadable entry is counted only in the table').toBeTruthy()
    expect(mark!.textContent).toBe('1 input unreadable')
    expect(mark!.getAttribute('aria-label')).toMatch(/build/)
  })

  it('draws a collapsed stage’s edge as the weakest of the edges it stands for, whichever child is drawn last', () => {
    // Every edge into a COLLAPSED stage attaches to the band's centre, so all
    // thirteen share one path, and each group's halo paints over the ones
    // before it. The band edge used to show the LAST child's kind as the
    // whole stage's. Four orders of the same thirteen children:
    type Kid = 'running' | 'staged' | 'order'
    const fan = (kids: Kid[]) => {
      const steps: WorkflowStep[] = [step('plan', [], { task_id: 'tp' })]
      const tasks = new Map<string, Task>([
        ['tp', task('tp', 'SUCCEEDED', { started_at: iso(-590), completed_at: iso(-500) })],
      ])
      kids.forEach((k, n) => {
        const id = `impl-${n + 1}`
        steps.push(step(id, ['plan'], { task_id: `t_${id}`, input_from: k === 'order' ? {} : { plan: 'plan.md' } }))
        tasks.set(
          `t_${id}`,
          k === 'running'
            ? task(`t_${id}`, 'RUNNING', { started_at: iso(-400) })
            : task(`t_${id}`, 'SUCCEEDED', {
                started_at: iso(-400),
                completed_at: iso(-100),
                result_summary:
                  k === 'staged'
                    ? { staged_inputs: [{ task_id: 'tp', filename: 'plan.md', path: 'plan.md', bytes: 10 }] }
                    : {},
              }),
        )
      })
      steps.push(step('report', kids.map((_, n) => `impl-${n + 1}`)))
      return { w: workflow('wf_fan', 600, steps), tasks }
    }
    const bandEdges = (kids: Kid[]) => {
      const { w, tasks } = fan(kids)
      const { container, unmount } = render(<Card w={w} tasks={tasks} />)
      expect(container.querySelector('.wf-band'), 'the thirteen-wide stage is not collapsed').toBeTruthy()
      const into = [...container.querySelectorAll('.wf-link')].filter((g) =>
        (g.getAttribute('data-edge') ?? '').startsWith('plan->'),
      )
      expect(into).toHaveLength(13)
      const classes = new Set(into.map((g) => g.getAttribute('class')))
      unmount()
      return classes
    }
    const twelve = (k: Kid): Kid[] => Array.from({ length: 12 }, () => k)

    // Twelve still running, the last one staged: ONE of thirteen reported.
    expect(bandEdges([...twelve('running'), 'staged'])).toEqual(new Set(['wf-link is-data is-declared']))
    // Twelve staged, the last still running: still not every one reported.
    expect(bandEdges([...twelve('staged'), 'running'])).toEqual(new Set(['wf-link is-data is-declared']))
    // Twelve that take nothing and one that takes a file: it is a data edge,
    // and not every member of it reported one.
    expect(bandEdges([...twelve('order'), 'staged'])).toEqual(new Set(['wf-link is-data is-declared']))
    // All thirteen reported: then, and only then, the stage's edge is solid.
    expect(bandEdges([...twelve('staged'), 'staged'])).toEqual(new Set(['wf-link is-data is-staged']))
  })

  it('marks, on the open card, a staged input no edge can carry', async () => {
    const mark = (await openPage('wf_old', 'graph')).querySelector<HTMLElement>('.wf-strays')
    expect(mark, 'an input from outside the graph is not marked').toBeTruthy()
    expect(mark!.textContent).toBe('1 input off-graph')
    expect(mark!.getAttribute('aria-label')).toMatch(/brief\.txt/)
    expect(mark!.getAttribute('aria-label')).toMatch(/submission/)
    expect((await openPage('wf_new', 'graph')).querySelector('.wf-strays')).toBeNull()
  })
})

// ---------------------------------------------------------------------------
// U5 -- the scrubbers
// ---------------------------------------------------------------------------

function pick(card: HTMLElement, stepId: string): void {
  const b = card.querySelector<HTMLButtonElement>(`.wf-pick[data-step="${stepId}"]`)
  expect(b, `no way to select ${stepId}`).toBeTruthy()
  fireEvent.click(b!)
}

/**
 * The step inspector. Inside `card` when `card` is a standalone `WorkflowCard`
 * (this file's own `Card`/`viewCard` helpers draw `.wf-panel > .wf-inspect`
 * there); on the real page it is the docked inspector (`aside.wi-dock`), a
 * SIBLING pane of `card` (the Graph Work redesign), so that is read too. On
 * the real page the dock's content is `StepCard` (`.sc-card`), the owner's
 * pick of 2026-11-05, not the shared `.wf-inspect`.
 */
function inspector(card: HTMLElement): HTMLElement {
  const i =
    card.querySelector<HTMLElement>('.wf-inspect') ??
    document.querySelector<HTMLElement>('.wi-dock .wf-inspect') ??
    document.querySelector<HTMLElement>('.wi-dock .sc-card')
  expect(i, 'no inspector, neither in the card nor in the dock').toBeTruthy()
  return i!
}

/** The Details fold's dl (Exit code, Checkpoints, Generation, Parked, older Error) on a `StepCard`. */
function cardFact(root: HTMLElement, label: string): string {
  const dt = [...root.querySelectorAll('.sc-facts dt')].find((d) => d.textContent === label)
  expect(dt, `no ${label} fact`).toBeTruthy()
  return dt!.nextElementSibling!.textContent ?? ''
}

/** Opens a `StepCard`'s Details fold, so its dl and `sc-extras` are reachable by role. */
function openCardDetails(card: HTMLElement): void {
  const summary = card.querySelector<HTMLElement>('summary')
  expect(summary, 'no Details fold on this card').toBeTruthy()
  if (card.querySelector('details')?.hasAttribute('open') !== true) fireEvent.click(summary!)
}

function fact(root: HTMLElement, key: string): string {
  const li = [...root.querySelectorAll('.ctl-fact')].find((el) => el.querySelector('b')?.textContent === key)
  expect(li, `no ${key} fact`).toBeTruthy()
  return (li!.textContent ?? '').slice(key.length)
}

describe('U5: scrubbing', () => {
  // The page's step card is the action bar and stat tiles (owner's pick,
  // 2026-11-05): the attempt scrubber is the timeline's Previous/Next-attempt
  // buttons and numbered segments now, reading the Attempt tile and the
  // Details fold's facts, never the old inspector's `.ctl-fact` list, its
  // "attempt N of N made" sentence, or a keyboard arrow on a `data-scrub`
  // group (dropped: the new buttons are plain `disabled`, not `aria-disabled`).
  it('steps to the next and previous attempt of a step, by pointer', async () => {
    await openPage('wf_new', 'table')
    const c = cardOf('wf_new')
    pick(c, 'plan')
    const i = inspector(c)
    // The run link is on the card's bar (the Agent action); selecting did not navigate.
    expect(i.querySelector('a[href="/agents/recent/t_plan"]'), 'a finished step opens over Recent (WF-21)').toBeTruthy()
    // Newest attempt first, because that is the one a reader asked about.
    await waitFor(() => expect(i.querySelector('[data-tile="attempt"] .sc-tile-v')!.textContent).toBe('3 / 3'))
    expect(cardFact(i, 'Generation')).toBe('3')
    expect((within(i).getByRole('button', { name: 'Next attempt' }) as HTMLButtonElement).disabled).toBe(true)

    fireEvent.click(within(i).getByRole('button', { name: 'Previous attempt' }))
    expect(i.querySelector('[data-tile="attempt"] .sc-tile-v')!.textContent).toBe('2 / 3')
    expect(cardFact(i, 'Generation')).toBe('2')
    expect(cardFact(i, 'Exit code')).toBe('137')

    // The numbered segment buttons jump straight to an attempt (StepCard's
    // `ol.sc-tl-bar`), the pointer equivalent of what the dropped keyboard
    // arrow did.
    fireEvent.click(within(i).getByRole('button', { name: '1' }))
    expect(i.querySelector('[data-tile="attempt"] .sc-tile-v')!.textContent).toBe('1 / 3')
    expect((within(i).getByRole('button', { name: 'Previous attempt' }) as HTMLButtonElement).disabled).toBe(true)
    // Pressing a control at its end does nothing.
    fireEvent.click(within(i).getByRole('button', { name: 'Previous attempt' }))
    expect(i.querySelector('[data-tile="attempt"] .sc-tile-v')!.textContent).toBe('1 / 3')
    // And the unmeasured cost of attempt 1 is a dash, whose title says why, not $0.00.
    const cost = i.querySelector<HTMLElement>('[data-tile="cost"] .sc-tile-v')!
    expect(cost.textContent).toBe('—')
    expect(cost.getAttribute('title')).toMatch(/not reported/)
    fireEvent.click(within(i).getByRole('button', { name: '2' }))
    expect(i.querySelector('[data-tile="attempt"] .sc-tile-v')!.textContent).toBe('2 / 3')
  })

  // The page's step card is the action bar and stat tiles (owner's pick,
  // 2026-11-05): the sibling scrubber is the Details fold's "Other workflows"
  // pager now ("n / N" plus Same-step-newer/older buttons), not the old
  // inspector's "workflow N of M" sentence, its ◀/▶-prefixed `.wf-scrub-nav`,
  // its `.wf-scrub-shape` caption or a keyboard arrow on a `data-scrub` group
  // (dropped: the pager's buttons are plain `disabled`, not `aria-disabled`,
  // and nothing refocuses the equivalent control across the page navigation).
  it('steps to the same step in the next workflow of the same shape, newest first', async () => {
    // archived issue 112: `plan` is in all three workflows, but only `wf_mid` and `wf_old`
    // share a shape (1 -> 1, two steps). `wf_new` is 1 -> 2 -> 1, so it is
    // not a comparable object and the scrubber never visits it.
    //
    // MOVED TO THE PAGE with the board form's removal (2026-10-01): the
    // selection no longer moves between two cards on one board -- a scrub
    // OPENS THE OTHER WORKFLOW'S PAGE, in the same tab, with the step picked.
    // What is asserted is unchanged: the order, the shape filter, and where
    // the selection is afterwards.
    const c = await openPage('wf_new', 'table')
    pick(c, 'plan')
    const alone = inspector(cardOf('wf_new'))
    await waitFor(() => expect(alone.querySelector('.sc-more')).toBeTruthy())
    openCardDetails(alone)
    // A card alone in its shape has no "Other workflows" pager at all.
    expect(within(alone).queryByRole('group', { name: /other workflows/i })).toBeNull()
    fireEvent.click(within(document.querySelector<HTMLElement>('.wi-dock')!).getByRole('button', { name: 'Close the inspector' }))

    // No arrival pick any more (the Graph Work redesign): wf_mid's page lands
    // with the Overview, so `plan` -- its failed step, the one that needs a
    // look -- is picked here, same as a reader would.
    await openPage('wf_mid', 'table')
    pick(cardOf('wf_mid'), 'plan')
    const first = await waitFor(() => inspector(cardOf('wf_mid')))
    expect(cardOf('wf_mid').querySelector('.wf-pick[data-step="plan"]')!.getAttribute('aria-pressed')).toBe('true')
    openCardDetails(first)
    const pager = within(first).getByRole('group', { name: /other workflows/i })
    expect(pager.textContent).toContain('1 / 2')
    expect((within(pager).getByRole('button', { name: 'Same step, newer workflow' }) as HTMLButtonElement).disabled).toBe(true)

    fireEvent.click(within(pager).getByRole('button', { name: 'Same step, older workflow' }))
    // The selection MOVED: it is now wf_old's `plan`, inspected on wf_old's page.
    const second = await waitFor(() => inspector(cardOf('wf_old')))
    openCardDetails(second)
    const pager2 = within(second).getByRole('group', { name: /other workflows/i })
    expect(pager2.textContent).toContain('2 / 2')
    expect(second.querySelector('a[href="/agents/recent/t_plan_old"]')).toBeTruthy()
    expect(parseWorkflowQuery(address).tab, 'the scrub left the view the reader was in').toBe('table')
    expect((within(pager2).getByRole('button', { name: 'Same step, older workflow' }) as HTMLButtonElement).disabled).toBe(true)

    fireEvent.click(within(pager2).getByRole('button', { name: 'Same step, newer workflow' }))
    const back = await waitFor(() => inspector(cardOf('wf_mid')))
    openCardDetails(back)
    expect(within(back).getByRole('group', { name: /other workflows/i }).textContent).toContain('1 / 2')
    // And never on to wf_new, whose `plan` is the same id in a different shape.
    expect(visited, 'the scrubber opened a workflow of another shape').toEqual(['wf_mid', 'wf_old', 'wf_mid'])
  })

  // The page's step card is the action bar and stat tiles (owner's pick,
  // 2026-11-05): its Previous/Next-attempt buttons are plain `disabled`
  // (`components/Button.tsx`), not `aria-disabled`, and the timeline has no
  // keyboard-arrow handler at all. A disabled HTML button cannot hold focus,
  // so the whole premise of this test -- a scrub control staying focused at
  // its end so an arrow key keeps working -- no longer applies; there is no
  // equivalent to rewrite it onto.

  it('says a step with no task has no attempt to scrub, rather than showing none', async () => {
    await openPage('wf_new', 'timeline')
    const c = cardOf('wf_new')
    pick(c, 'ship')
    const i = inspector(c)
    // The page's step card is the action bar and stat tiles (owner's pick,
    // 2026-11-05): a never-attempted step says why in `.sc-wait` (`row.why`),
    // not a `[data-scrub="attempt"]` strip.
    expect(i.querySelector('.sc-wait')!.textContent).toContain('waiting on')
    expect(api.loadAttempts).not.toHaveBeenCalledWith(undefined)
    // Picking it again puts it down.
    pick(c, 'ship')
    expect(c.querySelector('.wf-inspect')).toBeNull()
  })
})

// ---------------------------------------------------------------------------
// The visual QA pass of 2026-09-25 (epics archived issue 83 and archived issue 87)
// ---------------------------------------------------------------------------
//
// One box each, committed RED against the code it describes before the fix
// landed.

describe('the QA pass: the table, the inspector and the board chrome', () => {
  it('WF-6: lists every declared input on its own line, in the order the step depends on them', () => {
    // `input_from` in the REVERSE of `depends_on`, which is what a Firestore map
    // is free to hand back. merge-1..4 each declared two files and failed on
    // the second; the cell showed one, clipped, and a different one per read.
    const w = workflow('wf_merge', 600, [
      step('left', [], { task_id: 'tl' }),
      step('right', [], { task_id: 'tr' }),
      step('merge', ['left', 'right'], { task_id: 'tm', input_from: { right: 'right.md', left: 'left.md' } }),
    ])
    const tasks = new Map<string, Task>([
      ['tl', task('tl', 'SUCCEEDED', { started_at: iso(-590), completed_at: iso(-500) })],
      ['tr', task('tr', 'SUCCEEDED', { started_at: iso(-590), completed_at: iso(-500) })],
      [
        'tm',
        task('tm', 'FAILED', {
          started_at: iso(-490),
          completed_at: iso(-300),
          result_summary: { staged_inputs: [{ task_id: 'tl', filename: 'left.md', path: 'left.md', bytes: 10 }] },
        }),
      ],
    ])
    const { container } = render(<Card w={w} tasks={tasks} />)
    fireEvent.click(within(container.querySelector<HTMLElement>('.wf-viewbar')!).getByText('Table'))
    const td = inputsOf(container as HTMLElement, 'merge')
    const files = [...td.querySelectorAll('.wf-input')].map((el) => (el.textContent ?? '').split(' ←')[0])
    expect(files, 'the inputs follow the map, not depends_on').toEqual(['left.md', 'right.md'])
    // ONE LINE EACH: a break between the two, and no comma-joined run for the
    // cell's `nowrap` to cut the second one off.
    expect(td.querySelectorAll('br'), 'the two inputs share one clipped line').toHaveLength(1)
    expect(td.textContent).not.toContain(', ')
  })

  it('WF-6: orders a step’s inputs by depends_on whatever order the map arrives in', () => {
    // Every permutation of three keys, plus one key the list does not name --
    // which `validate_dag` should make impossible, and which still has to land
    // somewhere deterministic: last, by name.
    const orders: Array<Record<string, string>> = [
      { a: 'a.md', b: 'b.md', c: 'c.md', z: 'z.md' },
      { c: 'c.md', z: 'z.md', b: 'b.md', a: 'a.md' },
      { z: 'z.md', b: 'b.md', a: 'a.md', c: 'c.md' },
      { b: 'b.md', c: 'c.md', a: 'a.md', z: 'z.md' },
    ]
    for (const input_from of orders) {
      const steps = [step('a', []), step('b', []), step('c', []), step('m', ['c', 'a', 'b'], { input_from })]
      const declared = [...inputsByStep(steps, new Map()).get('m')!.declared.keys()]
      expect(declared, JSON.stringify(input_from)).toEqual(['c', 'a', 'b', 'z'])
    }
  })

  it('WF-18: says a finished step that never got an attempt never started, as the table does', async () => {
    const dropped = task('t_drop', 'CANCELLED', { created_at: iso(-480), completed_at: iso(-300) })
    const { container } = oneStepCard(dropped, [], 'table')
    const root = container as HTMLElement
    pick(root, 'work')
    const scrub = inspector(root).querySelector<HTMLElement>('[data-scrub="attempt"]')!
    await waitFor(() => expect(scrub.textContent).not.toContain('reading'))
    expect(scrub.textContent, 'an ended step is promised an attempt "yet"').not.toContain('no attempt yet')
    expect(scrub.textContent).toContain('never started')
    // The same word the table prints for the same step.
    expect(cell(root, 'work', 'ran').textContent).toBe('never started')
  })

  it('WF-18: still says "no attempt yet" for a step that is waiting for its first', async () => {
    const waiting = task('t_wait', 'READY', { created_at: iso(-120) })
    const { container } = oneStepCard(waiting, [], 'table')
    const root = container as HTMLElement
    pick(root, 'work')
    const scrub = inspector(root).querySelector<HTMLElement>('[data-scrub="attempt"]')!
    await waitFor(() => expect(scrub.textContent).toContain('no attempt yet'))
  })

  it('CH-5: draws the inspector’s run link in the link treatment, not the browser’s blue', async () => {
    const running = task('t_run', 'RUNNING', { created_at: iso(-600), started_at: iso(-300) })
    const { container } = oneStepCard(running, [])
    pick(container as HTMLElement, 'work')
    const i = inspector(container as HTMLElement)
    const run = i.querySelector('a.wf-inspect-run')!
    expect(run.getAttribute('href')).toBe('/agents/live/t_run')
    expect(run.classList.contains('ctl-link'), 'the run link is unclassed and falls back to UA blue').toBe(true)
    // Let the attempt read the inspector started settle inside the test.
    const scrub = i.querySelector<HTMLElement>('[data-scrub="attempt"]')!
    await waitFor(() => expect(scrub.textContent).not.toContain('reading'))
  })

  it('DIFF2b: links the step to the workflow’s Changes tab filtered to it, counted by its file list', async () => {
    const files = [
      { path: 'a.ts', old_path: null, status: 'M' as const, insertions: 1, deletions: 0, binary: false },
      { path: 'b.ts', old_path: null, status: 'A' as const, insertions: 2, deletions: 0, binary: false },
    ]
    const done = task('t_done', 'SUCCEEDED', { result_summary: { git: { base: 'abc', patch: 'swarm-work.patch', files } } })
    const { container } = oneStepCard(done, [])
    pick(container as HTMLElement, 'work')
    const i = inspector(container as HTMLElement)
    const link = i.querySelector<HTMLAnchorElement>('a.wf-inspect-changes')!
    expect(link.getAttribute('href')).toBe('/workflows/wf_one/changes?step=work')
    // Named by the step since QAFIX6 (run 6, F4).
    expect(link.textContent).toBe('This step’s changes in this workflow: work · 2 files ›')
    const scrub = i.querySelector<HTMLElement>('[data-scrub="attempt"]')!
    await waitFor(() => expect(scrub.textContent).not.toContain('reading'))
  })

  it('DIFF2b: prints no count for a step nobody counted -- no dash, never 0 (V111)', async () => {
    const running = task('t_run', 'RUNNING', { created_at: iso(-600), started_at: iso(-300) })
    const { container } = oneStepCard(running, [])
    pick(container as HTMLElement, 'work')
    const i = inspector(container as HTMLElement)
    const link = i.querySelector<HTMLAnchorElement>('a.wf-inspect-changes')!
    expect(link.textContent).toBe('This step’s changes in this workflow: work ›')
    expect(link.textContent).not.toMatch(/[—\d]/)
    expect(link.getAttribute('title')).toMatch(/written nothing yet/)
    const scrub = i.querySelector<HTMLElement>('[data-scrub="attempt"]')!
    await waitFor(() => expect(scrub.textContent).not.toContain('reading'))
  })

  it('WF-3: widens a data edge’s clearance with its stroke, from the layer beneath the strokes', () => {
    // The halos moved into one layer under every stroke. The sheet widens a
    // DATA edge's halo through `.wf-link.is-data .wf-edge-halo`, so the halo
    // layer has to keep the kind class or that clearance silently narrows.
    const { w, tasks } = edgeCard()
    const { container } = render(<Card w={w} tasks={tasks} />)
    const layer = container.querySelector('svg.wf-edges > .wf-edge-halos')
    expect(layer, 'the halos are not in a layer of their own').toBeTruthy()
    expect(layer!.querySelectorAll('.wf-edge-halo')).toHaveLength(3)
    expect(layer!.querySelectorAll('.wf-link.is-data .wf-edge-halo')).toHaveLength(2)
    expect(layer!.querySelectorAll('.wf-link.is-order .wf-edge-halo')).toHaveLength(1)
  })

  it('WF-22: shows the sample mark in the head row of the table whose figures it qualifies', async () => {
    // Twelve tasks is the attempt read's ceiling; this board asked for more,
    // so the mark has something to say.
    // QA G3-05: the mark counts THIS workflow's tasks, so the one past the
    // ceiling is one of wf_new's own (`scan`), and it reads 2 of its 3.
    const { usage } = board()
    const byTaskId = new Map(usage.byTaskId)
    byTaskId.delete('t_scan')
    api.loadWorkflowUsage.mockResolvedValue({
      status: 'ok',
      data: { ...usage, byTaskId, notSampled: new Set(['t_beyond', 't_scan']), tasksRequested: 8 },
      fetchedAt: T0,
    } satisfies Result<WorkflowUsage>)
    // WALKTHROUGH A (owner, 2026-10-03): the mark was a chip in a strip ABOVE
    // the card, floating apart from the figures it qualifies. It is in the
    // Steps table's own head row now, inside the card -- on the Table tab, and
    // under the Graph, where the page draws the same table.
    const c = await openPage('wf_new', 'table')
    const mark = () => document.querySelector('.ctl-mark.is-partial')
    // Waiting for it here is also what proves the read has LANDED.
    await waitFor(() => expect(mark()?.textContent).toBe('2/3 sampled'))
    expect(mark()!.closest('.wf-table-head'), 'the mark is not in the table head row').not.toBeNull()
    expect(mark()!.closest('.wfp.wfp-main'), 'the mark is outside the page').not.toBeNull()
    expect(document.querySelector('.wf-chrome'), 'an empty strip above the card').toBeNull()
    // The Timeline draws times from the task read, not the sample.
    chooseTab(c, 'Steps over time')
    expect(mark(), 'a caveat about figures nobody can see').toBeNull()
    // AH-24: the board's one `?` follows the screen's heading, never a value.
    chooseTab(cardOf('wf_new'), 'Table')
    await waitFor(() => expect(mark()?.textContent).toBe('2/3 sampled'))
    expect(mark()!.parentElement!.querySelector('button[aria-label^="Help: "]'), 'a `?` trails the mark').toBeNull()
    const head = document.querySelector('.head')
    expect(head?.querySelector('h1')?.textContent).toBe('wf_new')
    const glyph = head?.querySelector('button[aria-label^="Help: "]') ?? null
    expect(glyph, 'the `?` does not follow the page heading').not.toBeNull()
    expect(glyph!.closest('h1'), 'the `?` is inside the heading, and in its name').toBeNull()
    expect(
      head!.querySelector('h1')!.compareDocumentPosition(glyph!) & Node.DOCUMENT_POSITION_FOLLOWING,
      'the `?` sits before the heading',
    ).toBeTruthy()
    // NO STEP TABLE UNDER THE GRAPH any more (visual QA pass 1
    // overview-agents-73, archived issue 2596; the Graph Work redesign keeps that rule):
    // the graph tab draws the stage grid alone, so the mark -- which lives in
    // the Steps table's own head row -- is not drawn there either.
    chooseTab(cardOf('wf_new'), 'Graph')
    expect(document.querySelector('.wfp-steps'), 'a step table is back under the graph').toBeNull()
    expect(mark(), 'a sample mark with no table to qualify').toBeNull()
  })
})

// ---------------------------------------------------------------------------
// The owner's decisions on the QA pass (epic archived issue 83), the workflows lane
// ---------------------------------------------------------------------------
//
// Each case was committed RED against the code it describes before the change
// landed. Colours are read through `cssgate`'s `cascade` over the resolved
// sheet, in both themes -- not through `getComputedStyle`, which orders rules
// by source position alone (design-system.md §14.1) and computes no
// pseudo-element at all.

type Theme = 'dark' | 'light'
const THEMES: readonly Theme[] = ['dark', 'light']
const TOKENS = tokenTables(STYLES)
const SHEETS: Readonly<Record<Theme, string>> = {
  dark: resolveSheet(STYLES, 'dark'),
  light: resolveSheet(STYLES, 'light'),
}
const OUTLINE = ['border', 'border-color', 'border-top', 'border-top-color'] as const

function tokenColour(name: string, theme: Theme): RGBA {
  const v = TOKENS[theme].get(name)
  expect(v, `${name} is not declared`).toBeDefined()
  const c = colour(resolveVars(v!, TOKENS[theme]))
  expect(c, `${name} does not resolve to a colour`).not.toBeNull()
  return c!
}

/** The first word of a declared value that reads as a colour. */
function colourIn(value: string): RGBA | null {
  for (const word of value.split(/\s+(?![^(]*\))/)) {
    if (word === '') continue
    const c = colour(word)
    if (c !== null) return c
  }
  return null
}

function paintOf(el: Element, props: readonly string[], theme: Theme, pseudo: string | null = null): RGBA | null {
  const r = cascade(SHEETS[theme], el, props, { width: 1440, theme }, pseudo)
  return r.winner === null ? null : colourIn(r.winner.value)
}

const sameColour = (a: RGBA | null, b: RGBA): boolean =>
  a !== null && Math.abs(a.r - b.r) < 0.5 && Math.abs(a.g - b.g) < 0.5 && Math.abs(a.b - b.b) < 0.5

/** A card drawn in one view, with the attempt read and the usage read given. */
function viewCard(
  steps: WorkflowStep[],
  tasks: Task[],
  view: 'graph' | 'timeline' | 'table',
  usage: WorkflowUsage | null = null,
  attempts: Record<string, AttemptRow[]> = {},
): HTMLElement {
  const load = async (taskId: string): Promise<Result<{ attempts: AttemptRow[] }>> => {
    const rows = attempts[taskId] ?? []
    return rows.length === 0 ? { status: 'empty', fetchedAt: T0 } : { status: 'ok', data: { attempts: rows }, fetchedAt: T0 }
  }
  const { container } = render(
    <WorkflowCard
      workflow={workflow('wf_decided', 1200, steps)}
      taskById={new Map(tasks.map((t) => [t.id, t]))}
      usage={{ kind: 'ready', usage }}
      openStages={{}}
      onToggleStage={() => {}}
      view={view}
      loadAttempts={load}
      reload={() => {}}
    />,
  )
  return container as HTMLElement
}

function factLi(root: HTMLElement, key: string): HTMLElement {
  const li = [...root.querySelectorAll<HTMLElement>('.ctl-fact')].find((el) => el.querySelector('b')?.textContent === key)
  expect(li, `no ${key} fact`).toBeTruthy()
  return li!
}

describe('the owner’s decisions: where a figure came from (WF-5)', () => {
  it('shows the result’s cost and tokens where telemetry was not sampled, says so, and the inspector says it the same way', async () => {
    // Outside the attempt sample, with a result that DID report: the board
    // already held these figures and printed "not sampled" beside them, while
    // the row's total counted them.
    const done = task('t_res', 'SUCCEEDED', {
      started_at: iso(-500),
      completed_at: iso(-400),
      result_summary: {
        runner: {
          usage: {
            total_cost_usd: 0.42,
            input_tokens: 1200,
            output_tokens: 300,
            cache_read_input_tokens: 40_000,
            cache_creation_input_tokens: 2_500,
          },
        },
      },
    })
    const usage: WorkflowUsage = {
      byTaskId: new Map(),
      notSampled: new Set(['t_res']),
      failed: new Map(),
      sampleLimit: 12,
      tasksRequested: 13,
    }
    // Its one attempt carries no typed figure -- the shape the live board had:
    // the inspector said "not reported" where the table said "not sampled".
    const root = viewCard([step('work', [], { task_id: 't_res' })], [done], 'table', usage, {
      t_res: [attempt(1, { task_id: 't_res' })],
    })
    const cost = cell(root, 'work', 'cost')
    expect(cost.querySelector('.wf-cell')?.textContent, 'the table still says the figure was not sampled').toBe('$0.42')
    expect(cost.querySelector('.wf-src')?.textContent, 'a filled figure does not say where it came from').toBe('from result')
    const tokens = cell(root, 'work', 'tokens')
    // archived issue 322: the total of all four kinds, the cache included, with each kind's
    // count in the note. MUTATION: drop the cache kinds from `resultUsageOf`
    // and this reads `1,500`.
    expect(tokens.querySelector('.wf-cell')?.textContent).toBe('44k')
    expect(tokens.querySelector('.wf-cell')?.getAttribute('title')).toContain('in 1,200 · out 300 · cache read 40k · write 2,500')
    expect(tokens.querySelector('.wf-src')?.textContent).toBe('from result')

    // ONE WORDING: the inspector's newest attempt reads the same figure from
    // the same source, in the same words.
    pick(root, 'work')
    const i = inspector(root)
    await within(i).findByText('attempt 1 of 1 made')
    const costFact = factLi(i, 'this attempt’s cost')
    expect(costFact.classList.contains('is-absent'), 'the inspector calls a reported cost absent').toBe(false)
    expect(costFact.textContent).toContain('$0.42')
    expect(costFact.querySelector('.wf-src')?.textContent).toBe('from result')
    const tokensFact = factLi(i, 'tokens')
    expect(tokensFact.textContent).toContain('44k')
    expect(tokensFact.getAttribute('title')).toContain('in 1,200 · out 300 · cache read 40k · write 2,500')
    expect(tokensFact.querySelector('.wf-src')?.textContent).toBe('from result')
  })

  it('#322: counts every token kind the attempts reported, on the table and in the inspector, and leaves out a kind nobody reported', async () => {
    // The run the issue measured: 52 in, 9,955 out, 1,337,190 cache read and
    // 59,715 cache written -- 1,406,912 in all. The Tokens column printed
    // `52 in · 9.9k out`, 0.7% of it, beside a cost that paid for all of it.
    // MUTATION: put `X in · Y out` back in `tokensOf` or `attemptFacts`.
    const done = task('t_kinds', 'SUCCEEDED', { started_at: iso(-500), completed_at: iso(-400) })
    const stepUsage: StepUsage = {
      attempts: 1,
      attemptsWithCost: 1,
      attemptsWithTokens: 1,
      checkpoints: 0,
      costUsd: 0.9445,
      inputTokens: 52,
      outputTokens: 9_955,
      cacheReadTokens: 1_337_190,
      cacheCreationTokens: 59_715,
    }
    const usage: WorkflowUsage = {
      byTaskId: new Map([['t_kinds', stepUsage]]),
      notSampled: new Set(),
      failed: new Map(),
      sampleLimit: 12,
      tasksRequested: 1,
    }
    const root = viewCard([step('work', [], { task_id: 't_kinds' })], [done], 'table', usage, {
      t_kinds: [
        attempt(1, {
          task_id: 't_kinds',
          cost_usd: 0.9445,
          input_tokens: 52,
          output_tokens: 9_955,
          cache_read_input_tokens: 1_337_190,
          cache_creation_input_tokens: 59_715,
        }),
      ],
    })
    const caption = 'in 52 · out 9,955 · cache read 1.34M · write 59.7k'
    const tokens = cell(root, 'work', 'tokens').querySelector('.wf-cell')
    expect(tokens?.textContent).toBe('1.41M')
    expect(tokens?.getAttribute('title')).toContain(caption)

    pick(root, 'work')
    const i = inspector(root)
    await within(i).findByText('attempt 1 of 1 made')
    const fact = factLi(i, 'tokens')
    expect(fact.textContent).toContain('1.41M')
    expect(fact.getAttribute('title')).toContain(caption)
    expect(fact.querySelector('.wf-src'), 'the attempt’s own counts are marked as the result’s').toBeNull()
  })

  it('#322: a kind no attempt reported is left out of the total and the note, never counted as 0', () => {
    const done = task('t_part', 'SUCCEEDED', { started_at: iso(-500), completed_at: iso(-400) })
    const usage: WorkflowUsage = {
      byTaskId: new Map([
        [
          't_part',
          {
            attempts: 1,
            attemptsWithCost: 0,
            attemptsWithTokens: 1,
            checkpoints: 0,
            costUsd: null,
            inputTokens: 1_200,
            outputTokens: null,
            cacheReadTokens: 40_000,
            cacheCreationTokens: null,
          },
        ],
      ]),
      notSampled: new Set(),
      failed: new Map(),
      sampleLimit: 12,
      tasksRequested: 1,
    }
    const root = viewCard([step('work', [], { task_id: 't_part' })], [done], 'table', usage)
    const tokens = cell(root, 'work', 'tokens').querySelector('.wf-cell')
    expect(tokens?.textContent).toBe('41.2k')
    const title = tokens?.getAttribute('title') ?? ''
    expect(title).toContain('in 1,200 · cache read 40k.')
    expect(title, 'an unreported kind is drawn as a count').not.toMatch(/\bout \d|write \d/)
  })

  it('makes a workflow’s total the sum of its steps’ own figures', () => {
    // `a` was sampled: two attempts, $0.50 between them -- its result reports
    // only the attempt that wrote it, $0.30. `b` was not sampled: its result's
    // $0.20 is the only figure there is. The row summed the RESULTS ($0.50)
    // while the steps under it showed $0.50 and "not sampled".
    const a = task('t_a', 'SUCCEEDED', {
      started_at: iso(-500),
      completed_at: iso(-400),
      attempt_count: 2,
      result_summary: { runner: { usage: { total_cost_usd: 0.3 } } },
    })
    const b = task('t_b', 'SUCCEEDED', {
      started_at: iso(-500),
      completed_at: iso(-400),
      result_summary: { runner: { usage: { total_cost_usd: 0.2 } } },
    })
    const usage: WorkflowUsage = {
      byTaskId: new Map([
        [
          't_a',
          {
            attempts: 2,
            attemptsWithCost: 2,
            attemptsWithTokens: 0,
            checkpoints: 0,
            costUsd: 0.5,
            inputTokens: null,
            outputTokens: null,
            cacheReadTokens: null,
            cacheCreationTokens: null,
          },
        ],
      ]),
      notSampled: new Set(['t_b']),
      failed: new Map(),
      sampleLimit: 1,
      tasksRequested: 2,
    }
    const root = viewCard([step('a', [], { task_id: 't_a' }), step('b', [], { task_id: 't_b' })], [a, b], 'table', usage)
    const figure = (id: string) => Number.parseFloat((cell(root, id, 'cost').querySelector('.wf-cell')?.textContent ?? '').replace('$', ''))
    expect(figure('a')).toBeCloseTo(0.5, 6)
    expect(figure('b')).toBeCloseTo(0.2, 6)
    expect(cell(root, 'a', 'cost').querySelector('.wf-src'), 'a telemetry figure is marked as the result’s').toBeNull()
    const total = root.querySelector<HTMLElement>('.wf-spend')!
    expect(total.textContent, 'the row’s total is not the sum of its steps').toBe('$0.70')
    // And the total says how much of it came from results.
    expect(total.getAttribute('title')).toContain('1 from the step’s result summary')
  })

  it('says on the board that it did not read a step’s attempts, and leaves the claim about the attempt document to the inspector, which did', async () => {
    // FIX-UP, archived pull request 160 review finding 1. The board's cells and nodes carried the
    // inspector's note -- "This attempt’s own document carries no typed figure
    // for it" -- on a step outside the sample and on one whose attempt read
    // failed. On both paths the board never read that document, so the title
    // stated a fact about the platform nobody had measured; and picking the
    // step, the inspector read the attempt and could show a figure the title
    // had just said was not there.
    const done = task('t_res', 'SUCCEEDED', {
      started_at: iso(-500),
      completed_at: iso(-400),
      result_summary: { runner: { usage: { total_cost_usd: 0.5, input_tokens: 1200, output_tokens: 300 } } },
    })
    const notSampled: WorkflowUsage = {
      byTaskId: new Map(),
      notSampled: new Set(['t_res']),
      failed: new Map(),
      sampleLimit: 12,
      tasksRequested: 13,
    }
    const unread: WorkflowUsage = {
      byTaskId: new Map(),
      notSampled: new Set(),
      failed: new Map([['t_res', 'HTTP 503']]),
      sampleLimit: 12,
      tasksRequested: 1,
    }
    const work = [step('work', [], { task_id: 't_res' })]
    const cases: ReadonlyArray<readonly [WorkflowUsage, string]> = [
      [notSampled, 'did not read'],
      [unread, 'could not read'],
    ]
    for (const [usage, says] of cases) {
      const table = viewCard(work, [done], 'table', usage)
      const node = nodeNamed(viewCard(work, [done], 'graph', usage), 'work')
      const nodeRow = (label: string) =>
        [...node.querySelectorAll<HTMLElement>('.node-num')].find((r) => r.querySelector('dt')?.textContent === label)
      const titles = [
        cell(table, 'work', 'cost').querySelector('.wf-cell')?.getAttribute('title') ?? '',
        cell(table, 'work', 'tokens').querySelector('.wf-cell')?.getAttribute('title') ?? '',
        nodeRow('cost')?.getAttribute('title') ?? '',
        nodeRow('tokens')?.getAttribute('title') ?? '',
      ]
      for (const t of titles) {
        expect(t, 'the board claims to know what an attempt document it never read carries').not.toContain(
          'own document carries no typed figure',
        )
        expect(t, `the board does not say it ${says} this step’s attempts`).toContain(says)
        expect(t).toContain('result summary')
      }
    }

    // THE INSPECTOR READ THE ATTEMPT, so the claim about its document is its
    // to make, and it keeps making it.
    const root = viewCard(work, [done], 'table', notSampled, { t_res: [attempt(1, { task_id: 't_res' })] })
    pick(root, 'work')
    const i = inspector(root)
    await within(i).findByText('attempt 1 of 1 made')
    expect(factLi(i, 'this attempt’s cost').getAttribute('title')).toContain('own document carries no typed figure')
  })

  it('borrows a result only for a step that has finished -- in the table, on the node and in the total -- as the inspector does', () => {
    // FIX-UP, archived pull request 160 review finding 4. control.py's fail_retryably writes the
    // failed attempt's result_summary and sends the task back to READY, so a
    // step on its second attempt carries its FIRST attempt's result while it
    // runs again. The inspector offers a result only to the newest attempt of
    // a finished task; the node, the table and the row's total borrowed it for
    // every state -- a figure that appeared nowhere in the inspector, under a
    // note saying it was what the worker wrote when "this attempt" finished.
    const retrying = task('t_retry', 'RUNNING', {
      started_at: iso(-100),
      attempt_count: 2,
      result_summary: { runner: { usage: { total_cost_usd: 0.3, input_tokens: 900, output_tokens: 100 } } },
    })
    const done = task('t_done', 'SUCCEEDED', {
      started_at: iso(-500),
      completed_at: iso(-400),
      result_summary: { runner: { usage: { total_cost_usd: 0.2 } } },
    })
    const usage: WorkflowUsage = {
      byTaskId: new Map(),
      notSampled: new Set(['t_retry', 't_done']),
      failed: new Map(),
      sampleLimit: 0,
      tasksRequested: 2,
    }
    const steps = [step('done', [], { task_id: 't_done' }), step('again', ['done'], { task_id: 't_retry' })]

    const table = viewCard(steps, [done, retrying], 'table', usage)
    const cost = cell(table, 'again', 'cost')
    expect(cost.querySelector('.wf-cell')?.textContent, 'a running step shows its failed attempt’s result as its cost').toBe(
      'not sampled',
    )
    expect(cost.querySelector('.wf-src')).toBeNull()
    expect(cell(table, 'again', 'tokens').querySelector('.wf-cell')?.textContent).toBe('not sampled')
    // A finished step still borrows, and says so.
    expect(cell(table, 'done', 'cost').querySelector('.wf-src')?.textContent).toBe('from result')

    // THE TOTAL IS WHAT THE STEPS SHOW: $0.20, from one of the two, and so a
    // floor rather than a total.
    const total = table.querySelector<HTMLElement>('.wf-spend')!
    expect(total.firstChild?.textContent, 'the row’s total counts a figure no step shows').toBe('$0.20')
    expect(total.querySelector('.wf-spend-cov')?.textContent).toBe('1 of 2 steps that ran reported')

    // And the node agrees with the table.
    const node = nodeNamed(viewCard(steps, [done, retrying], 'graph', usage), 'again')
    const row = [...node.querySelectorAll<HTMLElement>('.node-num')].find((r) => r.querySelector('dt')?.textContent === 'cost')
    expect(row?.querySelector('dd')?.textContent, 'the node shows a running step’s old result as its cost').toBe('not sampled')
    expect(node.querySelector('.wf-src')).toBeNull()
  })
})

describe('the owner’s decisions: scrubbing across workflows (WF-10)', () => {
  it('keeps the view the reader chose, and the picked step, when the scrubber moves to another workflow', async () => {
    // MOVED TO THE PAGE (2026-10-01): the scrub opens the other workflow's
    // page, and the view it opens in is the tab the reader was on.
    // `wf_mid` and `wf_old` are the two workflows of one shape (archived issue 112). No
    // arrival pick any more (the Graph Work redesign): `plan`, wf_mid's
    // failed step, is picked here, same as a reader would.
    const mid = await openPage('wf_mid')
    chooseTab(mid, 'Steps over time')
    pick(cardOf('wf_mid'), 'plan')
    await waitFor(() => inspector(cardOf('wf_mid')))
    expect(cardOf('wf_mid').querySelector('.wf-pick[data-step="plan"]')!.getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(within(inspector(cardOf('wf_mid'))).getByRole('button', { name: 'Same step, older workflow' }))
    const old = await waitFor(() => cardOf('wf_old'))
    expect(parseWorkflowQuery(address).tab).toBe('timeline')
    expect(old.querySelector('.wf-timeline'), 'the next workflow opened in a view the reader did not choose').toBeTruthy()
    expect(old.querySelector('.wf-canvas')).toBeNull()
    expect(old.querySelector('.wf-pick[data-step="plan"]')!.getAttribute('aria-pressed')).toBe('true')
    expect(inspector(old)).toBeTruthy()
    // And from a Table, to a Table.
    chooseTab(old, 'Table')
    fireEvent.click(within(inspector(cardOf('wf_old'))).getByRole('button', { name: 'Same step, newer workflow' }))
    const back = await waitFor(() => cardOf('wf_mid'))
    expect(back.querySelector('.wf-table'), 'the next workflow opened in a view the reader did not choose').toBeTruthy()
    expect(inspector(back)).toBeTruthy()
  })
})

// ---------------------------------------------------------------------------

describe('#106: every workflow view says why a step is not running', () => {
  it('adds a why column to the table, from the task, the parents and the cascade', async () => {
    await openPage('wf_new', 'table')
    const c = cardOf('wf_new')
    const th = c.querySelector<HTMLElement>('.wf-table th[data-col="why"]')
    expect(th, 'the table has no why column').toBeTruthy()
    expect(th!.textContent).toBe('Why')
    // A parked step: the task's own reason, in the words the Agents list uses.
    const { board: b } = board()
    const scan = b.taskById!.get('t_scan')!
    expect(cell(c, 'scan', 'why').textContent).toBe(whyAgent(scan))
    // A step the workflow has not reached names the parents it is waiting on.
    expect(cell(c, 'ship', 'why').textContent).toBe('waiting on build, scan')
    // Running and finished steps have nothing to explain.
    expect(cell(c, 'build', 'why').textContent).toBe('')
    expect(cell(c, 'plan', 'why').textContent).toBe('')
  })

  it('names the failed parent on a cascade-cancelled step, and inks only what needs a person', () => {
    const root = viewCard(
      [
        step('plan', [], { task_id: 't_p' }),
        step('merge', ['plan'], { task_id: 't_m' }),
        step('held', [], { task_id: 't_h' }),
      ],
      [
        task('t_p', 'FAILED', { completed_at: iso(-300), last_error: 'input collision: plan.md\nfull trace' }),
        task('t_m', 'CANCELLED', { completed_at: iso(-290), depends_on: ['plan'] }),
        task('t_h', 'READY', {
          blocked_by: [{ pool: 'resource:browser', reason: 'RESOURCE_CLASS_LIMIT', limit: 0, active: 0 }],
        }),
      ],
      'table',
    )
    const why = (id: string) => root.querySelector<HTMLElement>(`.wf-table tr[data-step="${id}"] td[data-col="why"] .wf-why`)!
    expect(why('merge').textContent).toBe('blocked: plan failed')
    expect(why('merge').classList.contains('is-warn')).toBe(false)
    expect(why('plan').textContent).toBe('input collision: plan.md')
    expect(why('plan').getAttribute('title')).toBe('input collision: plan.md\nfull trace')
    expect(why('plan').classList.contains('is-warn')).toBe(true)
    expect(why('held').textContent).toMatch(/paused by operator/i)
    expect(why('held').classList.contains('is-warn')).toBe(true)
  })

  it('draws a why line on a waiting graph node, and none on a running or finished one', () => {
    const root = viewCard(
      [
        step('plan', [], { task_id: 't_p' }),
        step('build', ['plan'], { task_id: 't_b' }),
        step('scan', ['plan'], { task_id: 't_s' }),
        step('ship', ['build', 'scan']),
      ],
      [
        task('t_p', 'SUCCEEDED', { started_at: iso(-500), completed_at: iso(-400) }),
        task('t_b', 'RUNNING', { started_at: iso(-300) }),
        task('t_s', 'PARKED', { park_reason: 'QUOTA_EXHAUSTED' }),
      ],
      'graph',
    )
    const node = (id: string) =>
      [...root.querySelectorAll<HTMLElement>('.node')].find((n) => n.querySelector('.node-name')?.textContent === id)!
    const scan = node('scan').querySelector<HTMLElement>('.node-note')
    expect(scan, 'a parked node does not say why').toBeTruthy()
    expect(scan!.textContent).toBe(whyAgent(task('t_s', 'PARKED', { park_reason: 'QUOTA_EXHAUSTED' })))
    expect(scan!.classList.contains('is-warn')).toBe(false)
    expect(node('ship').querySelector('.node-note')!.textContent).toBe('waiting on build, scan')
    expect(node('build').querySelector('.node-note')).toBeNull()
    expect(node('plan').querySelector('.node-note')).toBeNull()
  })
})

// ---------------------------------------------------------------------------
// archived issue 107: the wait, split at the parents' finish
// ---------------------------------------------------------------------------

describe('#107: the Timeline splits a wait at the parents’ finish', () => {
  it('draws waiting-on-parents lighter, then queued, then the run, and says so', async () => {
    await openPage('wf_new', 'timeline')
    // `build` was submitted 600s ago; `plan`, its parent, finished 500s ago;
    // `build` started 400s ago. 100s on its parent, then 100s queued.
    const t = track(cardOf('wf_new'), 'build')
    const parents = t.querySelector<HTMLElement>('.wf-tl-span.is-parents')
    const queued = t.querySelector<HTMLElement>('.wf-tl-span.is-waited')
    expect(parents, 'build has no waiting-on-parents span').toBeTruthy()
    expect(queued, 'build has no queued span').toBeTruthy()
    expect(pct(parents!, 'width')).toBeCloseTo((100 / 600) * 100, 2)
    expect(pct(queued!, 'left')).toBeCloseTo(pct(parents!, 'left') + pct(parents!, 'width'), 2)
    expect(pct(queued!, 'width')).toBeCloseTo((100 / 600) * 100, 2)
    expect(t.getAttribute('aria-label')).toMatch(/waited 1m 40s on its parents, then queued 1m 40s/)
    // A root has no parents to wait on: its wait is queue, as before.
    expect(track(cardOf('wf_new'), 'plan').querySelector('.wf-tl-span.is-parents')).toBeNull()
    // LIGHTER: a --line outline, where a queue is --text-faint.
    for (const theme of THEMES) {
      expect(sameColour(paintOf(parents!, OUTLINE, theme), tokenColour('--line', theme)), `${theme}: the parents' wait is not drawn lighter`).toBe(true)
      expect(sameColour(paintOf(queued!, OUTLINE, theme), tokenColour('--text-faint', theme))).toBe(true)
    }
  })

  it('sorts and prints the waited column by the queue, not by the time spent on parents', () => {
    const root = viewCard(
      [step('a', [], { task_id: 't_a' }), step('b', ['a'], { task_id: 't_b' }), step('c', [], { task_id: 't_c' })],
      [
        task('t_a', 'SUCCEEDED', { created_at: iso(-600), started_at: iso(-590), completed_at: iso(-100) }),
        // Submitted with a, waited 500s on it, then queued 30s.
        task('t_b', 'SUCCEEDED', { created_at: iso(-600), started_at: iso(-70), completed_at: iso(-10) }),
        // A root that queued 60s.
        task('t_c', 'SUCCEEDED', { created_at: iso(-600), started_at: iso(-540), completed_at: iso(-500) }),
      ],
      'table',
    )
    const waited = (id: string) => root.querySelector<HTMLElement>(`.wf-table tr[data-step="${id}"] td[data-col="waited"] .wf-cell`)!
    expect(waited('b').textContent).toBe('30s')
    expect(waited('b').getAttribute('title')).toMatch(/8m 20s on its parents/)
    // The note counts from where the figure does, not from submission.
    expect(waited('b').getAttribute('title')).toMatch(/Last parent’s finish to start/)
    expect(waited('b').getAttribute('title')).not.toMatch(/Submission to/)
    expect(waited('c').getAttribute('title')).toMatch(/^Submission to start/)
    const th = root.querySelector<HTMLElement>('.wf-table th[data-col="waited"] button')!
    fireEvent.click(th)
    fireEvent.click(th)
    expect(rowOrder(root)).toEqual(['c', 'b', 'a'])
  })

  it('cuts an outlier wait short with a broken-axis mark and its real length as text', () => {
    const steps = Array.from({ length: 20 }, (_, i) => step(`s${i}`, [], { task_id: `t_s${i}` }))
    steps.push(step('slow', [], { task_id: 't_slow' }))
    const tasks = Array.from({ length: 20 }, (_, i) =>
      task(`t_s${i}`, 'SUCCEEDED', { created_at: iso(-600), started_at: iso(-590), completed_at: iso(-530) }),
    )
    tasks.push(task('t_slow', 'SUCCEEDED', { created_at: iso(-600 - 3 * 3600), started_at: iso(-590), completed_at: iso(-530) }))
    const root = viewCard(steps, tasks, 'timeline')
    const slow = track(root, 'slow')
    const cut = slow.querySelector<HTMLElement>('.wf-tl-cut')
    expect(cut, 'the outlier wait is drawn at full length').toBeTruthy()
    expect(cut!.querySelector('.wf-tl-break')).toBeTruthy()
    expect(cut!.textContent).toContain('3h 0m')
    expect(slow.querySelector('.wf-tl-span.is-waited')!.classList.contains('is-clamped')).toBe(true)
    expect(slow.getAttribute('aria-label')).toMatch(/cut short/)
    // Every other row keeps a readable bar: the axis is minutes, not hours.
    const ran = track(root, 's0').querySelector<HTMLElement>('.wf-tl-span.is-ran')!
    expect(pct(ran, 'width')).toBeGreaterThan(20)
    expect(track(root, 's0').querySelector('.wf-tl-cut')).toBeNull()
  })

  it('prints a step still on its parents as a word that sorts with the absences, not as a figure', () => {
    const root = viewCard(
      [step('a', [], { task_id: 't_a' }), step('b', ['a'], { task_id: 't_b' }), step('c', [], { task_id: 't_c' })],
      [
        task('t_a', 'RUNNING', { created_at: iso(-600), started_at: iso(-590) }),
        task('t_b', 'QUEUED', { created_at: iso(-600) }),
        task('t_c', 'SUCCEEDED', { created_at: iso(-600), started_at: iso(-540), completed_at: iso(-500) }),
      ],
      'table',
    )
    const cell = root.querySelector<HTMLElement>('.wf-table tr[data-step="b"] td[data-col="waited"] .wf-cell')!
    expect(cell.textContent).toBe('on parents')
    expect(cell.classList.contains('is-absent'), 'a step with no queue yet prints a measured figure').toBe(true)
    expect(cell.getAttribute('title')).toMatch(/10m 0s so far/)
  })

  it('breaks the axis when every step was submitted together and one started hours late', () => {
    // The ordinary case the first cut missed: trimming the front of the slow
    // wait left its run three hours out, so the axis stayed three hours long.
    const late = 3 * 3600
    const steps = Array.from({ length: 20 }, (_, i) => step(`s${i}`, [], { task_id: `t_s${i}` }))
    steps.push(step('slow', [], { task_id: 't_slow' }))
    const tasks = Array.from({ length: 20 }, (_, i) =>
      task(`t_s${i}`, 'SUCCEEDED', { created_at: iso(-late - 600), started_at: iso(-late - 590), completed_at: iso(-late - 530) }),
    )
    tasks.push(task('t_slow', 'SUCCEEDED', { created_at: iso(-late - 600), started_at: iso(-60), completed_at: iso(0) }))
    const root = viewCard(steps, tasks, 'timeline')
    // Every other row's run is a readable bar.
    const ran = track(root, 's0').querySelector<HTMLElement>('.wf-tl-span.is-ran')!
    expect(pct(ran, 'width')).toBeGreaterThan(20)
    // The slow step's run is not floated past hours of empty track: it ends
    // the axis, one run's width from its end.
    const slowRan = track(root, 'slow').querySelector<HTMLElement>('.wf-tl-span.is-ran')!
    expect(pct(slowRan, 'left') + pct(slowRan, 'width')).toBeCloseTo(100, 1)
    expect(pct(slowRan, 'width')).toBeCloseTo(pct(ran, 'width'), 1)
    // The mark and the real length sit ON the track, right of the break --
    // never translated out over the step names.
    const cut = track(root, 'slow').querySelector<HTMLElement>('.wf-tl-cut')!
    // Submitted 3h 10m ago, started a minute ago: it waited 3h 9m.
    expect(cut.textContent).toContain('3h 9m')
    expect(pct(cut, 'left')).toBeGreaterThan(0)
    expect(STYLES).not.toMatch(/\.wf-tl-cut\s*\{[^}]*translate\(-100%/)
    // The scale says it is broken, and a label after the break reads the real time.
    const scale = root.querySelector<HTMLElement>('.wf-tl-scale')!
    expect(scale.querySelector('.wf-tl-scale-break')).toBeTruthy()
    const labels = [...scale.querySelectorAll('.wf-tl-tick')].map((t) => t.textContent)
    expect(labels.at(-1)).toMatch(/^\+3h/)
  })
})
