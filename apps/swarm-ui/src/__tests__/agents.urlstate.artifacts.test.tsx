// THE ARTIFACTS PANE'S STATE RIDES ON THE AGENTS ROUTE (issue 522, the
// Artifacts step).
//
// WHAT EACH CASE HOLDS:
//   * an artifact name the LOADED listing does not hold calls
//     AgentRouteContext.notFound('Artifact') exactly once -- never while the
//     listing is still loading;
//   * `mode=raw` opens a JSON artifact raw and `mode=source` a Markdown one as
//     source; a mode that does not fit the file's kind reads as its default;
//     toggling writes `mode` in place (push false);
//   * `offset=<n>` opens a large file at that window, an invalid one reads as
//     none, and paging writes `offset` in place;
//   * the context's `staged` key opens the staged (upstream) file's viewer,
//     and a staged file's opener is an anchor to
//     `/agents/<tab>/<id>/artifacts/staged/<key>` that a plain click pushes; a
//     staged key the run does not hold is notFound('Artifact').
//
// The pane is drawn alone under the route's two providers, except for the
// staged case, which runs the whole App so AgentSplit's wiring is the one
// tested. Stubbed fetch only; no network, no credentials.

/* eslint-disable testing-library/no-node-access -- the viewer, its `pre`, its tree and the staged opener are read by their markup, as artifacts.pane.test.tsx reads them */

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import type { Task } from '../types'
import { task as baseTask } from './runfixture'

vi.mock('../Agents', async () => {
  const { useContext } = await import('react')
  const { HostedAgent } = await import('../work/hostedAgent')
  return { AgentsScreen: () => useContext(HostedAgent)?.view ?? null }
})

vi.stubEnv('VITE_LIVE', '1')

const { ArtifactsScreen } = await import('../Artifacts')
const { RouteParamsProvider } = await import('../routeParam')
const { AgentRouteContext } = await import('../agentRoute')

beforeAll(async () => {
  await import('../App')
}, 120_000)

const REF = 'task_5d1e0c2a9b8f4e7d6c5b'
const UP = 'task_up0000000000000000a'
const iso = (msAgo: number) => new Date(Date.now() - msAgo).toISOString()

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
}

const uri = (id: string, name: string) => `gs://swarm-artifacts-example-project/tenants/eng/tasks/${id}/artifacts/${name}`

function task(over: Partial<Task> = {}): Task {
  return baseTask({
    id: REF,
    tenant_id: 'eng',
    state: 'SUCCEEDED',
    runner_profile: 'claude-code',
    started_at: iso(120_000),
    completed_at: iso(30_000),
    input: { prompt: 'Look around.' },
    result_summary: { artifacts: [], logs: {} },
    ...over,
  })
}

function entry(name: string, bytes: number, kind: string) {
  return { name, bytes, uri: uri(REF, name), attempt_id: 'att_1', kind, content_type: 'text/plain', role: null }
}

function listing() {
  return {
    task_id: REF,
    complete: true,
    attempt_id: 'att_1',
    artifact_bytes: 1_000,
    artifacts_skipped: [],
    artifacts: [entry('data.json', 30, 'json'), entry('notes.md', 20, 'markdown'), entry('big.log', 900_000, 'log')],
  }
}

const BIG_WINDOW = 4096

function content(taskId: string, q: URLSearchParams) {
  const name = q.get('name') ?? ''
  const offset = Number(q.get('offset') ?? '0')
  const fixed: Readonly<Record<string, string>> = { 'data.json': '{"steps":[1,2]}', 'notes.md': '# Notes\n\nPlain words.\n', 'scan.md': '# Scan\n' }
  const text = fixed[name] ?? `window from ${offset}\n`
  const big = name === 'big.log'
  const next = big && offset + BIG_WINDOW < 900_000 ? offset + BIG_WINDOW : null
  return {
    task_id: taskId,
    tenant_id: 'eng',
    attempt_id: 'att_1',
    artifact: { name, bytes: text.length, uri: uri(taskId, name) },
    status: 'ok',
    detail: null,
    key: null,
    uri: uri(taskId, name),
    content: text,
    total_bytes: big ? 900_000 : text.length,
    offset,
    returned_bytes: text.length,
    next_offset: next,
    truncated: big && next !== null,
    redacted: false,
    redaction_count: 0,
    redaction: { applied_at_read_time: true, rules: 12 },
  }
}

/** A body, or a function of the query that gives one. */
type Answer = Record<string, unknown> | ((q: URLSearchParams) => Record<string, unknown>)

