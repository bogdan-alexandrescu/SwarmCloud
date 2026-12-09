/* eslint-disable testing-library/no-node-access -- the grid's rows and the checklist's lines are read by their data attributes, as their screens' own tests do */
/**
 * PLATFORM PEOPLE AND THE SETUP CHECKLIST ON THE ADDRESS, THROUGH APP (issue
 * 527 requirements 5, 6, 7 and 10, epic 529), mounting the whole App over a
 * stubbed API:
 *
 *   * /admin/people?workspace=ws_a&person=<email>&q=ann opens filtered, with
 *     that person's drawer open, and the bar keeps all three;
 *   * Manage pushes one entry, and Back closes the drawer;
 *   * /admin/setup?step=<key> survives App's normalise effect and opens the
 *     checklist on that step.
 *
 * Stubbed fetch only; no network, no credentials. Placeholders only.
 */
// eslint-disable-next-line testing-library/no-manual-cleanup -- each case remounts App over the same history
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

type Json = Record<string, unknown>

const HEADER = 'X-Swarm-Tenant'
const DEFAULT = 'u-ann'
const WAIT = { timeout: 10_000 }

const MINE: Json[] = [
  { tenant_id: DEFAULT, display_name: 'ann@example.com', kind: 'user', via: 'personal', role: { name: 'admin', source: 'personal' } },
  { tenant_id: 'ws_a', display_name: 'ws_a@example.com', kind: 'group', via: 'member', role: { name: 'admin', source: 'override' } },
]

function me(id: string): Json {
  return {
    tenant: { tenant_id: id, kind: id === DEFAULT ? 'user' : 'group', display_name: id === DEFAULT ? 'Your workspace' : 'Workspace A' },
    principal: { email: 'ann@example.com', domain: 'example.com', groups: [], is_admin: true },
    environment: 'dev',
    environment_declared: true,
  }
}

const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString()
function person(email: string, roles: Json): Json {
  return {
    email, display_name: null, teams: [], github: 'connected',
    workspace: { state: 'none', setup_url: '/setup#workspace', setup_command: '/sc:setup' },
    claude_account: { source: 'none', own: 0, lent: 0, lent_by: [], provider_key: false },
    loan_request: null, first_seen: ago(600), last_seen: ago(1), last_submitted: null, last_active: ago(1), roles,
  }
}
const PEOPLE: Json = {
  scope: 'platform',
  workspaces: [
    { tenant_id: 'ws_a', group: 'ws_a@example.com', display_name: 'Workspace A', default_role: 'member', unavailable: false },
    { tenant_id: 'ws_b', group: 'ws_b@example.com', display_name: 'Workspace B', default_role: 'viewer', unavailable: false },
  ],
  workspaces_error: null,
  people: [
    person('ann@example.com', { ws_a: 'member', ws_b: 'none' }),
    person('carl@example.com', { ws_a: 'member', ws_b: 'none' }),
    person('hannah@example.com', { ws_a: 'none', ws_b: 'member' }),
  ],
  count: 3, pending: 0, audit: [], lendable_accounts: [], lendable_error: null, admins: [], admins_error: null,
}

let SETUP: Json = {}

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

function urlOf(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input
  return input instanceof URL ? input.href : input.url
}

function api(): void {
  globalThis.fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = urlOf(input)
    const tenant = new Headers(init?.headers).get(HEADER)
    if (url.includes('/v1/tenants/mine')) return Promise.resolve(json(200, MINE))
    if (url.includes('/v1/tenants/me')) return Promise.resolve(json(200, me(tenant ?? DEFAULT)))
    if (url.startsWith('/v1/admin/people')) return Promise.resolve(json(200, PEOPLE))
    if (url.startsWith('/v1/admin/setup')) return Promise.resolve(json(200, SETUP))
    return Promise.resolve(json(404, { detail: 'Not Found' }))
  })
}

beforeAll(async () => {
  const moments = await import('../consolefinish/moments')
  SETUP = moments.momentSetupState('verify-running', Date.now())
}, 60_000)

async function mount(path: string) {
  vi.stubEnv('VITE_LIVE', '1')
  await vi.dynamicImportSettled()
  vi.resetModules()
  api()
  const mod = await import('../App')
  window.history.replaceState(null, '', path)
  render(<mod.App />)
}

const bar = () => window.location.pathname + window.location.search
const grid = () => document.querySelector<HTMLElement>('.pp-people')
const emails = () => [...(grid()?.querySelectorAll<HTMLElement>('tbody tr') ?? [])].map((tr) => tr.dataset.email)
const heads = () => [...(grid()?.querySelectorAll<HTMLElement>('thead th') ?? [])].map((th) => th.textContent?.trim())

async function settle(ms = 60) {
  await act(async () => {
    await new Promise((r) => setTimeout(r, ms))
  })
}

afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
  window.sessionStorage.clear()
  window.localStorage.clear()
})

describe('Platform people through App', () => {
  it('opens filtered with the drawer open, the address over the stored choice', async () => {
    window.localStorage.setItem('swarm.people.workspace', 'ws_b')
    await mount('/admin/people?workspace=ws_a&person=ann%40example.com&q=ann')
    await waitFor(() => expect(emails()).toEqual(['ann@example.com']), WAIT)
    expect(heads()).toContain('Workspace A')
    expect(heads()).not.toContain('Workspace B')
    await screen.findByRole('dialog', { name: 'Manage ann@example.com' }, WAIT)
    await settle()
    expect(bar()).toBe('/admin/people?workspace=ws_a&person=ann%40example.com&q=ann')
    expect(window.localStorage.getItem('swarm.people.workspace')).toBe('ws_b')
  })

  it('Manage pushes one entry, and Back closes the drawer', async () => {
    window.history.pushState(null, '', '/help')
    await mount('/admin/people?q=carl')
    await waitFor(() => expect(emails()).toEqual(['carl@example.com']), WAIT)
    await settle()
    const before = window.history.length
    const row = grid()!.querySelector<HTMLElement>('tbody tr[data-email="carl@example.com"]')!
    fireEvent.click(within(row).getByRole('button', { name: 'Manage' }))
    await screen.findByRole('dialog', { name: 'Manage carl@example.com' }, WAIT)
    await waitFor(() => expect(bar()).toBe('/admin/people?person=carl%40example.com&q=carl'))
    await settle()
    expect(window.history).toHaveLength(before + 1)
    await act(async () => {
      window.history.back()
      await new Promise((r) => setTimeout(r, 60))
    })
    await waitFor(() => expect(bar()).toBe('/admin/people?q=carl'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull(), WAIT)
    expect(emails()).toEqual(['carl@example.com'])
  })
})

describe('the setup checklist through App', () => {
  it('/admin/setup?step=<key> survives the normalise effect and opens on that step', async () => {
    await mount('/admin/setup?step=smoke')
    const list = await screen.findByRole('navigation', { name: 'Setup steps' }, WAIT)
    await settle()
    expect(bar()).toBe('/admin/setup?step=smoke')
    const current = list.querySelector('[aria-current="step"]')?.closest('[data-step]')?.getAttribute('data-step')
    expect(current).toBe('smoke')
  })
})
