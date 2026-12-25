/* eslint-disable testing-library/no-node-access -- rows are read by their ids and data attributes, as the screens' own tests do */
/**
 * ADMIN'S THREE SMALL FILTERS ON THE ADDRESS (issue 527 requirements 4, 8 and
 * 9, epic 529): Admin › Plugins' scope (`?scope=`), Pool limits' filter text
 * (`?q=`) and Workspaces' order (`?order=name`). Each screen, inside a
 * RouteParamsProvider standing in for App's route:
 *
 *   * opens on the address's value;
 *   * writes a change through the route IN PLACE (push false);
 *   * an enumerated key's bad value reads as its fallback and is said once;
 *
 * and, mounted with no provider, its control still works (local state).
 *
 * BREAK IT: keep a filter in useState -> the opens-on cases fail; push a
 * filter -> the push-false checks fail; read with useRouteParam rather than
 * useRouteParamOrLocal -> the mounted-alone cases fail.
 *
 * Stubbed fetch only; no network, no credentials. Placeholders only.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useState, type ReactNode } from 'react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

type Json = Record<string, unknown>

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

// ------------------------------------------------------------- fixtures

const SHA = 'ab'.repeat(32)
const COMMIT = 'cd'.repeat(20)

function install(over: Json): Json {
  return {
    install_id: 'p-0123456789ab', name: 'review-kit', display_name: 'review-kit', scope: 'platform', tenant_id: null, built_in: false, state: 'active',
    source: { kind: 'github', repository: 'example-org/example-repo', ref: 'v1.2.0', commit: COMMIT, subdir: '' },
    current_version: 'v-0123456789ab', version: '1.2.0', description: 'Reviews a change.', runnable_sha256: SHA, hosts: [],
    components: { skills: 3, commands: 1, agents: 0, hooks: 2, mcp_servers: 1 }, removable: true, updatable: true,
    updated_at: '2026-11-06T10:00:00+00:00', updated_by: 'ann@example.com',
    ...over,
  }
}

const CATALOGUE: Json = {
  scope: 'platform',
  built_in: [{
    install_id: 'builtin:kit', name: 'kit', display_name: 'kit', scope: 'platform', tenant_id: null, built_in: true, state: 'active',
    source: { kind: 'image' }, current_version: null, version: '1.0.0', runner_profiles: ['claude-code'],
    skills: { unattended: ['review'], planner: ['plan'] }, hosts: [], removable: false, updatable: false,
  }],
  installs: [install({})],
  workspace_installs: [install({ install_id: 'w-0123456789ab', name: 'rules-gate', display_name: 'rules-gate', scope: 'workspace', tenant_id: 'ws_a', source: { kind: 'upload', filename: 'rules-gate.tar.gz', commit: 'upload' } })],
  limits: { max_packed_bytes: 1048576, max_unpacked_bytes: 1048576, max_files: 100, max_expansion_ratio: 10 },
  can_install: false,
}

const pool = (name: string): Json => ({
  name, hard_limit: 10, adaptive_target: null, quota_derived_limit: null, effective_limit: 10,
  active: 2, available: 8, enabled: true, updated_at: '2026-09-25T10:00:00Z',
})
const CAPACITY: Json = {
  pools: [pool('global'), pool('tenant:ws_a'), pool('tenant:ws_b'), pool('resource:gpu'), pool('resource:standard')],
  runner_profiles: { 'claude-code': { resource_class: 'standard', backend: 'cloudrun', provider: 'anthropic', units: 1, pools: ['global', 'resource:standard'] } },
  tenant_id: 'ws_a',
  generated_at: '2026-09-25T10:00:00Z',
}

const ME: Json = {
  tenant: { tenant_id: 'u-ann', kind: 'user', display_name: 'Your workspace' },
  principal: { email: 'ann@example.com', domain: 'example.com', groups: [], is_admin: false },
  environment: 'dev',
  environment_declared: true,
}
const group = (id: string): Json => ({ tenant_id: id, display_name: `${id}@example.com`, kind: 'group', via: 'member', role: { name: 'admin', source: 'override' } })
const MINE: Json[] = [
  { tenant_id: 'u-ann', display_name: 'ann@example.com', kind: 'user', via: 'personal', role: { name: 'admin', source: 'personal' } },
  group('ws_b'), group('ws_a'), group('ws_z'),
]
const step = (name: string, state: string): Json => ({ step: name, state, code: null, copy: null, checked_at: null, evidence: {}, issues: [] })
const SECRETS_NONE: Json = { needed: 0, done: true, items: [], sources: { mcp_servers: { needed: 0, reason: null }, qa_targets: { needed: 0, reason: null }, provider_key: { needed: 0, reason: null } } }
/** A group workspace's setup read with `done` of its four steps done. */
const setup = (tenant: string, done: number): Json => ({
  tenant_id: tenant, user: 'ann@example.com', user_hash: 'h', derived_at: '2026-10-25T09:00:00Z',
  steps: [step('github_connected', 'done'), step('repos_chosen', done >= 2 ? 'done' : 'todo')],
  next_step: null, complete: false, source: 'derived',
  config_setup: {
    secrets: done >= 3 ? SECRETS_NONE : { ...SECRETS_NONE, needed: 1, done: false },
    people: { applies: true, done: done >= 4, holders: done >= 4 ? 2 : 0, admins: 0, pending: null, reason: null, pending_reason: 'n' },
  },
})
const SETUPS: Record<string, Json> = { ws_a: setup('ws_a', 4), ws_b: setup('ws_b', 3), ws_z: setup('ws_z', 1) }

