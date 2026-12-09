/* eslint-disable testing-library/no-node-access -- the page's tab strip and setup chip are read by their classes, as workspace.address.app.test.tsx does */
/**
 * ONE WORKSPACE'S PAGE, ITS TAB ON THE ADDRESS (issue 527 requirements 1-3,
 * epic 529), mounting the whole App over a stubbed API:
 *
 *   * the four tabs and the Setup chip are anchors, each href that tab's
 *     address, so cmd-click and copy-link open the tab;
 *   * a plain click on a tab pushes exactly one history entry, and Back shows
 *     People again;
 *   * `?tab=bogus` opens People with one 'Ignored tab=bogus', and the bar is
 *     written without it;
 *   * the page mounted alone (no tabHref) still draws buttons that switch.
 *
 * BREAK IT: keep the tabs' onSelect form -> the anchor cases fail; write the
 * tab click as a replace -> history does not grow; drop the tab notice from
 * fromAddress -> the bogus case fails.
 *
 * Stubbed fetch only; no network, no credentials. Placeholders only.
 */
// eslint-disable-next-line testing-library/no-manual-cleanup -- each case remounts App over the same history
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

type Json = Record<string, unknown>

const HEADER = 'X-Swarm-Tenant'
const DEFAULT = 'u-ann'

const MINE: Json[] = [
  { tenant_id: DEFAULT, display_name: 'ann@example.com', kind: 'user', via: 'personal', role: { name: 'admin', source: 'personal' } },
  { tenant_id: 'ws_a', display_name: 'ws_a@example.com', kind: 'group', via: 'member', role: { name: 'admin', source: 'override' } },
]

function me(id: string): Json {
  return {
    tenant: { tenant_id: id, kind: id === DEFAULT ? 'user' : 'group', display_name: id === DEFAULT ? 'Your workspace' : 'Workspace A' },
    principal: { email: 'ann@example.com', domain: 'example.com', groups: [], is_admin: false },
    environment: 'dev',
    environment_declared: true,
  }
}

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

function urlOf(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input
  return input instanceof URL ? input.href : input.url
}

function api(): void {
  globalThis.fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = urlOf(input)
    const tenant = new Headers(init?.headers).get(HEADER)
    if (tenant !== null && !MINE.some((m) => m.tenant_id === tenant)) {
      return Promise.resolve(json(403, { code: 'tenant_not_member', message: 'You are not a member of that workspace.' }))
    }
    if (url.includes('/v1/tenants/mine')) return Promise.resolve(json(200, MINE))
    if (url.includes('/v1/tenants/me')) return Promise.resolve(json(200, me(tenant ?? DEFAULT)))
    return Promise.resolve(json(200, { pools: [] }))
  }) as unknown as typeof fetch
}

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
const strip = () => document.querySelector<HTMLElement>('.wpg-tabs')
const tabs = () => [...(strip()?.querySelectorAll<HTMLElement>('[role="tab"]') ?? [])]
const tabNamed = (label: string) => tabs().find((t) => t.querySelector('.c-tab-label')?.textContent === label)
const selected = () => tabs().find((t) => t.getAttribute('aria-selected') === 'true')?.querySelector('.c-tab-label')?.textContent ?? null
const chip = () => document.querySelector<HTMLElement>('.wpg-setup-chip')
const notices = () => [...document.querySelectorAll('[role="status"]')].map((e) => (e.textContent ?? '').trim()).filter((t) => t.startsWith('Ignored '))

async function settle(ms = 60) {
  await act(async () => {
    await new Promise((r) => setTimeout(r, ms))
  })
}

async function pageUp() {
  await waitFor(() => expect(document.querySelector('.wpg-page')).not.toBeNull(), { timeout: 10_000 })
  await waitFor(() => expect(tabs()).toHaveLength(4))
}

afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
  window.sessionStorage.clear()
  window.localStorage.clear()
})