function routes(over: Record<string, Answer> = {}): Record<string, Answer> {
  return {
    [`/v1/tasks/${REF}`]: { task: task() },
    [`/v1/tasks/${REF}/artifacts`]: listing(),
    [`/v1/tasks/${REF}/artifacts/content`]: (q: URLSearchParams) => content(REF, q),
    [`/v1/tasks/${UP}/artifacts/content`]: (q: URLSearchParams) => content(UP, q),
    ...over,
  }
}

function urlOf(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input
  return input instanceof URL ? input.href : input.url
}

/**
 * Fetch answered from `answers`; a path not named answers 404, and `fail`
 * answers 500. A gate holds a path until it is released.
 */
function stubFetch(answers: Record<string, Answer>, opts: { gate?: { path: string; until: Promise<void> }; fail?: string } = {}): string[] {
  const calls: string[] = []
  const stub = vi.fn(async (input: RequestInfo | URL) => {
    const raw = urlOf(input)
    calls.push(raw)
    const u = new URL(raw, 'http://ui.test')
    if (opts.gate !== undefined && u.pathname === opts.gate.path) await opts.gate.until
    if (u.pathname === opts.fail) return json({ detail: 'boom' }, 500)
    const answer = answers[u.pathname]
    if (answer === undefined) return json({ detail: 'not found' }, 404)
    return json(typeof answer === 'function' ? answer(u.searchParams) : answer)
  })
  globalThis.fetch = stub
  return calls
}

interface Drawn {
  onView: ReturnType<typeof vi.fn>
  notFound: ReturnType<typeof vi.fn>
  view: () => string
}

/** The pane alone under the route's providers; the view a write names is the one drawn next. */
function drawPane({ view = '', open = null as string | null, staged = null as string | null } = {}): Drawn {
  const onView = vi.fn()
  const notFound = vi.fn()
  let now = view
  function Harness() {
    const [v, setV] = useState(view)
    now = v
    return (
      <RouteParamsProvider
        value={{
          routeKey: 'work/running',
          view: v,
          onView: (next, opts) => {
            onView(next, opts)
            setV(next)
          },
          notice: null,
        }}
      >
        <AgentRouteContext.Provider value={{ staged, notFound }}>
          <ArtifactsScreen taskId={REF} open={open} onOpen={() => {}} />
        </AgentRouteContext.Provider>
      </RouteParamsProvider>
    )
  }
  render(<Harness />)
  return { onView, notFound, view: () => now }
}

function viewer(): HTMLElement {
  const el = document.querySelector<HTMLElement>('.art-viewer')
  expect(el, 'no viewer is open').not.toBeNull()
  return el!
}

afterEach(() => {
  window.history.replaceState(null, '', '/')
})

describe('an artifact name the listing does not hold', () => {
  it('is notFound(Artifact) once the listing has loaded, and never while it loads', async () => {
    let release!: () => void
    const until = new Promise<void>((r) => {
      release = r
    })
    stubFetch(routes(), { gate: { path: `/v1/tasks/${REF}/artifacts`, until } })
    const { notFound } = drawPane({ open: 'gone.txt' })
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled())
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50))
    })
    expect(notFound, 'a listing still loading was taken for one without the name').not.toHaveBeenCalled()
    release()
    await waitFor(() => expect(notFound).toHaveBeenCalledWith('Artifact'))
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50))
    })
    expect(notFound).toHaveBeenCalledTimes(1)
  })

  it('a name the listing holds is opened, not refused', async () => {
    stubFetch(routes())
    const { notFound } = drawPane({ open: 'notes.md' })
    await waitFor(() => expect(viewer().textContent).toMatch(/Plain words/))
    expect(notFound).not.toHaveBeenCalled()
  })

  it('a listing that failed to read refuses nothing', async () => {
    stubFetch(routes(), { fail: `/v1/tasks/${REF}/artifacts` })
    const { notFound } = drawPane({ open: 'gone.txt' })
    await waitFor(() => expect(document.body.textContent).toMatch(/file list/))
    expect(notFound).not.toHaveBeenCalled()
  })
})

