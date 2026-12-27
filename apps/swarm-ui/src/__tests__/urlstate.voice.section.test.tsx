/* eslint-disable testing-library/no-node-access -- the rail's entries are read by their class, as nav.links.test.tsx reads them */
/**
 * VOICE IT'S SETTINGS AND TELEMETRY ON THE ADDRESS, THROUGH APP (issue 528
 * requirements 2, 3 and 4, epic 529), mounting the whole App over a stubbed
 * API:
 *
 *   * the strip's tabs are anchors to their own paths: pressing Settings on
 *     /voice/telemetry pushes /voice/settings, and Back returns to Telemetry;
 *   * the shown tab is the route's alone: after Settings is picked in the
 *     strip, the rail's Telemetry link shows Telemetry;
 *   * someone who may not see Telemetry and opens /voice/telemetry ends on
 *     /voice/settings by a replace, with one notice.
 *
 * MUTATION: give the strip back its picked state -> the rail case goes red;
 * turn a tab back into a button -> the anchor case goes red; let the refusal
 * push (go) or draw Settings under /voice/telemetry -> the refusal case goes
 * red.
 *
 * Stubbed fetch only; no network, no credentials. Placeholders only.
 */
// eslint-disable-next-line testing-library/no-manual-cleanup -- each case remounts App over the same history
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

type Json = Record<string, unknown>

const DEFAULT = 'u-ann'
const WAIT = { timeout: 10_000 }

const MINE: Json[] = [{ tenant_id: DEFAULT, display_name: 'ann@example.com', kind: 'user', via: 'personal', role: { name: 'admin', source: 'personal' } }]

function me(isAdmin: boolean): Json {
  return {
    tenant: { tenant_id: DEFAULT, kind: 'user', display_name: 'Your workspace' },
    principal: { email: 'ann@example.com', domain: 'example.com', groups: [], is_admin: isAdmin },
    environment: 'dev',
    environment_declared: true,
  }
}

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

function urlOf(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input
  return input instanceof URL ? input.href : input.url
}

function api(isAdmin: boolean): void {
  globalThis.fetch = vi.fn((input: RequestInfo | URL) => {
    const url = urlOf(input)
    if (url.includes('/v1/tenants/mine')) return Promise.resolve(json(200, MINE))
    if (url.includes('/v1/tenants/me')) return Promise.resolve(json(200, me(isAdmin)))
    return Promise.resolve(json(503, { detail: 'Unavailable' }))
  })
}

async function mount(path: string, isAdmin: boolean) {
  vi.stubEnv('VITE_LIVE', '1')
  await vi.dynamicImportSettled()
  vi.resetModules()
  api(isAdmin)
  const mod = await import('../App')
  window.history.pushState(null, '', path)
  render(<mod.App />)
}

/** The bar's path and query, without the workspace key the console adds for the open workspace. */
function bar(): string {
  const q = new URLSearchParams(window.location.search)
  q.delete('workspace')
  const rest = q.toString()
  return window.location.pathname + (rest === '' ? '' : `?${rest}`)
}

async function settle(ms = 60) {
  await act(async () => {
    await new Promise((r) => setTimeout(r, ms))
  })
}

async function back() {
  await act(async () => {
    window.history.back()
    await new Promise((r) => setTimeout(r, 30))
  })
}

/** The rail's Voice it entry for `label`. */
function railEntry(label: string): HTMLElement {
  const entry = [...document.querySelectorAll<HTMLElement>('.sk-pk')].find((e) => e.querySelector('.sk-pl')?.textContent?.trim() === label)
  expect(entry, `the rail has no ${label} entry`).toBeTruthy()
  return entry!
}

afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
  window.sessionStorage.clear()
  window.localStorage.clear()
})

describe('the Settings and Telemetry strip through App', () => {
  it('each tab is an anchor to its own path', async () => {
    await mount('/voice/telemetry', true)
    const tabs = await screen.findByRole('tablist', { name: 'Voice it settings' }, WAIT)
    const settings = within(tabs).getByRole('tab', { name: 'Settings' })
    const telemetry = within(tabs).getByRole('tab', { name: 'Telemetry' })
    expect(settings.tagName).toBe('A')
    expect(telemetry.tagName).toBe('A')
    expect(settings.getAttribute('href')).toBe('/voice/settings')
    expect(telemetry.getAttribute('href')).toBe('/voice/telemetry')
    expect(telemetry.getAttribute('aria-selected')).toBe('true')
    expect(settings.getAttribute('aria-selected')).toBe('false')
  })

  it('pressing Settings on /voice/telemetry pushes /voice/settings; the rail opens Telemetry again; Back returns', async () => {
    await mount('/voice/telemetry', true)
    expect(await screen.findByRole('heading', { level: 1, name: 'Telemetry' }, WAIT)).toBeTruthy()
    await settle()
    const before = window.history.length
    const tabs = screen.getByRole('tablist', { name: 'Voice it settings' })
    fireEvent.click(within(tabs).getByRole('tab', { name: 'Settings' }))
    await waitFor(() => expect(bar()).toBe('/voice/settings'))
    expect(window.history).toHaveLength(before + 1)
    expect(await screen.findByRole('heading', { level: 1, name: 'Settings' }, WAIT)).toBeTruthy()
    expect(screen.getByRole('tab', { name: 'Settings' }).getAttribute('aria-selected')).toBe('true')

    // The shown tab is the route's alone: the rail's Telemetry link shows Telemetry.
    await waitFor(() => railEntry('Telemetry'), WAIT)
    fireEvent.click(railEntry('Telemetry'))
    await waitFor(() => expect(bar()).toBe('/voice/telemetry'))
    expect(await screen.findByRole('heading', { level: 1, name: 'Telemetry' }, WAIT)).toBeTruthy()
    expect(screen.getByRole('tab', { name: 'Telemetry' }).getAttribute('aria-selected')).toBe('true')

    await back()
    await waitFor(() => expect(bar()).toBe('/voice/settings'))
    expect(await screen.findByRole('heading', { level: 1, name: 'Settings' }, WAIT)).toBeTruthy()
    await back()
    await waitFor(() => expect(bar()).toBe('/voice/telemetry'))
    expect(await screen.findByRole('heading', { level: 1, name: 'Telemetry' }, WAIT)).toBeTruthy()
    expect(screen.getByRole('tab', { name: 'Telemetry' }).getAttribute('aria-selected')).toBe('true')
  })
})

describe('Telemetry for someone it is not open to', () => {
  it('ends on /voice/settings by a replace, with one notice', async () => {
    window.history.pushState(null, '', '/help')
    vi.stubEnv('VITE_LIVE', '1')
    await vi.dynamicImportSettled()
    vi.resetModules()
    api(false)
    const mod = await import('../App')
    window.history.pushState(null, '', '/voice/telemetry')
    const before = window.history.length
    render(<mod.App />)
    await waitFor(() => expect(bar()).toBe('/voice/settings'), WAIT)
    expect(await screen.findByRole('heading', { level: 1, name: 'Settings' }, WAIT)).toBeTruthy()
    await settle()
    expect(window.history).toHaveLength(before)
    const notices = screen.getAllByRole('status').filter((s) => s.textContent === 'Telemetry is not open to you.')
    expect(notices).toHaveLength(1)
    expect(screen.queryByRole('heading', { level: 1, name: 'Telemetry' })).toBeNull()
    expect(screen.queryByRole('tab', { name: 'Telemetry' })).toBeNull()
    // Back leaves the page, never returning to the refused address.
    await back()
    await waitFor(() => expect(bar()).toBe('/help'))
  })
})
