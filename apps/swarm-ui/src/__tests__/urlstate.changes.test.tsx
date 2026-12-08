// THE CHANGES MATRIX'S FILE ROWS ARE LINKS, AND A NAME IT CANNOT FIND IS SAID
// (issue 523, rows 5 and 6).
//
//   * Each file row is an <a href> to the page's own Changes address with the
//     step and the file, so it can be cmd-clicked or copied; a plain click
//     opens the file in place (onAt), a modified click is the browser's.
//   * A tab with no address of its own (local state) keeps a button.
//   * A file= the change set does not hold, or a step= no column names, draws
//     one 'File in this link not found.' (or 'Step ...') once the set has been
//     read, then the default: the first file, every step.
//
// MUTATIONS: render the row as a button again (the anchor test); drop the
// modifier check (the meta-click test); drop the not-found notice (its test).

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Result } from '../fetch'
import type { ArtifactContent, GitSummary, Task, Workflow, WorkflowStep } from '../types'
import { attempt, task as baseTask } from './runfixture'

const api = vi.hoisted(() => ({
  loadAttempts: vi.fn(),
  loadArtifactContent: vi.fn(),
  loadWorkflow: vi.fn(),
  loadWorkflowUsage: vi.fn(),
}))

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  return { ...actual, ...api }
})

const { WorkflowChangesTab } = await import('../WorkflowChanges')

const PATCH = 'swarm-work.patch'

function section(path: string): string {
  return [`diff --git a/${path} b/${path}`, `--- a/${path}`, `+++ b/${path}`, '@@ -1,1 +1,1 @@', '-a', '+b'].join('\n') + '\n'
}

type FileRow = NonNullable<GitSummary['files']>[number]
const fileRow = (path: string): FileRow => ({ path, old_path: null, status: 'M', insertions: 1, deletions: 1, binary: false })

const IMPL_GIT: GitSummary = { base: 'abc', patch: PATCH, files: [fileRow('src/app/one.ts'), fileRow('src/app/two.ts')] }
const FIX_GIT: GitSummary = { base: 'def', patch: PATCH, files: [fileRow('src/app/one.ts')] }
const PATCHES: Record<string, string> = { t_impl: section('src/app/one.ts') + section('src/app/two.ts'), t_fix: section('src/app/one.ts') }

function stepTask(id: string, git: GitSummary): Task {
  return baseTask({ id, state: 'SUCCEEDED', workflow_id: 'wf_one', result_summary: { git, artifacts: [{ name: PATCH, bytes: 100, uri: 'gs://b/p' }] } })
}

function step(step_id: string, task_id: string): WorkflowStep {
  return { step_id, runner_profile: 'claude-code', resource_class: 'standard', depends_on: [], input_from: {}, task_id }
}

const WF = {
  workflow_id: 'wf_one',
  state: 'SUCCEEDED',
  tenant_id: 'eng',
  stored_state: 'SUCCEEDED',
  created_at: '2026-10-08T10:00:00Z',
  updated_at: '2026-10-08T11:00:00Z',
  submitted_by: 'operator@example.com',
  priority: 0,
  on_step_failure: 'FAIL_WORKFLOW',
  cancel_requested: false,
  steps: [step('implement', 't_impl'), step('fix', 't_fix')],
} as Workflow
const TASKS = new Map([stepTask('t_impl', IMPL_GIT), stepTask('t_fix', FIX_GIT)].map((t) => [t.id, t]))

function ok<T>(data: T): Result<T> {
  return { status: 'ok', data, fetchedAt: Date.now() }
}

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

function Tab({ start, onAt }: Readonly<{ start: { step: string | null; file: string | null }; onAt: (at: { step: string | null; file: string | null }) => void }>) {
  const [at, setAt] = useState(start)
  return (
    <WorkflowChangesTab
      workflow={WF}
      taskById={TASKS}
      at={at}
      onAt={(next) => {
        onAt(next)
        setAt(next)
      }}
    />
  )
}

function table(): HTMLElement {
  return screen.getByRole('table', { name: 'Files by step' })
}

