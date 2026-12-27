// THE AGENT INSPECTOR CARRIES ITS QUERY (issue 522, the inspector step).
//
// WHAT EACH CASE HOLDS:
//   * the pane tabs are links: each an <a> whose href is the pane's
//     /agents path with the list's keys (never the pane's own), so cmd-click
//     and copy-link work, and a plain click still calls `go` with the pane;
//   * the Logs pane reads `agent.stream` and `agent.attempt` (the attempt's
//     number, as the reader sees it): stderr of attempt 2 is read and drawn;
//     choosing a stream or an attempt is a history entry (push); an attempt
//     the task does not have reads as the latest, with one notice;
//   * the search text (`agent.q`) and the from-start window (`agent.from`)
//     are written in place (replace);
//   * `ckpt.open=<attempt>/<id>&ckpt.file=<path>` opens that checkpoint's
//     browser with the file selected; selecting a file pushes `ckpt.file`,
//     closing the checkpoint removes both keys;
//   * the checkpoint browser drawn with no route still selects a file.
//
// The route is a provider holding a view in state, its writer a spy, as App
// hands the inspector its `work/running` view. Stubbed reads only; no
// network, no credentials.

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useState, type ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Result } from '../fetch'
import type { LogStream, Task, TaskLogs, TaskTranscript } from '../types'
import { attempt, task as runTask } from './runfixture'

const api = vi.hoisted(() => ({
  loadTask: vi.fn(),
  loadChildren: vi.fn(),
  loadAttempts: vi.fn(),
  loadTranscript: vi.fn(),
  loadTaskLogs: vi.fn(),
  loadAgentRun: vi.fn(),
  loadCheckpoints: vi.fn(),
}))

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  return { ...actual, ...api }
})

const actualApi = await vi.importActual<typeof import('../api')>('../api')
const { AgentSplit } = await import('../AgentSplit')
const { AgentLogs } = await import('../AgentLogs')
const { RunFiles } = await import('../RunFiles')
const { CheckpointBrowser } = await import('../CheckpointBrowser')
const { RouteParamsProvider } = await import('../routeParam')
const { resetListSnap } = await import('../listSnap')

const ID = 'task_0123456789abcdef0123'

function ok<T>(data: T): Result<T> {
  return { status: 'ok', data, fetchedAt: Date.now() }
}

function stream(name: LogStream['stream'], content: string, attemptId: string): LogStream {
  return {
    stream: name,
    source: 'final',
    status: 'ok',
    detail: null,
    key: `tenants/eng/tasks/${ID}/attempts/${attemptId}/logs/${name}.log`,
    uri: `gs://swarm-artifacts-example-project/tenants/eng/tasks/${ID}/attempts/${attemptId}/logs/${name}.log`,
    content,
    total_bytes: content.length,
    offset: 0,
    returned_bytes: content.length,
    next_offset: null,
    truncated: false,
    redacted: false,
    redaction_count: 0,
    tail_window: null,
    object_updated_at: new Date().toISOString(),
    age_seconds: 3,
  }
}

function logsOf(attemptId: string): TaskLogs {
  return {
    task_id: ID,
    tenant_id: 'eng',
    attempt_id: attemptId,
    attempt: {
      status: 'latest',
      known: true,
      generation: Number(attemptId.replace('att_', '')),
      created_at: new Date(Date.now() - 60_000).toISOString(),
      completed_at: null,
      exit_code: null,
    },
    read_at: new Date().toISOString(),
    streams: [
      stream('stdout', `stdout of ${attemptId}\n`, attemptId),
      stream('stderr', `runner stderr of ${attemptId}\n`, attemptId),
      stream('agent_stderr', `agent stderr of ${attemptId}\n`, attemptId),
    ],
    prefix: `tenants/eng/tasks/${ID}/attempts/${attemptId}/`,
    redaction: { applied_at_read_time: true, rules: 12 },
  }
}

function running(over: Partial<Task> = {}): Task {
  return runTask({ id: ID, state: 'RUNNING', runner_profile: 'mock', attempt_count: 3, current_generation: 3, completed_at: null, ...over })
}

