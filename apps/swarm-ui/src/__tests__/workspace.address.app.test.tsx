/* eslint-disable testing-library/no-node-access -- the switcher, its rows and the workspace page are read by their classes, as tenant.switcher.test.tsx does */
/**
 * THE SELECTED WORKSPACE IS PART OF THE ADDRESS (issue 521, step 2; owner's
 * decisions 2026-11-29), mounting the whole App over a stubbed API:
 *
 *   * a scoped page's `?workspace=<id>` wins over the tab's remembered pick:
 *     its reads carry that X-Swarm-Tenant, the switcher names it, the bar keeps it;
 *   * an address naming none is rewritten IN PLACE to name the remembered or
 *     default workspace (no history entry; no pick stored for a default);
 *   * a switch from the switcher PUSHES, and Back returns to the previous
 *     workspace's address and reads;
 *   * a workspace the reader is not in: ONE notice, the default named, in place;
 *   * Help, Settings › Profile and Admin's platform pages never gain the key;
 *   * /admin/workspaces/<tenant> views its workspace without storing a pick,
 *     and a refused one lands on the Workspaces list in place;
 *   * the Submit form keeps its draft across a switch, which still pushes.
 *
 * Stubbed fetch only; no network, no credentials.
 */
// eslint-disable-next-line testing-library/no-manual-cleanup -- (e) unmounts mid-test to remount over the same history
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { issueRun, task } from './runfixture'
import { DEFAULT_CARRIER, DEFAULT_STRATEGY } from '../types'

type Json = Record<string, unknown>

const HEADER = 'X-Swarm-Tenant'
const PREF = 'swarm.tenant'
const DEFAULT = 'u-ana'
const NOT_FOUND = 'Workspace in this link not found.'

const MINE: Json[] = [
  { tenant_id: DEFAULT, display_name: 'ana.b@example.com', kind: 'user', via: 'personal', role: { name: 'admin', source: 'personal' } },
  { tenant_id: 'eng', display_name: 'eng@example.com', kind: 'group', via: 'member', role: { name: 'admin', source: 'override' } },
  { tenant_id: 'ops', display_name: 'ops@example.com', kind: 'group', via: 'member', role: { name: 'admin', source: 'override' } },
]
const NAMES: Record<string, string> = { [DEFAULT]: 'Your workspace', eng: 'Engineering', ops: 'Operations' }

function me(id: string): Json {
  return {
    tenant: { tenant_id: id, kind: id === DEFAULT ? 'user' : 'group', display_name: NAMES[id] },
    principal: { email: 'ana.b@example.com', domain: 'example.com', groups: [], is_admin: false },
    environment: 'dev',
    environment_declared: true,
  }
}

/** `/v1/capacity` as the Submit form reads it: one runner profile over three pools. */
const admission = { units: 1, headroom: 4, basis: 'measured', blockers: [], binding: [], counterfactual: [], complete: true, unread: [], uncapped: [] }
const pool = (name: string) => ({
  name, hard_limit: 10, adaptive_target: null, quota_derived_limit: null, effective_limit: 10,
  active: 2, available: 8, enabled: true, updated_at: '2026-10-02T10:00:00Z',
})
const capacity = (tenant: string) => ({
  pools: [pool('global'), pool(`tenant:${tenant}`), pool('resource:standard')],
  runner_profiles: {
    'claude-code': { resource_class: 'standard', backend: 'CLOUD_RUN_JOB', provider: 'anthropic', units: 1, pools: ['global', `tenant:${tenant}`, 'resource:standard'], admission },
  },
  tenant_id: tenant,
  generated_at: '2026-10-02T10:00:00Z',
})

/**
 * `GET /v1/workflows/{id}` as swarm-api serves it (`get_workflow`,
 * routes/workflows.py; `WorkflowEnvelope`, wire_types.py): the workflow, its
 * step tasks -- always a list -- and its dispatch. The page's own read
 * (Workflows.tsx `loadWorkflowPage`) joins `tasks` by id, so a fake without
 * them is a shape the API never sends.
 */
