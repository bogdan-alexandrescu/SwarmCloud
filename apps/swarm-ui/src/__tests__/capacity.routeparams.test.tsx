// CAPACITY'S ADDRESS GOES THROUGH THE ONE HELPER (issue 520, step 3).
//
// Holders' pool and tenant, Accounts' chosen account and Plans' account are
// read off the route App holds (`useRouteParam`) and written through its
// `onView`, never off or into `window.location`; Capacity's links are real
// paths (`/capacity/holders?pool=x`), which App's document click handler
// follows in-app.
//
// BREAK IT: read `window.location` in useLinkedParam -- the harness-mounted
// Holders draws every lease. Write `location.hash` for the tenant chip -- the
// harness view never moves. Return `#capacity/...` from paneHref -- the href
// cases fail. Leave `ui.chosen` set when the address loses `account` -- Back
// keeps the account open.

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { AccountsBoard, HoldersBoard } from '../api'
import type { Result } from '../fetch'
import type { Account, LeasePage, LeaseRow } from '../types'
import { RouteHarness, fakeHistory } from './routeharness'
import { serve } from './repofixture'
import { withoutWorkspace } from '../workspaceAddress' // the bar names the workspace in hand too (issue 521)

const api = vi.hoisted(() => ({ loadHolders: vi.fn(), loadAccountsBoard: vi.fn(), loadCapacity: vi.fn(), loadLeases: vi.fn() }))
vi.mock('../api', async (importOriginal) => ({ ...(await importOriginal<typeof import('../api')>()), ...api }))

const { HoldersScreen } = await import('../Holders')
const { AccountsScreen } = await import('../Accounts')
const { paneHref, poolHref } = await import('../capacityPoll')
const { ErrorBoundary } = await import('../ErrorBoundary')

const WAIT = { timeout: 5000 } as const

afterEach(() => {
  vi.unstubAllEnvs()
  api.loadHolders.mockReset()
  api.loadAccountsBoard.mockReset()
  api.loadCapacity.mockReset()
  api.loadLeases.mockReset()
  localStorage.clear()
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})

function ok<T>(data: T): Result<T> {
  return { status: 'ok', data, fetchedAt: Date.now(), serverAt: '2026-12-06T10:00:00Z' }
}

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

function holders(): HoldersBoard {
  return { page: leasePage(), pools: null, poolsDetail: 'not read in this test' }
}

/** The task ids the Every holder table draws: its rows' task links, titled with the id. */
function drawn(): string[] {
  return screen
    .queryAllByRole('link')
    .map((a) => a.getAttribute('title') ?? '')
    .filter((t) => t.startsWith('task-'))
    .sort((a, b) => a.localeCompare(b))
}

describe('paneHref and poolHref give the real path', () => {
  it('builds each pane\'s path with its query, leaving out empty and null values', () => {
    expect(paneHref('capacity/holders', { pool: 'x', tenant: 'eng' })).toBe('/capacity/holders?pool=x&tenant=eng')
    expect(paneHref('capacity/holders', { pool: null, tenant: '' })).toBe('/capacity/holders')
    expect(paneHref('capacity/llm-providers/plans', { account: 'a' })).toBe('/capacity/llm-providers/plans?account=a')
    expect(poolHref('capacity/pools', 'x')).toBe('/capacity/pools?pool=x')
    expect(poolHref('capacity/holders', 'x')).toBe('/capacity/holders?pool=x')
    expect(poolHref('admin/limits', 'x')).toBe('/admin/limits?pool=x')
    expect(poolHref('capacity/pools', 'runner:codex')).toBe('/capacity/pools?pool=runner%3Acodex')
  })
})

describe('Holders reads and writes its route', () => {
  it('at /capacity/holders?pool=x&tenant=eng draws only that pool\'s and tenant\'s leases', async () => {
    api.loadHolders.mockResolvedValue(ok(holders()))
    render(
      <RouteHarness path="/capacity/holders?pool=x&tenant=eng">
        <HoldersScreen />
      </RouteHarness>,
    )
    await screen.findByText('Every holder', undefined, WAIT)
    await waitFor(() => expect(drawn()).toEqual(['task-0000000001', 'task-0000000004']), WAIT)
  })

  it('the tenant chip writes through the route, not the address bar', async () => {
    api.loadHolders.mockResolvedValue(ok(holders()))
    const h = fakeHistory('/capacity/holders?pool=x')
    render(
      <RouteHarness path="/capacity/holders?pool=x" history={h}>
        <HoldersScreen />
      </RouteHarness>,
    )
    await screen.findByText('Every holder', undefined, WAIT)
    await waitFor(() => expect(drawn()).toHaveLength(3), WAIT)
    fireEvent.click(screen.getByRole('button', { name: 'research' }))
    await waitFor(() => expect(drawn()).toEqual(['task-0000000003']), WAIT)
    expect(h.entries[h.index]).toBe('/capacity/holders?pool=x&tenant=research')
    expect(window.location.pathname + window.location.search + window.location.hash).toBe('/')
  })

  it('All pools clears the pool through the route', async () => {
    api.loadHolders.mockResolvedValue(ok(holders()))
    const h = fakeHistory('/capacity/holders?pool=x&tenant=eng')
    render(
      <RouteHarness path="/capacity/holders?pool=x&tenant=eng" history={h}>
        <HoldersScreen />
      </RouteHarness>,
    )
    await screen.findByText('Every holder', undefined, WAIT)
    fireEvent.click(screen.getByRole('button', { name: 'All pools' }))
    await waitFor(() => expect(drawn()).toEqual(['task-0000000001', 'task-0000000002', 'task-0000000004']), WAIT)
    expect(h.entries[h.index]).toBe('/capacity/holders?tenant=eng')
    expect(window.location.hash).toBe('')
  })
})