beforeEach(() => {
  vi.stubGlobal('innerWidth', 1280)
  api.loadAttempts.mockResolvedValue(ok({ attempts: [attempt(1)] }))
  api.loadArtifactContent.mockImplementation((id: string) => Promise.resolve(ok(served(id, PATCHES[id] ?? ''))))
  api.loadWorkflowUsage.mockReturnValue(new Promise(() => {}))
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('the matrix file rows are links (row 5)', () => {
  it('draws each file row as an anchor to the workflow’s Changes address with its step and file', async () => {
    render(<Tab start={{ step: null, file: null }} onAt={vi.fn()} />)
    const link = await waitFor(() => within(table()).getByRole('link', { name: 'src/app/two.ts' }))
    expect(link.tagName).toBe('A')
    expect(link.className).toMatch(/\bchg-mx-file\b/)
    const href = new URL(link.getAttribute('href')!, 'https://console.example')
    expect(href.pathname).toMatch(/\/workflows\/wf_one\/changes$/)
    expect(href.searchParams.get('file')).toBe('src/app/two.ts')
    // The open file (the first, by default) is the current one.
    expect(within(table()).getByRole('link', { name: 'src/app/one.ts' }).getAttribute('aria-current')).toBe('true')
    expect(link.getAttribute('aria-current')).toBeNull()
  })

  it('carries the step filter in the row’s href', async () => {
    render(<Tab start={{ step: 'fix', file: null }} onAt={vi.fn()} />)
    const link = await waitFor(() => within(table()).getByRole('link', { name: 'src/app/one.ts' }))
    const href = new URL(link.getAttribute('href')!, 'https://console.example')
    expect(href.searchParams.get('step')).toBe('fix')
  })

  it('opens the file in place on a plain click, and leaves a meta click to the browser', async () => {
    const onAt = vi.fn()
    render(<Tab start={{ step: null, file: null }} onAt={onAt} />)
    const link = await waitFor(() => within(table()).getByRole('link', { name: 'src/app/two.ts' }))
    // What the page left to the browser, seen at the window; then stopped there,
    // as jsdom cannot follow a link.
    const leftToBrowser: boolean[] = []
    const atWindow = (e: Event) => {
      leftToBrowser.push(!e.defaultPrevented)
      e.preventDefault()
    }
    window.addEventListener('click', atWindow)
    const meta = new MouseEvent('click', { bubbles: true, cancelable: true, metaKey: true, button: 0 })
    link.dispatchEvent(meta)
    window.removeEventListener('click', atWindow)
    expect(onAt, 'a meta click is the browser’s').not.toHaveBeenCalled()
    expect(leftToBrowser).toEqual([true])
    const plain = new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 })
    link.dispatchEvent(plain)
    expect(plain.defaultPrevented).toBe(true)
    expect(onAt).toHaveBeenLastCalledWith({ step: null, file: 'src/app/two.ts' })
  })

  it('keeps a button where the tab has no address of its own', async () => {
    render(<WorkflowChangesTab workflow={WF} taskById={TASKS} />)
    const button = await waitFor(() => within(table()).getByRole('button', { name: 'src/app/two.ts' }))
    fireEvent.click(button)
    await waitFor(() => expect(button.getAttribute('aria-pressed')).toBe('true'))
  })
})

describe('a name in the link the change set does not hold (row 6)', () => {
  it('says the file was not found, once, and opens the first file', async () => {
    render(<Tab start={{ step: null, file: 'src/app/gone.ts' }} onAt={vi.fn()} />)
    await screen.findByText('File in this link not found.')
    expect(screen.getAllByText('File in this link not found.')).toHaveLength(1)
    expect(screen.getByRole('region', { name: 'src/app/one.ts, by step' })).toBeTruthy()
  })

  it('says a step no column names was not found, and shows every step', async () => {
    render(<Tab start={{ step: 'nope', file: null }} onAt={vi.fn()} />)
    await screen.findByText('Step in this link not found.')
    // Every step's column, by its header.
    expect(within(table()).getByRole('columnheader', { name: /^implement/ })).toBeTruthy()
    expect(within(table()).getByRole('columnheader', { name: /^fix/ })).toBeTruthy()
  })

  it('says nothing for a file the set holds', async () => {
    render(<Tab start={{ step: null, file: 'src/app/two.ts' }} onAt={vi.fn()} />)
    await screen.findByRole('region', { name: 'src/app/two.ts, by step' })
    expect(screen.queryByText(/in this link not found/)).toBeNull()
  })

  it('says nothing while the change set is still being read', async () => {
    api.loadAttempts.mockReturnValue(new Promise(() => {}))
    render(<Tab start={{ step: null, file: 'src/app/gone.ts' }} onAt={vi.fn()} />)
    await screen.findByRole('table', { name: 'Files by step' })
    expect(screen.queryByText(/in this link not found/)).toBeNull()
  })
})