const WF = 'wf_1'
const stepTask = (tenant: string) => task({ id: 'task_wf_1_plan', tenant_id: tenant, workflow_id: WF, step_id: 'plan' })
const workflowRow = (tenant: string) => ({
  workflow_id: WF, state: 'SUCCEEDED', tenant_id: tenant, stored_state: 'SUCCEEDED', state_source: 'derived',
  rollup: { state: 'SUCCEEDED', complete: true, reason: null, counts: { SUCCEEDED: 1 }, unreadable_steps: [], unstarted_steps: [], steps_read: 1 },
  created_at: '2026-10-02T09:00:00Z', updated_at: '2026-10-02T09:30:00Z', submitted_by: 'ana.b@example.com',
  paused: false, paused_at: null, paused_by: null, priority: 0, on_step_failure: 'FAIL_WORKFLOW', cancel_requested: false,
  links: { console: null },
  steps: [{
    step_id: 'plan', runner_profile: 'claude-code', resource_class: 'standard', depends_on: [], input_from: {},
    timeout_seconds: null, max_turns: null, task_id: 'task_wf_1_plan',
    model_class: 'opus', model_class_defaulted: true, budget: null, links: { console: null }, waiting: null,
    // `step_task_summary`: get_workflow passes the attempt totals, so every read step carries one.
    task_summary: {
      state: 'SUCCEEDED', title: null, unit: null, started_at: null, completed_at: null,
      attempts: 1, attempts_with_cost: 0, cost_usd_total: null, cost_incomplete: true,
      duration_s_total: null, duration_incomplete: true, first_started_at: null,
      last_attempt_cost_usd: null, last_attempt_duration_s: null, attempts_read: 'ok',
      last_error_line: null,
      needs: {
        park_reason: null, next_eligible_at: null, updated_at: null, human_wait: null, owner_questions: null,
        question_wait: false, questions: [], questions_unread: [], question_text_digests: null,
        pull_request: null, plugin_ask: null,
      },
    },
  }],
})
/** `workflow_dispatch(page.items)`: always an object, never null; its defaults are DEFAULT_STRATEGY / DEFAULT_CARRIER (types.ts). */
const workflowEnvelope = (tenant: string) => ({
  workflow: workflowRow(tenant),
  tasks: [stepTask(tenant)],
  dispatch: { strategy: DEFAULT_STRATEGY, carrier: DEFAULT_CARRIER, integrator_task_id: null },
})
/** `GET /v1/workflows?limit=..` (`list_workflows`): the page reads the workflows around it once it is up. */
const workflowList = (tenant: string) => ({ workflows: [workflowRow(tenant)], next_page_token: null, tenant_id: tenant })

/**
 * `GET /v1/tasks/digests?ids=..&include=..` (`list_digests`,
 * routes/tasks.py): one row per asked id the tenant holds, with `entered_at`
 * and `usage` (`step_usage`) only when `include` names them.
 */
function digests(url: string, tenant: string) {
  const q = new URL(url, 'http://x').searchParams
  const parts = (q.get('include') ?? 'entered,usage').split(',')
  const held = stepTask(tenant)
  const rows = (q.get('ids') ?? '').split(',').filter((id) => id === held.id).map((id) => ({
    task_id: id,
    state: held.state,
    ...(parts.includes('entered') ? { entered_at: null } : {}),
    ...(parts.includes('usage')
      ? {
          usage: {
            attempts: 1, attempts_with_cost: 0, attempts_with_tokens: 0, checkpoints: 0, cost_usd: null,
            input_tokens: null, output_tokens: null, cache_read_input_tokens: null, cache_creation_input_tokens: null,
          },
          usage_read: 'ok',
        }
      : {}),
  }))
  return { tenant_id: tenant, read_at: '2026-10-02T10:00:00Z', digests: rows }
}

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

/** Whether `/v1/runs` answers one run, so the Runs list (and its own address write) is drawn. */
let listRuns = false

/** Every request: its path and the X-Swarm-Tenant it carried (null: none). */
type Call = { url: string; tenant: string | null }

/** The API: the caller is in DEFAULT, eng and ops; any other X-Swarm-Tenant is a 403 tenant_not_member. */
function api(): Call[] {
  const calls: Call[] = []
  globalThis.fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => Promise.resolve(answer(urlOf(input), init)))
  function answer(url: string, init?: RequestInit): Response {
    const tenant = new Headers(init?.headers).get(HEADER)
    calls.push({ url, tenant })
    if (tenant !== null && !MINE.some((m) => m.tenant_id === tenant)) {
      return json(403, { code: 'tenant_not_member', message: 'You are not a member of that workspace.' })
    }
    if (url.includes('/v1/tenants/mine')) return json(200, MINE)
    if (url.includes('/v1/tenants/me')) return json(200, me(tenant ?? DEFAULT))
    if (url.includes('/v1/capacity')) return json(200, capacity(tenant ?? DEFAULT))
    if (new URL(url, 'http://x').pathname === `/v1/workflows/${WF}`) return json(200, workflowEnvelope(tenant ?? DEFAULT))
    if (new URL(url, 'http://x').pathname === '/v1/tasks/digests') return json(200, digests(url, tenant ?? DEFAULT))
    if (new URL(url, 'http://x').pathname === '/v1/workflows') return json(200, workflowList(tenant ?? DEFAULT))
    if (url.includes('/v1/runs')) {
      const runs = listRuns ? [{ ...issueRun({ tenant_id: tenant ?? DEFAULT }), plan: undefined }] : []
      return json(200, { runs, next_page_token: null, tenant_id: tenant ?? DEFAULT })
    }
    return json(200, { pools: [] })
  }
  return calls
}

