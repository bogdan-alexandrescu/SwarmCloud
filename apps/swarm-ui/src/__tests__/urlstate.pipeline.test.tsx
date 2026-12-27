// AUTOMATE › PIPELINE FROM THE ROUTE (issue 524, rows 10-13).
//
//   * The Source, State and 'waiting on a person' chips write the route in
//     place: three presses leave one history entry, carrying the three keys.
//   * An unknown state=, waits= or stage= reads as absent, is never sent to
//     GET /v1/pipeline, and is named once in an 'Ignored k=v' notice above
//     the board. A source the server does not know (its 422 unknown_source)
//     is read once more without it and named in the same notice; any other
//     failure is still the Screen's failed panel.
//   * The phone's stage is ?stage=, written with replace, and picking one
//     never reads the board again.
//   * The empty and not-served states' controls are links.
//
// MUTATIONS: call go() from a chip (entries grow); send state=bogus to the
// read; drop the unknown_source retry (failed panel); keep a useState for the
// stage (?stage=running is not shown); a Button for Schedules (no <a>).

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useContext } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { PipelineBoard, PipelineFilters } from '../api'
import type { Result } from '../fetch'
import { RouteParamsContext } from '../routeParam'
import { ROUTE_PARAMS } from '../routeParams'
import { fakeHistory, RouteHarness, type FakeHistory } from './routeharness'

const api = vi.hoisted(() => ({ loadPipeline: vi.fn<(f?: PipelineFilters) => Promise<unknown>>() }))

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  return { ...actual, ...api }
})

const { PipelineScreen } = await import('../Pipeline')

const WAIT = { timeout: 4000 }

type Json = Record<string, unknown>

function card(id: string, stage: string, kind: string, waits = false): Json {
  return {
    card_id: id,
    stage,
    source: { kind, schedule_type: null, schedule_id: null, firing_id: null, fingerprint: null, proposal_id: null },
    subject: { run_id: id, issue: 'example-org/example-api#3', title: `Title of ${id}` },
    state: waits ? 'planned' : 'running',
    waits_on_person: waits,
    approval_kind: waits ? 'plan' : null,
    expires_at: null,
    since: new Date(Date.now() - 3_600_000).toISOString(),
    last_word: null,
    revision: null,
    plan_digest: null,
    pull_request: null,
  }
}

const CARDS = [card('run_a', 'planned', 'sweep', true), card('run_b', 'running', 'failure_review'), card('run_c', 'ended', 'sweep')]

function board(cards: Json[] = CARDS): PipelineBoard {
  const by: Json = {}
  for (const s of ['found', 'planned', 'running', 'pr_ci', 'ended']) {
    const n = cards.filter((c) => c.stage === s).length
    by[s] = { count: n, hidden: 0, oldest_at: null }
  }
  return {
    cards,
    by_stage: by,
    waits_on_person: cards.filter((c) => c.waits_on_person).length,
    partial: [],
    truncated: [],
    window_days: 14,
    tenant_id: 'eng',
  } as unknown as PipelineBoard
}

const ok = (b: PipelineBoard): Result<PipelineBoard> => ({ status: 'ok', data: b, fetchedAt: Date.now() })
const fail = (httpStatus: number, code: string | null): Result<PipelineBoard> => ({
  status: 'error',
  error: { kind: httpStatus >= 500 ? 'server_error' : 'bad_request', httpStatus, code, message: `HTTP ${httpStatus}` },
} as unknown as Result<PipelineBoard>)

/** The screen as App draws it: its `view` is the route's. */
function Routed({ go }: { go: (to: string) => void }) {
  const route = useContext(RouteParamsContext)
  const view = route?.view ?? ''
  return <PipelineScreen view={view === '' ? null : view} go={go} />
}

function mount(path: string): { history: FakeHistory; go: ReturnType<typeof vi.fn> } {
  const history = fakeHistory(path)
  const go = vi.fn()
  render(
    <RouteHarness path={path} history={history}>
      <Routed go={go} />
    </RouteHarness>,
  )
  return { history, go }
}

const query = (entry: string) => new URLSearchParams(entry.split('?')[1] ?? '')
const column = (stage: string) => document.querySelector<HTMLElement>(`.pl-col[data-stage="${stage}"]`)!
const notices = () => screen.queryAllByRole('status').map((n) => n.textContent)

beforeEach(() => {
  api.loadPipeline.mockReset()
  api.loadPipeline.mockImplementation(async () => ok(board()))
})

afterEach(() => vi.clearAllMocks())

