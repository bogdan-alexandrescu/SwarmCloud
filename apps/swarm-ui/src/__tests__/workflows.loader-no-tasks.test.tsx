/**
 * ONE WORKFLOW'S READ WITH NO `tasks` KEY STILL DRAWS THE WORKFLOW.
 *
 * `loadWorkflowPage` builds the page's task map from `GET /v1/workflows/{id}`
 * as `new Map((one.data.tasks ?? []).map(...))`. The `?? []` came in with an
 * automatic CI-fix round; the owner kept it and asked for it to be pinned. An
 * answer that carries the workflow but no `tasks` list (a workflow whose steps
 * have no tasks yet, or a server that omits the empty list) must open the
 * page on that workflow, its steps drawn unjoined, never throw.
 *
 * MUTATION: drop `?? []` in `loadWorkflowPage` and both cases turn red: the
 * loader rejects with a TypeError and the page never draws the workflow.
 */
import { render, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Result } from '../fetch'
import type { Workflow, WorkflowStep } from '../types'

const api = vi.hoisted(() => ({
  loadWorkflowBoard: vi.fn(),
  loadWorkflow: vi.fn(),
}))

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  return { ...actual, ...api }
})

const { loadWorkflowPage, WorkflowsScreen } = await import('../Workflows')

const WF = 'wf_notasks00000000000000'
const T0 = Date.parse('2026-12-01T10:00:00.000Z')
const iso = (ms: number) => new Date(T0 + ms).toISOString()

function ok<T>(data: T): Result<T> {
  return { status: 'ok', data, fetchedAt: Date.now() }
}

function step(step_id: string, depends_on: string[]): WorkflowStep {
  return { step_id, runner_profile: 'claude-code', resource_class: 'standard', depends_on, input_from: {}, task_id: null }
}

function workflow(): Workflow {
  return {
    workflow_id: WF, state: 'RUNNING', tenant_id: 'eng', stored_state: 'RUNNING', state_source: 'derived',
    created_at: iso(-900_000), updated_at: iso(-60_000), submitted_by: 'alice@example.com', priority: 0,
    on_step_failure: 'FAIL_WORKFLOW', cancel_requested: false,
    steps: [step('plan', []), step('build', ['plan'])],
  } as unknown as Workflow
}

beforeEach(() => {
  // The workflow's own read answers with NO `tasks` key at all.
  api.loadWorkflow.mockResolvedValue(ok({ workflow: workflow() }))
  // The board around it lands too, so the page's later join runs over the
  // map the loader built.
  api.loadWorkflowBoard.mockResolvedValue(ok({ workflows: [], taskById: new Map(), statesDetail: null }))
})

afterEach(() => {
  window.history.replaceState(null, '', '/')
})

describe('a workflow read with no tasks key', () => {
  it('loads the workflow with an empty task map', async () => {
    const r = await loadWorkflowPage(WF)
    expect(r.status).toBe('ok')
    const data = (r as { data: { workflows: Workflow[]; taskById: Map<string, unknown> | null } }).data
    expect(data.workflows.map((w) => w.workflow_id)).toEqual([WF])
    expect(data.taskById).toBeInstanceOf(Map)
    expect(data.taskById?.size).toBe(0)
  })

  it('draws the workflow and its steps', async () => {
    const { container } = render(<WorkflowsScreen view={`wf=${WF}`} />)
    await waitFor(() => expect(container.querySelector('.sg [data-step="build"]')).not.toBeNull())
    expect(container.querySelector('.sg [data-step="plan"]')).not.toBeNull()
    expect(container.textContent).toContain(WF)
  })
})