describe('under App the tabs and the Setup chip are links', () => {
  it('each tab is an anchor whose href is its address', async () => {
    await mount('/admin/workspaces/ws_a')
    await pageUp()
    expect(tabs().map((t) => t.tagName)).toEqual(['A', 'A', 'A', 'A'])
    expect(tabs().map((t) => t.getAttribute('href'))).toEqual([
      '/admin/workspaces/ws_a',
      '/admin/workspaces/ws_a?tab=roles',
      '/admin/workspaces/ws_a?tab=settings',
      '/admin/workspaces/ws_a?tab=setup',
    ])
    await waitFor(() => expect(chip()).not.toBeNull())
    expect(chip()!.tagName).toBe('A')
    expect(chip()!.getAttribute('href')).toBe('/admin/workspaces/ws_a?tab=setup')
  })

  it('a tab click pushes exactly one entry, and Back shows People again', async () => {
    window.history.pushState(null, '', '/help')
    await mount('/admin/workspaces/ws_a')
    await pageUp()
    await settle()
    expect(selected()).toBe('People')
    const before = window.history.length
    fireEvent.click(tabNamed('Roles')!)
    await waitFor(() => expect(bar()).toBe('/admin/workspaces/ws_a?tab=roles'))
    await waitFor(() => expect(selected()).toBe('Roles'))
    await settle()
    expect(window.history).toHaveLength(before + 1)
    await act(async () => {
      window.history.back()
      await new Promise((r) => setTimeout(r, 60))
    })
    await waitFor(() => expect(bar()).toBe('/admin/workspaces/ws_a'))
    await waitFor(() => expect(selected()).toBe('People'))
  })

  it('the Setup chip opens the Setup tab, pushed', async () => {
    window.history.pushState(null, '', '/help')
    await mount('/admin/workspaces/ws_a')
    await pageUp()
    await waitFor(() => expect(chip()).not.toBeNull())
    await settle()
    const before = window.history.length
    fireEvent.click(chip()!)
    await waitFor(() => expect(bar()).toBe('/admin/workspaces/ws_a?tab=setup'))
    await waitFor(() => expect(selected()).toBe('Setup'))
    await settle()
    expect(window.history).toHaveLength(before + 1)
  })

  it('a modified click is the browser’s: the page does not route it', async () => {
    await mount('/admin/workspaces/ws_a')
    await pageUp()
    await settle()
    fireEvent.click(tabNamed('Roles')!, { metaKey: true })
    await settle()
    expect(bar()).toBe('/admin/workspaces/ws_a')
    expect(selected()).toBe('People')
  })
})

describe('a tab the page does not have', () => {
  it('?tab=bogus opens People with one notice and the bar drops it', async () => {
    await mount('/admin/workspaces/ws_a?tab=bogus')
    await pageUp()
    await waitFor(() => expect(bar()).toBe('/admin/workspaces/ws_a'))
    expect(selected()).toBe('People')
    await waitFor(() => expect(notices()).toEqual(['Ignored tab=bogus']))
    await settle()
    expect(notices()).toEqual(['Ignored tab=bogus'])
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    await waitFor(() => expect(notices()).toEqual([]))
  })
})

describe('mounted alone, without tabHref', () => {
  it('still draws buttons that switch the tab', async () => {
    vi.stubEnv('VITE_LIVE', '1')
    await vi.dynamicImportSettled()
    vi.resetModules()
    api()
    const { WorkspacePage } = await import('../WorkspacePage')
    const told: string[] = []
    render(<WorkspacePage onTab={(t) => told.push(t)} />)
    await waitFor(() => expect(tabs()).toHaveLength(4))
    expect(tabs().map((t) => t.tagName)).toEqual(['BUTTON', 'BUTTON', 'BUTTON', 'BUTTON'])
    fireEvent.click(tabNamed('Roles')!)
    await waitFor(() => expect(selected()).toBe('Roles'))
    expect(told).toEqual(['roles'])
    await waitFor(() => expect(chip()).not.toBeNull())
    expect(chip()!.tagName).toBe('BUTTON')
    fireEvent.click(chip()!)
    await waitFor(() => expect(selected()).toBe('Setup'))
    expect(within(strip()!).getAllByRole('tab')).toHaveLength(4)
  })
})