function urlOf(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input
  return input instanceof URL ? input.href : input.url
}

function api(): void {
  globalThis.fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = urlOf(input)
    const tenant = new Headers(init?.headers).get('X-Swarm-Tenant') ?? ''
    if (url.startsWith('/v1/admin/plugin-catalogue')) return Promise.resolve(json(CATALOGUE))
    if (url.startsWith('/v1/capacity')) return Promise.resolve(json(CAPACITY))
    if (url.includes('/v1/tenants/mine')) return Promise.resolve(json(MINE))
    if (url.includes('/v1/tenants/me')) return Promise.resolve(json(ME))
    if (url.includes('/v1/onboarding')) {
      const s = SETUPS[tenant]
      return Promise.resolve(s === undefined ? json({ code: 'tenant_not_member', message: 'not a member' }, 403) : json(s))
    }
    return Promise.resolve(json({ detail: 'Not Found' }, 404))
  })
}

/** Stub `matchMedia` as a phone, so Pool limits draws its filter box. */
function phone(): void {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('560'),
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  }))
}

// ------------------------------------------------------------- the modules, live, once

type Mods = {
  plugins: typeof import('../AdminPlugins')
  limits: typeof import('../AdminSettings')
  wya: typeof import('../WorkspacesYouAdmin')
  rp: typeof import('../routeParam')
}
let mods: Mods

beforeAll(async () => {
  vi.stubEnv('VITE_LIVE', '1')
  vi.resetModules()
  const [plugins, limits, wya, rp] = await Promise.all([import('../AdminPlugins'), import('../AdminSettings'), import('../WorkspacesYouAdmin'), import('../routeParam')])
  mods = { plugins, limits, wya, rp }
}, 120_000)

afterEach(() => {
  vi.unstubAllGlobals()
})

type Write = { view: string; push: boolean }

/** App's route, as far as a screen sees it: the view, and what it was told to write. */
function routed(routeKey: string, initial: string, children: ReactNode): Write[] {
  const writes: Write[] = []
  const { RouteParamsProvider } = mods.rp
  function Route() {
    const [view, setView] = useState(initial)
    return (
      <RouteParamsProvider
        value={{
          routeKey,
          view,
          notice: null,
          onView: (next, opts) => {
            writes.push({ view: next, push: opts.push })
            setView(next)
          },
        }}
      >
        {children}
      </RouteParamsProvider>
    )
  }
  render(<Route />)
  return writes
}

const notices = () => [...document.querySelectorAll('[role="status"]')].map((e) => (e.textContent ?? '').trim()).filter((t) => t.startsWith('Ignored '))

// ------------------------------------------------------------- Admin › Plugins

const cards = async () => {
  const list = await screen.findByRole('list', { name: 'Plugins' })
  return within(list).getAllByRole('listitem').map((li) => li.getAttribute('aria-label'))
}
const scopeButton = (name: RegExp) => screen.getByRole('button', { name })