function account(id: string): Account {
  return {
    account_id: id,
    owner_tenant: 'u-owner',
    label: id.split(':')[1] ?? id,
    provider: 'anthropic',
    state: 'AVAILABLE',
    reason: '',
    lend_to: [],
    assigned: 0,
    windows: { five_hour: { utilization: 0.4, resets_at: new Date(Date.now() + 3_600_000).toISOString(), reset: false } },
    observed_at: new Date().toISOString(),
    stale: false,
    unreadable_by: [],
    unreadable_now: [],
    last_assigned_at: null,
  }
}

function accountsBoard(): AccountsBoard {
  return {
    page: { accounts: [account('u-owner:acct-01'), account('u-owner:acct-02')], tenant_id: 'u-owner', unreadable_documents: [], unreadable_document_count: 0 },
    tenants: [],
    tenantsDetail: null,
    readAt: Date.now(),
  }
}

function row(id: string): HTMLButtonElement {
  return [...document.querySelectorAll<HTMLButtonElement>('.acct-open')].find((b) => b.dataset.account === id)!
}

describe('Accounts opens an account as one history entry', () => {
  it('pushes one entry, and Back returns to the list', async () => {
    api.loadAccountsBoard.mockResolvedValue(ok(accountsBoard()))
    const h = fakeHistory('/capacity/llm-providers/plans')
    const pops = vi.fn()
    window.addEventListener('popstate', pops)
    try {
      render(
        <RouteHarness path="/capacity/llm-providers/plans" history={h}>
          <AccountsScreen />
        </RouteHarness>,
      )
      await screen.findByText('Subscription accounts', { selector: 'h2' }, WAIT)
      expect(row('u-owner:acct-01').getAttribute('aria-current')).toBeNull()
      fireEvent.click(row('u-owner:acct-01'))
      await waitFor(() => expect(h.entries).toEqual(['/capacity/llm-providers/plans', '/capacity/llm-providers/plans?account=u-owner%3Aacct-01']), WAIT)
      expect(h.index).toBe(1)
      await screen.findByRole('region', { name: 'Account acct-01' }, WAIT)
      // V158: the shell reads a popstate as Back and restores its scroll.
      expect(pops).not.toHaveBeenCalled()
      act(() => h.back())
      await waitFor(() => expect(screen.queryByRole('region', { name: 'Account acct-01' })).toBeNull(), WAIT)
      expect(h.index).toBe(0)
    } finally {
      window.removeEventListener('popstate', pops)
    }
  })
})

describe('mounted in App', () => {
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

  async function mountApp(path: string) {
    serve((_m, url) => {
      if (url.includes('/v1/tenants/mine')) return { status: 200, body: [] }
      if (url.includes('/v1/tenants/me')) return { status: 200, body: me() }
      if (url.includes('/v1/admin/leases')) return { status: 200, body: leasePage() }
      if (url.includes('/v1/capacity')) return { status: 200, body: capacity() }
      return null
    })
    // The mocked module was built without VITE_LIVE, so its reads would be
    // fixtures: the reads these screens make are the real ones, read live
    // from a fresh graph, so they go to `serve`.
    vi.stubEnv('VITE_LIVE', '1')
    vi.resetModules()
    const real = await vi.importActual<typeof import('../api')>('../api')
    api.loadHolders.mockImplementation(real.loadHolders)
    api.loadCapacity.mockImplementation(real.loadCapacity)
    api.loadLeases.mockImplementation(real.loadLeases)
    window.history.replaceState(null, '', path)
    const mod = await import('../App')
    render(
      <ErrorBoundary>
        <mod.App />
      </ErrorBoundary>,
    )
  }

  it('a Pools row\'s holders link lands on /capacity/holders?pool=<name>, filtered', async () => {
    await mountApp('/capacity/pools')
    const link = await waitFor(() => {
      // A role query over the whole App outruns the wait; the href is the link's address, which is the point.
      // eslint-disable-next-line testing-library/no-node-access
      const a = document.querySelector<HTMLAnchorElement>('a[href="/capacity/holders?pool=y"]')
      expect(a).not.toBeNull()
      return a!
    }, WAIT)
    fireEvent.click(link)
    await waitFor(() => expect(window.location.pathname + withoutWorkspace(window.location.search)).toBe('/capacity/holders?pool=y'), WAIT)
    await screen.findByText('Every holder', undefined, WAIT)
    await waitFor(() => expect(drawn()).toEqual(['task-0000000002']), WAIT)
  })

  it('a saved #capacity/holders?pool=x&tenant=eng still opens Holders with both', async () => {
    await mountApp('/#capacity/holders?pool=x&tenant=eng')
    await screen.findByText('Every holder', undefined, WAIT)
    await waitFor(() => expect(drawn()).toEqual(['task-0000000001', 'task-0000000004']), WAIT)
    expect(window.location.pathname + withoutWorkspace(window.location.search)).toBe('/capacity/holders?pool=x&tenant=eng')
  })
})