function urlOf(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input
  return input instanceof URL ? input.href : input.url
}

async function mount(path: string, opts: { pick?: string } = {}) {
  vi.stubEnv('VITE_LIVE', '1')
  // The previous case's lazy screen chunks settle before the graph is reset
  // (route.badlinks.test.tsx `freshAppGraph` says why: a reset mid-import hangs).
  await vi.dynamicImportSettled()
  vi.resetModules()
  if (opts.pick !== undefined) window.sessionStorage.setItem(PREF, opts.pick)
  const calls = api()
  const mod = await import('../App')
  const fetchMod = await import('../fetch')
  window.history.replaceState(null, '', path)
  render(<mod.App />)
  return { calls, mod, fetchMod }
}

const bar = () => window.location.pathname + window.location.search
const named = () => document.querySelector('.sk-tenant b')?.textContent ?? null
const notices = () => [...document.querySelectorAll('[role="status"]')].map((e) => (e.textContent ?? '').trim()).filter((t) => t === NOT_FOUND || t.startsWith('Ignored '))
const switcher = () => document.querySelector<HTMLButtonElement>('.sk-tenant .sk-tsw')
const rowFor = (name: string) => [...document.querySelectorAll<HTMLButtonElement>('.sk-tpop .sk-to')].find((b) => b.querySelector('b')?.textContent === name)

/** Let pending reads, effects and a queued popstate land. */
async function settle(ms = 60) {
  await act(async () => {
    await new Promise((r) => setTimeout(r, ms))
  })
}

async function back() {
  await act(async () => {
    window.history.back()
    await new Promise((r) => setTimeout(r, 60))
  })
}

/** Puts the bar at the end of history, so a push adds an entry rather than dropping forward ones. */
function freshHistory(path = '/help') {
  window.history.pushState(null, '', path)
}

async function choose(name: string) {
  await waitFor(() => expect(switcher()).not.toBeNull())
  fireEvent.click(switcher()!)
  await waitFor(() => expect(rowFor(name)).toBeDefined())
  fireEvent.click(rowFor(name)!)
  await settle()
}

afterEach(() => {
  cleanup()
  listRuns = false
  vi.unstubAllEnvs()
  window.sessionStorage.clear()
  window.localStorage.clear()
})

describe('the address wins over the remembered pick', () => {
  it('(a) /runs?workspace=eng with a stored ops reads eng, names eng and keeps the bar', async () => {
    freshHistory()
    const { calls } = await mount('/runs?workspace=eng', { pick: 'ops' })
    await waitFor(() => expect(named()).toBe('Engineering'))
    await settle()
    expect(calls.length).toBeGreaterThan(0)
    // MUTATION: drop the layout effect's chooseTenant -> the reads carry ops and this fails.
    expect(calls.filter((c) => c.tenant !== 'eng')).toEqual([])
    expect(bar()).toBe('/runs?workspace=eng')
    expect(notices()).toEqual([])
  })
})

describe('an address that names no workspace', () => {
  it('(b) names the stored pick in place, adding no history entry', async () => {
    freshHistory()
    const before = window.history.length
    await mount('/runs', { pick: 'ops' })
    await waitFor(() => expect(bar()).toBe('/runs?workspace=ops'))
    expect(window.history).toHaveLength(before)
  })

  it('(b) names the default once `me` answers, in place, and stores no pick', async () => {
    freshHistory()
    const before = window.history.length
    await mount('/runs')
    await waitFor(() => expect(bar()).toBe(`/runs?workspace=${DEFAULT}`))
    expect(window.history).toHaveLength(before)
    expect(window.sessionStorage.getItem(PREF)).toBeNull()
  })
})