describe('Admin › Plugins: ?scope=', () => {
  it('opens on the address’s scope and writes a change in place', async () => {
    api()
    const writes = routed('admin/plugins', 'scope=platform', <mods.plugins.AdminPluginsScreen />)
    await waitFor(async () => expect(await cards()).toEqual(['review-kit']))
    expect(scopeButton(/^Platform/).getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(scopeButton(/^Workspace/))
    await waitFor(async () => expect(await cards()).toEqual(['rules-gate']))
    expect(writes).toEqual([{ view: 'scope=workspace', push: false }])
    fireEvent.click(scopeButton(/^All/))
    await waitFor(async () => expect(await cards()).toEqual(['kit', 'review-kit', 'rules-gate']))
    expect(writes[1]).toEqual({ view: '', push: false })
    expect(notices()).toEqual([])
  })

  it('a scope it does not take reads as All, said once', async () => {
    api()
    routed('admin/plugins', 'scope=bogus', <mods.plugins.AdminPluginsScreen />)
    await waitFor(async () => expect(await cards()).toEqual(['kit', 'review-kit', 'rules-gate']))
    expect(notices()).toEqual(['Ignored scope=bogus'])
  })

  it('mounted alone, the filter still works', async () => {
    api()
    render(<mods.plugins.AdminPluginsScreen />)
    await waitFor(async () => expect(await cards()).toHaveLength(3))
    fireEvent.click(scopeButton(/^Workspace/))
    await waitFor(async () => expect(await cards()).toEqual(['rules-gate']))
  })
})

// ------------------------------------------------------------- Pool limits

const rowIds = () => [...document.querySelectorAll('tbody tr[id^="limit-"]')].map((tr) => tr.id)
const box = () => screen.getByRole<HTMLInputElement>('searchbox', { name: /filter pools/i })
const limitsDrawn = () => waitFor(() => expect(document.querySelector('tr[id^="limit-"]')).not.toBeNull(), { timeout: 10_000 })

describe('Pool limits: ?q=', () => {
  it('opens on the address’s filter text and writes typing in place, ?pool= untouched', async () => {
    api()
    phone()
    const writes = routed('admin/limits', 'pool=global&q=gpu', <mods.limits.AdminSettingsScreen />)
    await limitsDrawn()
    await waitFor(() => expect(box().value).toBe('gpu'))
    expect(rowIds()).toEqual(['limit-resource:gpu'])
    fireEvent.change(box(), { target: { value: 'ws_' } })
    await waitFor(() => expect(rowIds().sort((a, b) => a.localeCompare(b))).toEqual(['limit-tenant:ws_a', 'limit-tenant:ws_b']))
    expect(writes).toEqual([{ view: 'pool=global&q=ws_', push: false }])
    fireEvent.change(box(), { target: { value: '' } })
    expect(writes[1]).toEqual({ view: 'pool=global', push: false })
    await waitFor(() => expect(rowIds()).toHaveLength(5))
  })

  it('mounted alone, the filter still works', async () => {
    api()
    phone()
    render(<mods.limits.AdminSettingsScreen />)
    await limitsDrawn()
    fireEvent.change(box(), { target: { value: 'gpu' } })
    await waitFor(() => expect(rowIds()).toEqual(['limit-resource:gpu']))
  })
})

// ------------------------------------------------------------- Admin › Workspaces

const go = vi.fn()
const ids = () => [...document.querySelectorAll<HTMLElement>('.wya-row:not(.is-personal)')].map((r) => r.getAttribute('data-tenant'))
const measured = () => waitFor(() => expect(document.querySelectorAll('.wya-row:not(.is-personal) .cfg-progress')).toHaveLength(3), { timeout: 10_000 })

describe('Admin › Workspaces: ?order=name', () => {
  it('opens A to Z on the address’s order and writes Furthest behind in place, as the bare address', async () => {
    api()
    const writes = routed('admin/workspaces', 'order=name', <mods.wya.WorkspacesYouAdminScreen go={go} />)
    await measured()
    expect(ids()).toEqual(['ws_a', 'ws_b', 'ws_z'])
    expect(screen.getByRole('button', { name: 'A to Z' }).getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(screen.getByRole('button', { name: 'Furthest behind first' }))
    await waitFor(() => expect(ids()).toEqual(['ws_z', 'ws_b', 'ws_a']))
    expect(writes).toEqual([{ view: '', push: false }])
    fireEvent.click(screen.getByRole('button', { name: 'A to Z' }))
    expect(writes[1]).toEqual({ view: 'order=name', push: false })
    await waitFor(() => expect(ids()).toEqual(['ws_a', 'ws_b', 'ws_z']))
  })

  it('an order it does not take reads as Furthest behind, said once', async () => {
    api()
    routed('admin/workspaces', 'order=bogus', <mods.wya.WorkspacesYouAdminScreen go={go} />)
    await measured()
    expect(ids()).toEqual(['ws_z', 'ws_b', 'ws_a'])
    expect(notices()).toEqual(['Ignored order=bogus'])
  })

  it('mounted alone, the order still switches', async () => {
    api()
    render(<mods.wya.WorkspacesYouAdminScreen go={go} />)
    await measured()
    expect(ids()).toEqual(['ws_z', 'ws_b', 'ws_a'])
    fireEvent.click(screen.getByRole('button', { name: 'A to Z' }))
    await waitFor(() => expect(ids()).toEqual(['ws_a', 'ws_b', 'ws_z']))
  })
})