/** Three attempts, oldest first: attempt N is `att_N`, generation N. */
const ATTEMPTS = [1, 2, 3].map((n) => attempt(n, { attempt_id: `att_${n}`, task_id: ID, created_at: new Date(Date.UTC(2026, 10, n)).toISOString() }))

type Write = { view: string; push: boolean }

/** App's route for the inspector: a `work/running` view in state, every write recorded. */
function Routed({ start, writes, children }: Readonly<{ start: string; writes: Write[]; children: ReactNode }>) {
  const [view, setView] = useState(start)
  return (
    <RouteParamsProvider
      value={{
        routeKey: 'work/running',
        view,
        onView: (next, { push }) => {
          writes.push({ view: next, push })
          setView(next)
        },
        notice: null,
      }}
    >
      {children}
    </RouteParamsProvider>
  )
}

/** One of the Logs pane's four stream buttons, by the name a reader hears. */
const streamButton = (name: RegExp) => within(screen.getByRole('group', { name: 'Which log' })).getByRole('button', { name })

/** A finished transcript whose window starts mid-stream: both window buttons have a reason to be drawn. */
function midStream(): TaskTranscript {
  return {
    task_id: ID,
    tenant_id: 'eng',
    attempt_id: 'att_3',
    attempt: { status: 'latest', known: true, generation: 3, created_at: new Date(Date.now() - 40_000).toISOString(), completed_at: new Date().toISOString(), exit_code: 0 },
    read_at: new Date().toISOString(),
    stream: {
      stream: 'agent_stdout',
      source: 'final',
      status: 'ok',
      detail: null,
      uri: `gs://swarm-artifacts-example-project/tenants/eng/tasks/${ID}/attempts/att_3/final/agent_stdout.log`,
      object_updated_at: new Date().toISOString(),
      age_seconds: 30,
      total_bytes: 2000,
      offset: 1000,
      returned_bytes: 1000,
      next_offset: null,
      truncated: false,
      tail_window: null,
    },
    format: 'claude-stream-json',
    steps: [],
    complete: true,
    window_starts_mid_stream: true,
    skipped_lines: 0,
    answer_in_window: false,
    redaction: { applied_at_read_time: true, rules: 12 },
    redaction_count: 0,
  } as unknown as TaskTranscript
}

const last = (writes: Write[]): Write => writes[writes.length - 1]!
const params = (w: Write) => new URLSearchParams(w.view)

beforeEach(() => {
  localStorage.clear()
  resetListSnap()
  api.loadTask.mockResolvedValue(ok(running()))
  api.loadAgentRun.mockReturnValue(new Promise(() => {}))
  api.loadAttempts.mockResolvedValue(ok({ attempts: ATTEMPTS }))
  api.loadTranscript.mockResolvedValue({ status: 'error', error: { kind: 'not_found', httpStatus: 404, code: null, message: 'no transcript' } })
  api.loadTaskLogs.mockImplementation((_id: string, o: { attemptId?: string } = {}) => Promise.resolve(ok(logsOf(o.attemptId ?? 'att_3'))))
  api.loadChildren.mockReturnValue(new Promise(() => {}))
  api.loadCheckpoints.mockReturnValue(new Promise(() => {}))
})

afterEach(() => {
  delete document.documentElement.dataset.agentList
  window.history.replaceState(null, '', '/')
})

