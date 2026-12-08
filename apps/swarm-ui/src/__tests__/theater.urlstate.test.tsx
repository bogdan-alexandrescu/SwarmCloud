// ISSUE 522, ROWS 25-30: THE THEATER'S STATE LIVES IN THE ROUTE.
//
//   25. The route is the one writer of `theater`: the host opens from
//       `theater=1` in the view and writes it through the route, never the
//       browser's history API.
//   26. Opening pushes (Back closes the theater); Esc is a replace that
//       takes theater, wf, side, replay and at off.
//   27. With `wf` in the view, prev and next walk that workflow's live steps
//       (`workflowLiveAgents`); navigation keeps `wf`.
//   28. OTHER LIVE's chips are anchors to `theaterPath(id, wf)`.
//   29. The side tab is `?side=` (push).
//   30. The replay is `?replay=<segment>&at=<seconds>` (replace).
//
// MUTATIONS: put the local `open` state back (the first block fails); write
// close with push true; drop the workflow read (prev/next walk the tenant's
// page); make a chip a button; keep `left` in useState; write `at` per frame
// or with push.

import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { useEffect, useRef, useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { LiveSession } from '../api'
import type { Task, Workflow } from '../types'

vi.stubEnv('VITE_LIVE', '1')
const { TheaterButton, TheaterHost, orderLiveAgents, replaySegmentId, SEGMENT_SECONDS } = await import('../Theater')
type TheaterSession = import('../Theater').TheaterSession
const { theaterPath, workflowLiveAgents } = await import('../LiveThumb')
const { RouteParamsProvider } = await import('../routeParam')

const TENANT = 'eng'
const TASK = 'task_8cf26eb6e1f94e85adf8'
const ATTEMPT = 'att_fafe0d6de50c4ff39de9'
const FIXTURES = join(__dirname, '..', '..', '..', '..', 'tests', 'fixtures', 'live')

function fixture<T>(file: string): T {
  return JSON.parse(readFileSync(join(FIXTURES, file), 'utf8')) as T
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
}

function row(id: string, over: Partial<Task> = {}): Task {
  return {
    id,
    tenant_id: TENANT,
    state: 'RUNNING',
    runner_profile: 'claude-code-browser',
    resource_class: 'standard',
    provider: 'anthropic',
    priority: 5,
    created_at: '2026-10-12T10:00:00Z',
    updated_at: '2026-10-12T10:01:00Z',
    started_at: '2026-10-12T10:00:30Z',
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
    ...over,
  } as Task
}

/** The tenant's page: what prev and next walk without `wf`. */
const PAGE = {
  tasks: [row(TASK, { step_id: 'this-one' }), row('task_tenant_other_00001', { step_id: 'tenant-other' })],
  next_page_token: null,
}

/** The workflow `wf_1`: three live browser steps (one waiting for a person), one plain agent, one finished. */
const WF_TASKS: Task[] = [
  row('task_wf_first_0000001', { workflow_id: 'wf_1', step_id: 'first' }),
  row(TASK, { workflow_id: 'wf_1', step_id: 'middle' }),
  row('task_wf_plain_0000001', { workflow_id: 'wf_1', step_id: 'plain', runner_profile: 'claude-code' }),
  row('task_wf_waiting_00001', {
    workflow_id: 'wf_1',
    step_id: 'waiting',
    human_wait: { reason: 'Sign in', expect: 'github.com', deadline: '2026-10-12T10:20:00Z' },
  } as Partial<Task>),
  row('task_wf_done_00000001', { workflow_id: 'wf_1', step_id: 'done', state: 'SUCCEEDED' }),
]
const step = (t: Task) => ({ step_id: t.step_id!, runner_profile: t.runner_profile, resource_class: 'standard', depends_on: [], input_from: {}, task_id: t.id })
const WORKFLOW = { workflow_id: 'wf_1', tenant_id: TENANT, steps: WF_TASKS.map(step) } as unknown as Workflow

const OPEN = fixture<{ session: LiveSession }>('session.open.json').session
const RECORDINGS = fixture<{ segments: Array<{ attempt_id: string; seq: number }> }>('recordings.json')

function answer(url: string): Response {
  if (url.startsWith('/v1/tasks?')) return json(PAGE)
  if (url.startsWith('/v1/workflows/wf_1')) return json({ workflow: WORKFLOW, tasks: WF_TASKS })
  if (url.startsWith('/v1/workflows/')) return json({ code: 'not_found', message: 'Not found.' }, 404)
  if (url.includes('/live/actions')) return json({ attempt_id: ATTEMPT, actions: [] })
  if (url.startsWith(`/v1/tasks/${TASK}/live/recordings`)) return json(RECORDINGS)
  return json({ code: 'not_found', message: 'Not found.' }, 404)
}

function stubFetch(): string[] {
  const urls: string[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn((input: string | URL) => {
      const url = input instanceof URL ? input.href : input
      urls.push(url)
      return Promise.resolve(answer(url))
    }),
  )
  return urls
}

type Write = { view: string; push: boolean }

/** The Browser tab inside the route as App provides it: the view is state, every write is recorded. */
function Tab(props: Readonly<{ view: string; writes: Write[]; go?: (to: string) => void; onNavigate?: (taskId: string) => void }>) {
  const [view, setView] = useState(props.view)
  const screenRef = useRef<HTMLDivElement>(null)
  const [node, setNode] = useState<HTMLElement | null>(null)
  useEffect(() => setNode(screenRef.current), [])
  const session: TheaterSession = {
    taskId: TASK,
    tenantId: TENANT,
    attemptId: '',
    sessionId: OPEN.session_id,
    screen: node,
    live: true,
    browser: OPEN,
  }
  return (
    <RouteParamsProvider
      value={{
        routeKey: 'work/running',
        view,
        notice: null,
        onView: (next, opts) => {
          props.writes.push({ view: next, push: opts.push })
          setView(next)
        },
      }}
    >
      <TheaterHost session={session} go={props.go} onNavigate={props.onNavigate} logs={<p>the logs</p>}>
        <TheaterButton />
        <div ref={screenRef} data-live-screen="" />
      </TheaterHost>
    </RouteParamsProvider>
  )
}

async function flush(): Promise<void> {
  for (let i = 0; i < 6; i += 1) {
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })
  }
}

