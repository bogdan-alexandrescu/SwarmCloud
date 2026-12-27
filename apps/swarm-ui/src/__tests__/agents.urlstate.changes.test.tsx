// THE AGENT'S CHANGES PANE AND ITS ADDRESS (issue 522, rows 19 and 20).
//
// A link to `/changes/<file>` naming a file the loaded patch does not hold
// says so once, through AgentRouteContext.notFound('File') (the notice 'File
// in this link not found.' and the bar rewritten to /changes), and never
// while the patch is still being read. The patch window's byte offset is the
// route's `offset` key: a link opens that window, and `next window` writes it
// with replace. A non-numeric or negative offset reads as none.
//
// MUTATIONS, one per block: open the first file silently for an unknown one;
// call notFound before the patch has loaded, or on every render; keep the
// offset in local state; write it with push; read `offset=-1` as a window.

import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Result } from '../fetch'
import type { ArtifactContent, GitSummary, Task } from '../types'
import { attempt, task as runTask } from './runfixture'

const api = vi.hoisted(() => ({
  loadAttempts: vi.fn(),
  loadArtifactContent: vi.fn(),
}))

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  return { ...actual, ...api }
})

const { AgentChangesPane } = await import('../WorkflowChanges')
const { AgentRouteContext } = await import('../agentRoute')
const { RouteParamsProvider } = await import('../routeParam')

const ID = 'task_0123456789abcdef0123'
const PATCH_NAME = 'swarm-work.patch'

const PATCH = [
  'diff --git a/src/app/config.ts b/src/app/config.ts',
  'index 1111111..2222222 100644',
  '--- a/src/app/config.ts',
  '+++ b/src/app/config.ts',
  '@@ -1,2 +1,2 @@',
  ' export const region = 1',
  '-export const zone = 1',
  '+export const zone = 2',
  'diff --git a/docs/notes.md b/docs/notes.md',
  'new file mode 100644',
  'index 0000000..8888888',
  '--- /dev/null',
  '+++ b/docs/notes.md',
  '@@ -0,0 +1,1 @@',
  '+# Notes',
  '',
].join('\n')

function ok<T>(data: T): Result<T> {
  return { status: 'ok', data, fetchedAt: Date.now() }
}

function served(over: Partial<ArtifactContent> = {}): ArtifactContent {
  return {
    task_id: ID,
    tenant_id: 'eng',
    attempt_id: 'att_1',
    artifact: { name: PATCH_NAME, bytes: PATCH.length, uri: null },
    status: 'ok',
    detail: null,
    key: 'k',
    uri: null,
    content: PATCH,
    total_bytes: PATCH.length,
    offset: 0,
    returned_bytes: PATCH.length,
    next_offset: null,
    truncated: false,
    redacted: true,
    redaction_count: 0,
    redaction: { applied_at_read_time: true, rules: 9 },
    ...over,
  }
}

const GIT: GitSummary = { base: '9c4e0b2abcdef0', patch: PATCH_NAME }

function agent(): Task {
  return runTask({
    id: ID,
    state: 'SUCCEEDED',
    attempt_count: 1,
    result_summary: { git: GIT, artifacts: [{ name: PATCH_NAME, bytes: PATCH.length, uri: 'gs://b/p' }] },
  })
}

let writes: Array<{ view: string; push: boolean }>
let notFound: ReturnType<typeof vi.fn>

/** The pane under the route App gives it: the agent route's view, writer and not-found. */
function Pane({ start = '', file = null }: Readonly<{ start?: string; file?: string | null }>) {
  const [view, setView] = useState(start)
  return (
    <RouteParamsProvider
      value={{
        routeKey: 'work/running',
        view,
        notice: null,
        onView: (next, opts) => {
          writes.push({ view: next, push: opts.push })
          setView(next)
        },
      }}
    >
      <AgentRouteContext.Provider value={{ staged: null, notFound }}>
        <AgentChangesPane task={agent()} file={file} onFile={() => {}} />
      </AgentRouteContext.Provider>
      <output data-testid="view">{view}</output>
    </RouteParamsProvider>
  )
}