describe('row 12: the pane tabs are links', () => {
  it("each tab is an <a> to its pane's /agents path with the list's keys, and a plain click calls go", async () => {
    const go = vi.fn()
    render(
      <Routed start="profile=mock&agent.q=boom" writes={[]}>
        <div className="app has-inspector">
          <AgentSplit taskId={ID} pane="logs" artifact={null} closeTo="work/running/live" go={go} base={`work/task/${ID}`} />
        </div>
      </Routed>,
    )
    const strip = await screen.findByRole('tablist', { name: 'Agent panes' })
    await waitFor(() => expect(within(strip).getAllByRole('tab').length).toBeGreaterThan(3))
    const tabs = within(strip).getAllByRole('tab')
    for (const t of tabs) expect(t.tagName, `${t.textContent} is not a link`).toBe('A')
    const byName = (name: RegExp) => tabs.find((t) => name.test(t.textContent ?? ''))!
    // The list's keys ride; the pane's own (`agent.q`) do not.
    expect(byName(/^Details/).getAttribute('href')).toBe(`/agents/live/${ID}?profile=mock`)
    expect(byName(/^Logs/).getAttribute('href')).toBe(`/agents/live/${ID}/logs?profile=mock`)
    const attempts = byName(/^Attempts/)
    expect(attempts.getAttribute('href')).toBe(`/agents/live/${ID}/attempts?profile=mock`)
    expect(byName(/^Logs/).getAttribute('aria-selected')).toBe('true')

    // A cmd-click is the browser's: no route change here.
    fireEvent.click(attempts, { metaKey: true })
    expect(go).not.toHaveBeenCalled()
    // A plain click is the router's, with that pane.
    fireEvent.click(attempts)
    expect(go).toHaveBeenCalledWith(`work/task/${ID}/attempts`)
  })
})

describe('rows 13 and 14: the Logs pane reads and writes agent.*', () => {
  it('agent.stream=stderr&agent.attempt=2 reads and shows attempt 2’s stderr', async () => {
    render(
      <Routed start="agent.stream=stderr&agent.attempt=2" writes={[]}>
        <AgentLogs task={running()} />
      </Routed>,
    )
    expect(await screen.findByText(/agent stderr of att_2/)).toBeTruthy()
    const asked = api.loadTaskLogs.mock.calls.map((c) => (c[1] as { attemptId?: string } | undefined)?.attemptId)
    expect(asked.length).toBeGreaterThan(0)
    // Never the latest first: the read waits for the attempts to name attempt 2.
    expect(asked.every((a) => a === 'att_2'), `read ${asked.join(', ')}`).toBe(true)
    expect(streamButton(/^Agent stderr/).getAttribute('aria-pressed')).toBe('true')
    expect(screen.queryByText('Attempt in this link not found.')).toBeNull()
  })

  it('choosing a stream or an attempt pushes; the search text and the window replace', async () => {
    const writes: Write[] = []
    render(
      <Routed start="agent.stream=stderr&agent.attempt=2" writes={writes}>
        <AgentLogs task={running()} />
      </Routed>,
    )
    await screen.findByText(/agent stderr of att_2/)

    fireEvent.click(streamButton(/^Agent stdout/))
    expect(last(writes).push).toBe(true)
    expect(params(last(writes)).get('agent.stream')).toBe('stdout')

    fireEvent.change(screen.getByRole('combobox', { name: 'Attempt, by generation' }), { target: { value: 'att_1' } })
    expect(last(writes).push).toBe(true)
    expect(params(last(writes)).get('agent.attempt')).toBe('1')
    // Attempt 1 is what is read now.
    await waitFor(() => expect(api.loadTaskLogs.mock.calls.some((c) => (c[1] as { attemptId?: string } | undefined)?.attemptId === 'att_1')).toBe(true))

    fireEvent.change(screen.getByRole('searchbox', { name: 'Search this window' }), { target: { value: 'boom' } })
    expect(last(writes).push).toBe(false)
    expect(params(last(writes)).get('agent.q')).toBe('boom')
    expect(screen.getByRole<HTMLInputElement>('searchbox', { name: 'Search this window' }).value).toBe('boom')
  })

  it('the from-start window is agent.from=start, written in place', async () => {
    const writes: Write[] = []
    const done = running({ state: 'SUCCEEDED', completed_at: new Date().toISOString() })
    api.loadTranscript.mockResolvedValue(ok(midStream()))
    render(
      <Routed start="agent.stream=transcript&agent.from=start" writes={writes}>
        <AgentLogs task={done} />
      </Routed>,
    )
    fireEvent.click(await screen.findByRole('button', { name: 'Read the newest window' }))
    expect(last(writes).push).toBe(false)
    expect(params(last(writes)).get('agent.from')).toBeNull()
    fireEvent.click(await screen.findByRole('button', { name: 'Read from the first window' }))
    expect(last(writes).push).toBe(false)
    expect(params(last(writes)).get('agent.from')).toBe('start')
  })

  it('an attempt the task does not have reads as the latest, with one notice', async () => {
    const writes: Write[] = []
    render(
      <Routed start="agent.stream=stderr&agent.attempt=9" writes={writes}>
        <AgentLogs task={running()} />
      </Routed>,
    )
    expect(await screen.findByText(/agent stderr of att_3/)).toBeTruthy()
    expect(screen.getAllByText('Attempt in this link not found.')).toHaveLength(1)
    await waitFor(() => expect(writes.length).toBeGreaterThan(0))
    expect(last(writes).push).toBe(false)
    expect(params(last(writes)).get('agent.attempt')).toBeNull()
    expect(params(last(writes)).get('agent.stream')).toBe('stderr')
  })
})