describe('a switch from the switcher', () => {
  it('(c) pushes one entry naming it, and Back restores the previous address and reads', async () => {
    freshHistory()
    const { calls, fetchMod } = await mount('/runs?workspace=eng', { pick: 'eng' })
    await waitFor(() => expect(named()).toBe('Engineering'))
    await settle()
    const before = window.history.length
    await choose('ops')
    await waitFor(() => expect(bar()).toBe('/runs?workspace=ops'))
    await waitFor(() => expect(named()).toBe('Operations'))
    // MUTATION: replace instead of push -> the length is unchanged and this fails.
    expect(window.history).toHaveLength(before + 1)
    await settle()
    const mark = calls.length
    await back()
    await waitFor(() => expect(bar()).toBe('/runs?workspace=eng'))
    expect(fetchMod.chosenTenant()).toBe('eng')
    await waitFor(() => expect(named()).toBe('Engineering'))
    const after = calls.slice(mark)
    expect(after.length).toBeGreaterThan(0)
    expect(after.filter((c) => c.tenant !== 'eng')).toEqual([])
  })
})

describe('a workspace the reader is not in', () => {
  it('(d) says so once, names the default in place and adds no entry', async () => {
    freshHistory()
    const before = window.history.length
    await mount('/runs?workspace=nope')
    await waitFor(() => expect(bar()).toBe(`/runs?workspace=${DEFAULT}`))
    await waitFor(() => expect(notices()).toEqual([NOT_FOUND]))
    await settle()
    expect(notices()).toEqual([NOT_FOUND])
    expect(window.history).toHaveLength(before)
    expect(bar()).toBe(`/runs?workspace=${DEFAULT}`)
  })
})

describe('pages that are not workspace-scoped', () => {
  for (const path of ['/help', '/settings/profile', '/admin/limits']) {
    it(`(e) ${path} never gains workspace=`, async () => {
      await mount(path, { pick: 'eng' })
      await waitFor(() => expect(named()).toBe('Engineering'))
      await settle()
      expect(window.location.search).toBe('')
      expect(window.location.pathname).toBe(path)
    })
  }

  it('(e) /help?workspace=x is handled as any unknown key', async () => {
    await mount('/help?zz=x')
    await settle(200)
    const unknown = { bar: bar(), notices: notices() }
    cleanup()
    await mount('/help?workspace=x')
    await settle(200)
    expect({ bar: bar(), notices: notices().map((t) => t.replace('workspace=', 'zz=')) }).toEqual(unknown)
    expect(bar()).not.toContain('workspace=')
  })
})

describe('/admin/workspaces/<tenant>', () => {
  it('(f) draws that workspace without storing a pick, and Back reads the previous workspace again', async () => {
    freshHistory()
    const { calls, fetchMod } = await mount('/runs?workspace=eng')
    await waitFor(() => expect(named()).toBe('Engineering'))
    expect(window.sessionStorage.getItem(PREF)).toBe('eng')
    const a = document.createElement('a')
    a.setAttribute('href', '/admin/workspaces/ops')
    a.textContent = 'to ops'
    document.body.appendChild(a)
    fireEvent.click(a)
    a.remove()
    await waitFor(() => expect(window.location.pathname).toBe('/admin/workspaces/ops'))
    await waitFor(() => expect(document.querySelector('.wpg-page')).not.toBeNull(), { timeout: 10_000 })
    expect(fetchMod.chosenTenant()).toBe('ops')
    // MUTATION: keep chooseTenant(tenant) in WorkspacePageRoute -> the pick is ops and this fails.
    expect(window.sessionStorage.getItem(PREF)).toBe('eng')
    await settle()
    const mark = calls.length
    await back()
    await waitFor(() => expect(bar()).toBe('/runs?workspace=eng'))
    await waitFor(() => expect(named()).toBe('Engineering'))
    await settle()
    const after = calls.slice(mark)
    expect(after.length).toBeGreaterThan(0)
    expect(after.filter((c) => c.tenant !== 'eng')).toEqual([])
  })

  it('(g) a workspace the reader is not in lands on the list with one notice, in place, and Back leaves', async () => {
    window.history.pushState(null, '', '/help')
    window.history.pushState(null, '', '/admin/workspaces/nope')
    const before = window.history.length
    await mount('/admin/workspaces/nope')
    await waitFor(() => expect(bar()).toBe('/admin/workspaces'))
    await waitFor(() => expect(notices()).toEqual([NOT_FOUND]))
    await settle()
    expect(notices()).toEqual([NOT_FOUND])
    expect(window.history).toHaveLength(before)
    await back()
    await waitFor(() => expect(window.location.pathname).toBe('/help'))
  })
})