function openFile(): string | null {
  return screen.getByRole('region', { name: 'Diff lines' }).getAttribute('data-open-file')
}

beforeEach(() => {
  writes = []
  notFound = vi.fn()
  vi.stubGlobal('innerWidth', 1280)
  api.loadAttempts.mockResolvedValue(ok({ attempts: [attempt(1)] }))
  api.loadArtifactContent.mockResolvedValue(ok(served()))
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('a file the loaded patch does not hold', () => {
  it("calls notFound('File') once the patch has loaded, and not while it is loading", async () => {
    let release: (r: Result<ArtifactContent>) => void = () => {}
    api.loadArtifactContent.mockReturnValue(new Promise<Result<ArtifactContent>>((r) => (release = r)))
    render(<Pane file="src/nowhere.ts" />)
    await waitFor(() => expect(api.loadArtifactContent).toHaveBeenCalled())
    expect(screen.queryByRole('region', { name: 'Diff lines' })).toBeNull()
    expect(notFound).not.toHaveBeenCalled()
    release(ok(served()))
    await waitFor(() => expect(notFound).toHaveBeenCalledTimes(1))
    expect(notFound).toHaveBeenCalledWith('File')
    // Further renders (a typed filter) do not say it again.
    fireEvent.change(screen.getByRole('searchbox', { name: 'Filter files by path' }), { target: { value: 'doc' } })
    expect(notFound).toHaveBeenCalledTimes(1)
  })

  it('does not call it for a file the patch holds', async () => {
    render(<Pane file="docs/notes.md" />)
    await waitFor(() => expect(openFile()).toBe('docs/notes.md'))
    expect(notFound).not.toHaveBeenCalled()
  })
})

describe('the patch window offset is ?offset= (replace)', () => {
  it('offset=4096 requests that window, and next window writes offset with push false', async () => {
    api.loadArtifactContent.mockResolvedValue(
      ok(served({ offset: 4096, next_offset: 8192, truncated: true, total_bytes: 20_000, returned_bytes: PATCH.length })),
    )
    render(<Pane start="offset=4096" />)
    await waitFor(() => expect(api.loadArtifactContent).toHaveBeenCalledWith(ID, PATCH_NAME, { offset: 4096 }))
    const next = await screen.findByRole('button', { name: 'next window' })
    fireEvent.click(next)
    expect(new URLSearchParams(screen.getByTestId('view').textContent ?? '').get('offset')).toBe('8192')
    expect(writes).toEqual([{ view: 'offset=8192', push: false }])
    await waitFor(() => expect(api.loadArtifactContent).toHaveBeenLastCalledWith(ID, PATCH_NAME, { offset: 8192 }))
    fireEvent.click(await screen.findByRole('button', { name: 'first window' }))
    expect(screen.getByTestId('view').textContent).toBe('')
    expect(writes.every((w) => w.push === false)).toBe(true)
  })

  it.each(['abc', '-1', ''])('offset=%s reads as no window', async (raw) => {
    render(<Pane start={`offset=${raw}`} />)
    await waitFor(() => expect(api.loadArtifactContent).toHaveBeenCalled())
    expect(api.loadArtifactContent).toHaveBeenCalledWith(ID, PATCH_NAME)
  })
})

describe('opening another file keeps the viewer and its window', () => {
  it('carries diff.* and offset when only the Changes file changes, and drops them on leaving the file or the pane', async () => {
    const { carryView } = await import('../agentRoute')
    const at = { taskId: ID, taskPane: 'changes', file: 'a.ts', view: 'q=x&offset=4096&diff.filter=src&diff.view=split' }
    expect(carryView(at, { taskId: ID, taskPane: 'changes', file: 'b.ts' })).toBe('q=x&offset=4096&diff.filter=src&diff.view=split')
    expect(carryView(at, { taskId: ID, taskPane: 'changes', file: null })).toBe('q=x')
    expect(carryView(at, { taskId: ID, taskPane: 'logs' })).toBe('q=x')
    expect(carryView(at, { taskId: 'task_other', taskPane: 'changes', file: 'b.ts' })).toBe('q=x')
  })
})