describe('the viewer mode', () => {
  it('mode=raw opens a JSON artifact raw, and toggling writes mode in place', async () => {
    stubFetch(routes())
    const { onView, view } = drawPane({ open: 'data.json', view: 'mode=raw' })
    await waitFor(() => expect(viewer().querySelector('pre.art-text')?.textContent).toMatch(/"steps"/))
    expect(viewer().querySelector('[role="tree"]'), 'mode=raw drew the tree').toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Tree' }))
    expect(onView).toHaveBeenLastCalledWith('', { push: false })
    await waitFor(() => expect(viewer().querySelector('[role="tree"]')).not.toBeNull())
    fireEvent.click(screen.getByRole('button', { name: 'Raw' }))
    expect(onView).toHaveBeenLastCalledWith('mode=raw', { push: false })
    expect(view()).toBe('mode=raw')
  })

  it('mode=source opens a Markdown artifact as source, and toggling writes mode in place', async () => {
    stubFetch(routes())
    const { onView } = drawPane({ open: 'notes.md', view: 'mode=source' })
    await waitFor(() => expect(viewer().querySelector('pre.art-text')?.textContent).toBe('# Notes\n\nPlain words.\n'))
    fireEvent.click(screen.getByRole('button', { name: 'Rendered' }))
    expect(onView).toHaveBeenLastCalledWith('', { push: false })
    await waitFor(() => expect(viewer().querySelector('.art-md h1, .art-md h2, .art-md h3, .art-md h4')?.textContent).toBe('Notes'))
  })

  it('a mode that does not fit the open file reads as its default', async () => {
    stubFetch(routes())
    drawPane({ open: 'data.json', view: 'mode=source' })
    await waitFor(() => expect(viewer().querySelector('[role="tree"]'), 'mode=source on JSON is not the tree').not.toBeNull())
  })
})

describe('the large-file window offset', () => {
  it('offset=<n> opens that window, and paging writes offset in place', async () => {
    const calls = stubFetch(routes())
    const { onView } = drawPane({ open: 'big.log', view: 'offset=8192' })
    await waitFor(() => expect(viewer().textContent).toMatch(/window from 8192/))
    const reads = calls.filter((c) => c.includes('/artifacts/content'))
    expect(reads.some((c) => new URL(c, 'http://ui.test').searchParams.get('offset') === '8192')).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'next window' }))
    expect(onView).toHaveBeenLastCalledWith('offset=12288', { push: false })
    await waitFor(() => expect(viewer().textContent).toMatch(/window from 12288/))
    fireEvent.click(screen.getByRole('button', { name: 'from the start' }))
    expect(onView).toHaveBeenLastCalledWith('', { push: false })
    await waitFor(() => expect(viewer().textContent).toMatch(/window from 0/))
  })

  it('an offset that is not a byte count reads as none', async () => {
    stubFetch(routes())
    drawPane({ open: 'big.log', view: 'offset=-3x' })
    await waitFor(() => expect(viewer().textContent).toMatch(/window from 0/))
  })
})

describe('a staged file', () => {
  function stagedRoutes(): Record<string, Answer> {
    return routes({
      [`/v1/tasks/${REF}`]: {
        task: task({
          workflow_id: 'wf_1',
          step_id: 'report',
          metadata: { input_from: { [UP]: 'scan.md' } },
          result_summary: {
            artifacts: [],
            logs: {},
            staged_inputs: [{ task_id: UP, filename: 'scan.md', path: 'scan.md', bytes: 2048 }],
          },
        }),
      },
    })
  }
  const KEY = `${UP}:scan.md`

  it('the context staged key opens its viewer, from the upstream run', async () => {
    const calls = stubFetch(stagedRoutes())
    const { notFound } = drawPane({ staged: KEY })
    await waitFor(() => expect(viewer().querySelector('.art-md')?.textContent).toMatch(/Scan/))
    expect(calls.some((c) => new URL(c, 'http://ui.test').pathname === `/v1/tasks/${UP}/artifacts/content`)).toBe(true)
    expect(notFound).not.toHaveBeenCalled()
  })

  it('a staged key the run does not hold is notFound(Artifact), once', async () => {
    stubFetch(stagedRoutes())
    const { notFound } = drawPane({ staged: `${UP}:nope.md` })
    await waitFor(() => expect(notFound).toHaveBeenCalledWith('Artifact'))
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50))
    })
    expect(notFound).toHaveBeenCalledTimes(1)
  })

  it('in the App, its opener is an anchor to /artifacts/staged/<key> a click pushes, and closing goes to /artifacts', async () => {
    stubFetch(stagedRoutes())
    window.history.replaceState(null, '', `/agents/recent/${REF}/artifacts`)
    const { App } = await import('../App')
    render(<App />)
    const href = `/agents/recent/${REF}/artifacts/staged/${encodeURIComponent(KEY)}`
    const opener = await waitFor(() => {
      const a = document.querySelector<HTMLAnchorElement>('a.art-open')
      expect(a, 'the staged opener is not an anchor').not.toBeNull()
      return a!
    })
    expect(opener.getAttribute('href')).toBe(href)
    const before = window.history.length
    fireEvent.click(opener)
    await waitFor(() => expect(window.location.pathname).toBe(href))
    expect(window.history.length, 'opening a staged file added no Back step').toBe(before + 1)
    await waitFor(() => expect(viewer().querySelector('.art-md')?.textContent).toMatch(/Scan/))
    fireEvent.click(document.querySelector<HTMLAnchorElement>('a.art-open')!)
    await waitFor(() => expect(window.location.pathname).toBe(`/agents/recent/${REF}/artifacts`))
  })
})
