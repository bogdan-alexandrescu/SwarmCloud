// HOLDERS' FILTERS ARE THE ROUTE'S ALONE, MOUNTED IN APP.
//
//   * the tenant chip replaces the history entry: three presses, then one
//     Back, leave Holders for the page it was reached from;
//   * the pool filter is read off the address and nowhere else: at
//     ?pool=x, 'All pools' draws every row, and a popstate back to ?pool=x
//     draws the list filtered to x again, the chip naming x;
//   * a ?tenant= no loaded row has draws every row and one notice 'Tenant in
//     this link not found.'; a tenant that is there draws none.
//
// BREAK IT: give `tenant` push in the registry -- Back stays on Holders. Keep
// a `cleared` flag beside the route's pool -- the popstate draws every row.
// Drop the notice from HolderTable -- the unknown tenant says nothing.
//
// Stubbed fetch only; no network, no credentials.

import { act, configure, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import type { LeasePage, LeaseRow } from '../types'
import { serve, visible } from './repofixture'
import { withoutWorkspace } from '../workspaceAddress'

const { ErrorBoundary } = await import('../ErrorBoundary')

// Holders' read starts once its lazy screen chunk has loaded: about 10s after
// the first mount on a busy runner, so waits here are 30s and a case 90s.
const SLOW_LOAD_WAIT = 30_000
vi.setConfig({ testTimeout: 90_000 })
beforeAll(() => {
  configure({ asyncUtilTimeout: SLOW_LOAD_WAIT })
  return () => {
    configure({ asyncUtilTimeout: 2000 })
  }
})

afterEach(() => {
  vi.unstubAllEnvs()
  localStorage.clear()
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})

function lease(n: number, pools: string[], tenant: string): LeaseRow {
  return {
    lease_id: `lease-${String(n).padStart(10, '0')}`,
    task_id: `task-${String(n).padStart(10, '0')}`,
    attempt_id: `att-${n}`,
    tenant_id: tenant,
    generation: 1,
    pools,
    units: 1,
    dispatch_state: 'DISPATCHED',
    created_at: '2026-12-06T09:00:00Z',
    dispatch_deadline: '2026-12-06T09:05:00Z',
    expires_at: '2026-12-06T11:00:00Z',
    heartbeat_at: '2026-12-06T09:59:00Z',
    released_at: null,
    release_reason: null,
    released: false,
    expired: false,
    dispatch_overdue: false,
    silent_seconds: 30,
    heartbeat_ever: true,
    last_error: null,
  }
}

function leasePage(): LeasePage {
  return {
    leases: [lease(1, ['global', 'x'], 'eng'), lease(2, ['global', 'y'], 'eng'), lease(3, ['global', 'x'], 'research'), lease(4, ['global', 'x'], 'eng')],
    thresholds: { heartbeat_grace_seconds: 90, lease_timeout_seconds: 120 },
    evaluated_at: '2026-12-06T10:00:00Z',
    active_only: true,
    tenant_id: null,
    units_held: 4,
    truncated: false,
    active_beyond_window: 0,
  } as unknown as LeasePage
}

function me() {
  return {
    tenant: { tenant_id: 'eng', kind: 'group', display_name: 'eng@example.com' },
    principal: { email: 'ana.b@example.com', domain: 'example.com', groups: [], is_admin: true },
    environment: 'dev',
    environment_declared: true,
  }
}

function capacity() {
  const pool = (name: string, active: number) => ({
    name, hard_limit: 10, adaptive_target: null, quota_derived_limit: null,
    effective_limit: 10, active, available: 10 - active, enabled: true, updated_at: '2026-12-06T10:00:00Z',
  })
  return { tenant_id: 'eng', generated_at: '2026-12-06T10:00:00Z', pools: [pool('global', 4), pool('x', 3), pool('y', 1)], runner_profiles: {} }
}

/** The modules the test worker is still evaluating (route.badlinks.test.tsx `importsInFlight`). */
function importsInFlight(): string[] {
  const worker = (globalThis as { __vitest_worker__?: { moduleCache?: Map<string, { promise?: unknown; evaluated?: boolean }> } }).__vitest_worker__
  if (worker?.moduleCache === undefined) throw new Error('importsInFlight: no vitest worker module cache to read')
  return [...worker.moduleCache.entries()].filter(([, m]) => m.promise !== undefined && m.evaluated !== true).map(([id]) => id)
}

/** A fresh App graph once the previous case's has settled (route.badlinks.test.tsx `freshAppGraph`). */
async function freshAppGraph(): Promise<void> {
  await vi.dynamicImportSettled()
  expect(importsInFlight(), 'a module import from the previous case is still in flight at vi.resetModules()').toEqual([])
  vi.resetModules()
}

/** App's module, loaded once for the file: every case mounts the same graph, so only the first pays its load. */
let appModule: typeof import('../App') | null = null

async function mountApp(path: string) {
  serve((_m, url) => {
    if (url.includes('/v1/tenants/mine')) return { status: 200, body: [] }
    if (url.includes('/v1/tenants/me')) return { status: 200, body: me() }
    if (url.includes('/v1/admin/leases')) return { status: 200, body: leasePage() }
    if (url.includes('/v1/capacity')) return { status: 200, body: capacity() }
    return null
  })
  vi.stubEnv('VITE_LIVE', '1')
  if (appModule === null) {
    await freshAppGraph()
    appModule = await import('../App')
  }
  window.history.replaceState(null, '', path)
  const mod = appModule
  render(
    <ErrorBoundary>
      <mod.App />
    </ErrorBoundary>,
  )
}

/** The task ids the Every holder table draws: its rows' task links, titled with the id. */
function drawn(): string[] {
  return screen
    .queryAllByRole('link')
    .map((a) => a.getAttribute('title') ?? '')
    .filter((t) => t.startsWith('task-'))
    .sort((a, b) => a.localeCompare(b))
}

function notices(): string[] {
  return Array.from(document.querySelectorAll('[role="status"]'))
    .map((el) => visible(el))
    .filter((t) => /^Ignored |in this link not found\.$/.test(t))
}

// The bar without `workspace=`, which every scoped page carries once the
// workspace in hand is known (issue 521); this file is about Holders' own keys.
const bar = () => window.location.pathname + withoutWorkspace(window.location.search)

/**
 * The in-app link whose href, without `workspace=`, is `href`: a link to a
 * scoped page names the workspace in hand too (issue 521, step 3).
 */
function linkTo(href: string): HTMLAnchorElement | null {
  // eslint-disable-next-line testing-library/no-node-access
  const all = [...document.querySelectorAll<HTMLAnchorElement>('a[href]')]
  return all.find((a) => {
    const h = a.getAttribute('href') ?? ''
    const q = h.indexOf('?')
    return (q === -1 ? h : h.slice(0, q) + withoutWorkspace(h.slice(q))) === href
  }) ?? null
}

/** Follow an in-app link from Pools, as a reader does: App's document click handler pushes it. */
async function followFromPools(href: string): Promise<void> {
  const link = await waitFor(() => {
    const a = linkTo(href)
    expect(a).not.toBeNull()
    return a!
  })
  fireEvent.click(link)
  await waitFor(() => expect(bar()).toBe(href))
  await screen.findByText('Every holder')
}

async function back(): Promise<void> {
  await act(async () => {
    window.history.back()
    await new Promise((r) => setTimeout(r, 50))
  })
}

describe('Holders\' tenant chip replaces the entry', () => {
  it('three chip presses, then one Back, leave Holders', async () => {
    // A push first puts the bar at the end of history, so the link below adds an entry.
    window.history.pushState(null, '', '/')
    await mountApp('/capacity/pools')
    await waitFor(() => expect(bar()).toBe('/capacity/pools'))
    // Pools is drawn: its rows' holders links are on the page.
    await waitFor(() => {
      expect(linkTo('/capacity/holders?pool=x')).not.toBeNull()
    })
    // Holders unfiltered, reached from Pools by an in-app link.
    const a = document.createElement('a')
    a.setAttribute('href', '/capacity/holders')
    a.textContent = 'to holders'
    document.body.appendChild(a)
    fireEvent.click(a)
    a.remove()
    await waitFor(() => expect(bar()).toBe('/capacity/holders'))
    await waitFor(() => expect(drawn()).toHaveLength(4))
    const length = window.history.length
    fireEvent.click(screen.getByRole('button', { name: 'research' }))
    await waitFor(() => expect(drawn()).toEqual(['task-0000000003']))
    fireEvent.click(screen.getByRole('button', { name: 'eng' }))
    await waitFor(() => expect(drawn()).toEqual(['task-0000000001', 'task-0000000002', 'task-0000000004']))
    fireEvent.click(screen.getByRole('button', { name: 'research' }))
    await waitFor(() => expect(bar()).toBe('/capacity/holders?tenant=research'))
    expect(window.history).toHaveLength(length)
    await back()
    await waitFor(() => expect(bar()).toBe('/capacity/pools'))
    await waitFor(() => expect(screen.queryByText('Every holder')).toBeNull())
  })
})

describe('Holders\' pool comes from the address alone', () => {
  it('at ?pool=x, All pools, then a popstate back to ?pool=x draws the list filtered to x', async () => {
    window.history.pushState(null, '', '/')
    await mountApp('/capacity/pools')
    await followFromPools('/capacity/holders?pool=x')
    await waitFor(() => expect(drawn()).toEqual(['task-0000000001', 'task-0000000003', 'task-0000000004']))
    fireEvent.click(screen.getByRole('button', { name: 'All pools' }))
    await waitFor(() => expect(drawn()).toHaveLength(4))
    expect(bar()).toBe('/capacity/holders')
    // eslint-disable-next-line testing-library/no-node-access
    expect(document.querySelector('.hold-pool')).toBeNull()
    // The browser's Back to the entry the link wrote: the bar holds it, then popstate.
    await act(async () => {
      window.history.replaceState(null, '', '/capacity/holders?pool=x')
      window.dispatchEvent(new PopStateEvent('popstate', { state: null }))
      await new Promise((r) => setTimeout(r, 50))
    })
    await waitFor(() => expect(drawn()).toEqual(['task-0000000001', 'task-0000000003', 'task-0000000004']))
    // eslint-disable-next-line testing-library/no-node-access
    const chip = document.querySelector('.hold-pool b')
    expect(chip?.getAttribute('title')).toBe('x')
    expect(visible(chip)).toBe('x')
  })
})

describe('a linked tenant with no rows', () => {
  it('/capacity/holders?tenant=nobody draws every row and one notice', async () => {
    await mountApp('/capacity/holders?tenant=nobody')
    await waitFor(() => expect(drawn()).toHaveLength(4))
    await waitFor(() => expect(notices()).toEqual(['Tenant in this link not found.']))
    expect(screen.getByRole('button', { name: 'All' }).getAttribute('aria-pressed')).toBe('true')
  })

  it('after the pool filter: ?pool=y&tenant=research says the tenant is not found there', async () => {
    await mountApp('/capacity/holders?pool=y&tenant=research')
    await waitFor(() => expect(drawn()).toEqual(['task-0000000002']))
    await waitFor(() => expect(notices()).toEqual(['Tenant in this link not found.']))
  })

  it('the notice goes when it is dismissed', async () => {
    await mountApp('/capacity/holders?tenant=nobody')
    await waitFor(() => expect(notices()).toEqual(['Tenant in this link not found.']))
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    await waitFor(() => expect(notices()).toEqual([]))
    await new Promise((r) => setTimeout(r, 50))
    expect(notices()).toEqual([])
  })

  it('a tenant that has rows draws no notice', async () => {
    await mountApp('/capacity/holders?tenant=eng')
    await waitFor(() => expect(drawn()).toEqual(['task-0000000001', 'task-0000000002', 'task-0000000004']))
    expect(notices()).toEqual([])
  })

  it('no ?tenant= draws no notice', async () => {
    await mountApp('/capacity/holders')
    await waitFor(() => expect(drawn()).toHaveLength(4))
    expect(notices()).toEqual([])
  })
})