const q = (w: Write | undefined): URLSearchParams => new URLSearchParams(w?.view ?? '')
const others = () => within(screen.getByRole('region', { name: 'OTHER LIVE' }))

beforeEach(() => {
  window.history.replaceState(null, '', '/')
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('25-26: the route is the one writer of theater; opening pushes, closing replaces', () => {
  it('opens from theater=1 in the view, with nothing passed to open it', async () => {
    stubFetch()
    const writes: Write[] = []
    render(<Tab view="theater=1" writes={writes} />)
    await flush()
    expect(screen.getByRole('dialog')).toBeTruthy()
    expect(writes).toEqual([])
  })

  it('without theater in the view it is closed; ⤢ writes theater=1 with push true', async () => {
    stubFetch()
    const writes: Write[] = []
    const replace = vi.spyOn(window.history, 'replaceState')
    const push = vi.spyOn(window.history, 'pushState')
    render(<Tab view="wf=wf_1" writes={writes} />)
    await flush()
    expect(screen.queryByRole('dialog')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Open theater (T)' }))
    await flush()
    expect(writes[0]?.push).toBe(true)
    expect(q(writes[0]).get('theater')).toBe('1')
    expect(q(writes[0]).get('wf')).toBe('wf_1')
    expect(screen.getByRole('dialog')).toBeTruthy()
    // The route wrote it; the theater touched no history itself.
    expect(replace).not.toHaveBeenCalled()
    expect(push).not.toHaveBeenCalled()
  })

  it('Esc is a replace that takes theater, wf, side, replay and at off, and keeps the list’s keys', async () => {
    stubFetch()
    const writes: Write[] = []
    render(<Tab view="theater=1&wf=wf_1&side=logs&replay=x.1&at=3&profile=p" writes={writes} />)
    await flush()
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })
    await flush()
    const last = writes[writes.length - 1]
    expect(last?.push).toBe(false)
    expect(last?.view).toBe('profile=p')
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('Theater.tsx writes no history entry itself and has no syncTheaterQuery', () => {
    const src = readFileSync(join(__dirname, '..', 'Theater.tsx'), 'utf8')
    expect(src).not.toMatch(/history\.replaceState/)
    expect(src).not.toMatch(/history\.pushState/)
    expect(src).not.toMatch(/syncTheaterQuery/)
  })
})

describe('27-28: wf drives prev and next; OTHER LIVE are links', () => {
  it('with wf, prev and next walk workflowLiveAgents’ order and keep wf; the chips are anchors to theaterPath(id, wf)', async () => {
    const urls = stubFetch()
    const writes: Write[] = []
    const go = vi.fn()
    render(<Tab view="theater=1&wf=wf_1" writes={writes} go={go} />)
    await flush()
    expect(urls.some((u) => u.startsWith('/v1/workflows/wf_1'))).toBe(true)

    const expected = orderLiveAgents(workflowLiveAgents(WORKFLOW, new Map(WF_TASKS.map((t) => [t.id, t]))))
    expect(expected.map((a) => a.taskId)).toEqual(['task_wf_waiting_00001', 'task_wf_first_0000001', TASK])
    const links = others().getAllByRole('link')
    expect(links.map((a) => a.getAttribute('href'))).toEqual(
      expected.filter((a) => a.taskId !== TASK).map((a) => theaterPath(a.taskId, 'wf_1')),
    )
    expect(others().queryByText('tenant-other')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: '‹ prev agent' }))
    expect(go).toHaveBeenLastCalledWith(theaterPath('task_wf_first_0000001', 'wf_1'))
    expect(screen.getByRole('button', { name: 'next ›' })).toHaveProperty('disabled', true)

    // A plain click on a chip is the router's; a modified one is the browser's.
    const chip = others().getByRole('link', { name: /waiting/ })
    fireEvent.click(chip)
    expect(go).toHaveBeenLastCalledWith(theaterPath('task_wf_waiting_00001', 'wf_1'))
    go.mockClear()
    fireEvent.click(chip, { metaKey: true })
    expect(go).not.toHaveBeenCalled()
  })

  it('a chip with a host’s own onNavigate calls it on a plain click', async () => {
    stubFetch()
    const onNavigate = vi.fn()
    render(<Tab view="theater=1" writes={[]} onNavigate={onNavigate} />)
    await flush()
    const chip = others().getByRole('link', { name: /tenant-other/ })
    expect(chip.getAttribute('href')).toBe(theaterPath('task_tenant_other_00001', null))
    fireEvent.click(chip)
    expect(onNavigate).toHaveBeenCalledWith('task_tenant_other_00001')
  })

  it('when the workflow read fails, the tenant’s live agents are walked', async () => {
    stubFetch()
    render(<Tab view="theater=1&wf=wf_gone" writes={[]} go={vi.fn()} />)
    await flush()
    const hrefs = others().getAllByRole('link').map((a) => a.getAttribute('href'))
    expect(hrefs).toEqual([theaterPath('task_tenant_other_00001', 'wf_gone')])
  })
})

describe('29: the side tab is ?side= (push)', () => {
  it('side=logs selects Logs; choosing Timeline writes side=timeline with push true', async () => {
    stubFetch()
    const writes: Write[] = []
    render(<Tab view="theater=1&side=logs" writes={writes} />)
    await flush()
    expect(screen.getByRole('tab', { name: 'Logs' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByText('the logs')).toBeTruthy()
    fireEvent.click(screen.getByRole('tab', { name: 'Timeline' }))
    await flush()
    const last = writes[writes.length - 1]
    expect(last?.push).toBe(true)
    expect(q(last).get('side')).toBe('timeline')
    expect(q(last).get('theater')).toBe('1')
    expect(screen.getByRole('tab', { name: 'Timeline' }).getAttribute('aria-selected')).toBe('true')
  })

  it('absent, the default is Timeline (no hand-off asked)', async () => {
    stubFetch()
    render(<Tab view="theater=1" writes={[]} />)
    await flush()
    expect(screen.getByRole('tab', { name: 'Timeline' }).getAttribute('aria-selected')).toBe('true')
  })
})

describe('30: the replay is ?replay=<segment>&at=<seconds> (replace)', () => {
  const second = RECORDINGS.segments[1]!
  const seg = (): string => replaySegmentId(second)

  it('replay=<segment>&at=12 starts that segment at 12 s; progress writes at with push false, not per frame', async () => {
    stubFetch()
    const writes: Write[] = []
    render(<Tab view={`theater=1&replay=${seg()}&at=12`} writes={writes} />)
    await flush()
    const video = screen.getByTestId<HTMLVideoElement>('theater-replay')
    expect(video.getAttribute('src')).toContain(`/live/recordings/${second.seq}`)
    expect(screen.getByRole<HTMLInputElement>('slider', { name: 'Recording' }).value).toBe(String(SEGMENT_SECONDS + 12))
    Object.defineProperty(video, 'duration', { configurable: true, value: 60 })
    fireEvent.loadedMetadata(video)
    expect(video.currentTime).toBe(12)

    const before = writes.length
    for (const t of [12.1, 12.4, 12.8, 13.2, 13.5, 13.9]) {
      Object.defineProperty(video, 'currentTime', { configurable: true, writable: true, value: t })
      fireEvent.timeUpdate(video)
    }
    await flush()
    const progress = writes.slice(before)
    expect(progress).toHaveLength(1)
    expect(progress[0]?.push).toBe(false)
    expect(q(progress[0]).get('at')).toBe('13')
    expect(q(progress[0]).get('replay')).toBe(seg())

    fireEvent.click(screen.getByRole('button', { name: /live/ }))
    await flush()
    const last = writes[writes.length - 1]
    expect(last?.push).toBe(false)
    expect(q(last).get('replay')).toBeNull()
    expect(q(last).get('at')).toBeNull()
  })

  it('an unknown segment reads as live', async () => {
    stubFetch()
    render(<Tab view="theater=1&replay=att_nope.9&at=12" writes={[]} />)
    await flush()
    expect(screen.queryByTestId('theater-replay')).toBeNull()
    expect(screen.getByTestId('theater-live-pill').textContent).toContain('LIVE')
  })

  it('a seek writes replay and at with push false', async () => {
    stubFetch()
    const writes: Write[] = []
    render(<Tab view="theater=1" writes={writes} />)
    await flush()
    fireEvent.change(screen.getByRole('slider', { name: 'Recording' }), { target: { value: String(SEGMENT_SECONDS + 5) } })
    await flush()
    const last = writes[writes.length - 1]
    expect(last?.push).toBe(false)
    expect(q(last).get('replay')).toBe(seg())
    expect(q(last).get('at')).toBe('5')
  })
})