describe('the Submit form across a switch', () => {
  it('(h) keeps its draft and pushes', async () => {
    freshHistory()
    await mount('/submit/task?workspace=eng', { pick: 'eng' })
    await waitFor(() => expect(named()).toBe('Engineering'))
    // The repository the form will open its pull request against: typed, not yet sent.
    const repo = () => document.querySelector<HTMLInputElement>('#dsp-repo')
    await waitFor(() => expect(repo()).not.toBeNull(), { timeout: 10_000 })
    const draft = 'https://github.com/example-org/example-api.git'
    fireEvent.change(repo()!, { target: { value: draft } })
    expect(repo()!.value).toBe(draft)
    const before = window.history.length
    await choose('ops')
    await waitFor(() => expect(bar()).toBe('/submit/task?workspace=ops'))
    expect(window.history).toHaveLength(before + 1)
    // MUTATION: put the workspace in readsKey or canonical -> the page remounts and the draft is gone.
    expect(repo()?.value).toBe(draft)
  })
})

describe('the route and the key', () => {
  it('(i) a scoped page keeps its other keys: the route round-trips', async () => {
    const { mod, calls } = await mount('/workflows/wf_1?owner=me&workspace=eng', { pick: 'eng' })
    const r = mod.fromLocation()
    expect(r.workspace).toBe('eng')
    expect(r.view ?? '').not.toContain('workspace')
    expect(r.notice ?? null).toBeNull()
    await waitFor(() => expect(named()).toBe('Engineering'))
    // The page's own read and the board it then reads around itself both
    // land inside this case: its lazy chunk, `loadWorkflowPage` and
    // `useBoardAround` settle before cleanup, so no load outlives the test.
    const read = (path: string) => calls.some((c) => new URL(c.url, 'http://x').pathname === path)
    await waitFor(() => expect(read(`/v1/workflows/${WF}`)).toBe(true), { timeout: 10_000 })
    await waitFor(() => expect(document.querySelector('.wfp-skel-sum')).toBeNull(), { timeout: 10_000 })
    await waitFor(() => expect(read('/v1/workflows')).toBe(true), { timeout: 10_000 })
    await settle()
    expect(bar()).toBe('/workflows/wf_1?owner=me&workspace=eng')
    expect(notices()).toEqual([])
  })

  it('canonical and readsKey never hold the workspace', async () => {
    const { mod } = await mount('/runs?workspace=eng', { pick: 'eng' })
    const r = mod.fromLocation()
    expect(r.workspace).toBe('eng')
    expect(mod.canonical(r)).not.toContain('workspace')
    expect(mod.readsKey(r)).not.toContain('workspace')
    expect(mod.readsKey(r)).toBe(mod.readsKey({ ...r, workspace: 'ops' }))
  })
})

describe('the Runs list with a run on it', () => {
  // The list writes its own filters to the bar in place (Runs.tsx RunList);
  // that write must keep the workspace App named (review of issue 521).
  const row = () => document.querySelector<HTMLAnchorElement>('.rn-cut a')

  it('(j) /runs?workspace=eng keeps the key once the list draws, and its row links name eng', async () => {
    listRuns = true
    freshHistory()
    await mount('/runs?workspace=eng', { pick: 'ops' })
    await waitFor(() => expect(row()).not.toBeNull())
    await settle()
    // MUTATION: drop withWorkspace from RunList's write -> the bar is /runs and this fails.
    expect(bar()).toBe('/runs?workspace=eng')
    expect(row()!.getAttribute('href')).toBe('/runs/run_4c1e09d2?workspace=eng')
  })

  it('(j) bare /runs is named in place once the list draws', async () => {
    listRuns = true
    freshHistory()
    const before = window.history.length
    await mount('/runs', { pick: 'ops' })
    await waitFor(() => expect(row()).not.toBeNull())
    await settle()
    expect(bar()).toBe('/runs?workspace=ops')
    expect(window.history).toHaveLength(before)
  })

  it('(j) a switch on the list pushes one entry that stays, and Back returns to the previous workspace', async () => {
    listRuns = true
    freshHistory()
    await mount('/runs?workspace=eng', { pick: 'eng' })
    await waitFor(() => expect(row()).not.toBeNull())
    await settle()
    const before = window.history.length
    await choose('ops')
    await waitFor(() => expect(row()?.getAttribute('href')).toBe('/runs/run_4c1e09d2?workspace=ops'))
    await settle()
    expect(bar()).toBe('/runs?workspace=ops')
    expect(window.history).toHaveLength(before + 1)
    await back()
    await waitFor(() => expect(bar()).toBe('/runs?workspace=eng'))
    await waitFor(() => expect(named()).toBe('Engineering'))
  })
})