describe('the Pipeline board on the route (issue 524)', () => {
  it('writes three chip presses in place: one history entry, carrying the three keys', async () => {
    const { history, go } = mount('/automate/pipeline')
    await screen.findByTestId('pl-board', undefined, WAIT)
    fireEvent.click(within(screen.getByRole('group', { name: 'Source' })).getByRole('button', { name: 'Failure review' }))
    await screen.findByTestId('pl-board', undefined, WAIT)
    fireEvent.click(within(screen.getByRole('group', { name: 'State' })).getByRole('button', { name: 'Waiting' }))
    await screen.findByTestId('pl-board', undefined, WAIT)
    fireEvent.click(screen.getByTestId('pl-waits'))
    await waitFor(() => expect(query(history.entries[0]!).get('waits')).toBe('person'), WAIT)
    expect(history.entries).toHaveLength(1)
    const q = query(history.entries[0]!)
    expect(q.get('source')).toBe('failure_review')
    expect(q.get('state')).toBe('waiting')
    expect(history.entries[0]!.split('?')[0]).toBe('/automate/pipeline')
    expect(go).not.toHaveBeenCalled()
    await waitFor(() => expect(api.loadPipeline).toHaveBeenLastCalledWith({ source: 'failure_review', state: 'waiting', waits: 'person' }), WAIT)
  })

  it('draws the board for ?state=bogus, says so once, and never sends it', async () => {
    mount('/automate/pipeline?state=bogus')
    await screen.findByTestId('pl-board', undefined, WAIT)
    expect(notices()).toEqual(['Ignored state=bogus'])
    expect(api.loadPipeline).toHaveBeenCalledWith({ source: null, state: null, waits: null })
    for (const [f] of api.loadPipeline.mock.calls) expect(f?.state ?? null).toBeNull()
    expect(document.querySelector('.state.failed')).toBeNull()
  })

  it('names an unknown waits= and keeps every column', async () => {
    mount('/automate/pipeline?waits=everyone')
    await screen.findByTestId('pl-board', undefined, WAIT)
    expect(notices()).toEqual(['Ignored waits=everyone'])
    expect(api.loadPipeline).toHaveBeenCalledWith({ source: null, state: null, waits: null })
  })

  it('reads once more without a source the server refuses, draws the board and names it', async () => {
    api.loadPipeline.mockImplementation(async (f) => (f?.source ? fail(422, 'unknown_source') : ok(board())))
    mount('/automate/pipeline?source=nonesuch&state=running')
    await screen.findByTestId('pl-board', undefined, WAIT)
    expect(api.loadPipeline.mock.calls.map(([f]) => f)).toEqual([
      { source: 'nonesuch', state: 'running', waits: null },
      { source: null, state: 'running', waits: null },
    ])
    expect(notices()).toEqual(['Ignored source=nonesuch'])
    expect(document.querySelector('.state.failed')).toBeNull()
  })

  it('names a refused source beside a refused state in the one notice', async () => {
    api.loadPipeline.mockImplementation(async (f) => (f?.source ? fail(422, 'unknown_source') : ok(board())))
    mount('/automate/pipeline?state=bogus&source=nonesuch')
    await screen.findByTestId('pl-board', undefined, WAIT)
    expect(notices()).toEqual(['Ignored state=bogus, source=nonesuch'])
  })

  it('still draws a 500 as the failed-read panel, and reads no second time', async () => {
    api.loadPipeline.mockImplementation(async () => fail(500, 'internal'))
    mount('/automate/pipeline?source=nonesuch')
    await waitFor(() => expect(document.querySelector('.state.failed')).not.toBeNull(), WAIT)
    expect(screen.queryByTestId('pl-board')).toBeNull()
    expect(api.loadPipeline).toHaveBeenCalledTimes(1)
  })

  it('registers stage on the route', () => {
    expect(Object.keys(ROUTE_PARAMS['automate/pipeline'].params)).toEqual(['source', 'state', 'waits', 'stage'])
  })

  it('shows the ?stage= column, and a Stage press replaces without reading the board again', async () => {
    const { history } = mount('/automate/pipeline?stage=running')
    await screen.findByTestId('pl-board', undefined, WAIT)
    expect(column('running').classList.contains('is-shown')).toBe(true)
    expect(column('planned').classList.contains('is-shown')).toBe(false)
    const reads = api.loadPipeline.mock.calls.length
    const stages = document.querySelector<HTMLElement>('.pl-stages[aria-label="Stage"]')!
    fireEvent.click([...stages.querySelectorAll('button')].find((b) => /^Merged or ended/.test(b.textContent ?? ''))!)
    await waitFor(() => expect(column('ended').classList.contains('is-shown')).toBe(true), WAIT)
    expect(history.entries).toEqual(['/automate/pipeline?stage=ended'])
    expect(api.loadPipeline).toHaveBeenCalledTimes(reads)
  })

  it('keeps the stage when a chip is pressed', async () => {
    const { history } = mount('/automate/pipeline?stage=ended')
    await screen.findByTestId('pl-board', undefined, WAIT)
    fireEvent.click(within(screen.getByRole('group', { name: 'Source' })).getByRole('button', { name: 'Failure review' }))
    await waitFor(() => expect(query(history.entries[0]!).get('source')).toBe('failure_review'), WAIT)
    expect(query(history.entries[0]!).get('stage')).toBe('ended')
    expect(history.entries).toHaveLength(1)
  })

  it('names an unknown ?stage= and shows the first stage as before', async () => {
    mount('/automate/pipeline?stage=bogus')
    await screen.findByTestId('pl-board', undefined, WAIT)
    expect(notices()).toEqual(['Ignored stage=bogus'])
    expect(column('planned').classList.contains('is-shown')).toBe(true)
  })

  it('links the empty board to Schedules', async () => {
    api.loadPipeline.mockImplementation(async () => ({ status: 'empty', fetchedAt: Date.now() }) as unknown as Result<PipelineBoard>)
    mount('/automate/pipeline')
    const empty = await screen.findByTestId('pl-empty', undefined, WAIT)
    const a = within(empty).getByRole('link', { name: 'Schedules' })
    expect(a.tagName).toBe('A')
    expect(a.getAttribute('href')).toBe('/automate/schedules')
  })

  it('links the not-served state to Approvals', async () => {
    api.loadPipeline.mockImplementation(async () => fail(404, null))
    mount('/automate/pipeline')
    const ns = await screen.findByTestId('pl-not-served', undefined, WAIT)
    const a = within(ns).getByRole('link', { name: 'Approvals' })
    expect(a.tagName).toBe('A')
    expect(a.getAttribute('href')).toBe('/automate/approvals')
  })
})