describe('rows 15 and 16: the open checkpoint and its file', () => {
  beforeEach(() => {
    api.loadCheckpoints.mockImplementation(actualApi.loadCheckpoints)
    api.loadAttempts.mockImplementation(actualApi.loadAttempts)
  })

  async function ckpt0002(): Promise<string> {
    const page = await actualApi.loadCheckpoints('task_fixture')
    if (page.status !== 'ok') throw new Error('no fixture checkpoints')
    const rec = page.data.checkpoints.find((c) => c.checkpoint_id === 'ckpt_0002')!
    return `${rec.attempt_id}/${rec.checkpoint_id}`
  }

  it('ckpt.open + ckpt.file open that checkpoint with the file selected; a file pick pushes; closing drops both', async () => {
    const open = await ckpt0002()
    const writes: Write[] = []
    render(
      <Routed start={`ckpt.open=${encodeURIComponent(open)}&ckpt.file=${encodeURIComponent('progress/step-0001.md')}`} writes={writes}>
        <RunFiles task={{ id: 'task_fixture' } as unknown as Task} />
      </Routed>,
    )
    const browser = await screen.findByRole('region', { name: 'Checkpoint ckpt_0002 files' })
    const viewer = await within(browser).findByRole('region', { name: 'Artifact progress/step-0001.md' })
    expect(await within(viewer).findByText(/Read the repository/)).toBeTruthy()

    fireEvent.click(within(browser).getByRole('button', { name: 'state.json' }))
    expect(last(writes).push).toBe(true)
    expect(params(last(writes)).get('ckpt.file')).toBe('state.json')
    expect(params(last(writes)).get('ckpt.open')).toBe(open)
    expect(await within(browser).findByRole('region', { name: 'Artifact state.json' })).toBeTruthy()

    fireEvent.click(within(browser).getByRole('button', { name: 'Close checkpoint files' }))
    expect(last(writes).push).toBe(true)
    expect(params(last(writes)).get('ckpt.open')).toBeNull()
    expect(params(last(writes)).get('ckpt.file')).toBeNull()
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Checkpoint ckpt_0002 files' })).toBeNull())
  })

  it('opening a checkpoint from its row pushes ckpt.open', async () => {
    const open = await ckpt0002()
    const writes: Write[] = []
    render(
      <Routed start="" writes={writes}>
        <RunFiles task={{ id: 'task_fixture' } as unknown as Task} />
      </Routed>,
    )
    const buttons = await screen.findAllByRole('button', { name: 'files' })
    fireEvent.click(buttons[0]!)
    expect(last(writes)).toEqual({ view: `ckpt.open=${encodeURIComponent(open)}`, push: true })
    expect(await screen.findByRole('region', { name: 'Checkpoint ckpt_0002 files' })).toBeTruthy()
  })

  it('the checkpoint browser with no route still selects and shows a file', async () => {
    render(<CheckpointBrowser taskId="task_fixture" attemptId="att_1" checkpointId="ckpt_0002" onClose={() => {}} />)
    fireEvent.click(await screen.findByRole('button', { name: 'step-0001.md' }))
    const viewer = await screen.findByRole('region', { name: 'Artifact progress/step-0001.md' })
    expect(await within(viewer).findByText(/Read the repository/)).toBeTruthy()
  })
})
