/* eslint-disable testing-library/no-node-access -- the rows, their setup links and the spine's nav are read by their classes, as workspaces.list.test.tsx and workspace.address.app.test.tsx do */
/**
 * A LINK NAMES ITS WORKSPACE (issue 521, step 3; owner's decisions 2026-11-29).
 *
 *   * On Admin › Workspaces, "Open <name>'s Config" and each row's next setup
 *     step name THAT row's workspace in their href, whatever the tab's own
 *     workspace is, so a cmd-click, a new tab or a copied link opens Config in
 *     it; a plain click navigates to that same address and stores no pick
 *     itself (the address wins: App picks it); any other click is the browser's.
 *   * The spine's own nav links re-render with the workspace in hand: after a
 *     switch its Runs link names the new workspace.
 *
 * Stubbed fetch only; no network, no credentials.
 */
import { act, fireEvent, render, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

type Json = Record<string, unknown>

const PREF = 'swarm.tenant'
const DEFAULT = 'u-ana'

const ME = (tenant: string): Json => ({
  tenant: { tenant_id: tenant, kind: tenant === DEFAULT ? 'user' : 'group', display_name: tenant === DEFAULT ? 'Your workspace' : `${tenant}@example.com` },
  principal: { email: 'ana.b@example.com', domain: 'example.com', groups: [], is_admin: false },
  environment: 'dev',
  environment_declared: true,
})
const PERSONAL: Json = { tenant_id: DEFAULT, display_name: 'ana.b@example.com', kind: 'user', via: 'personal', role: { name: 'admin', source: 'personal' } }
const group = (id: string): Json => ({ tenant_id: id, display_name: `${id}@example.com`, kind: 'group', via: 'member', role: { name: 'admin', source: 'override' } })
const MINE: Json[] = [PERSONAL, group('eng'), group('ops')]

const step = (name: string, state: string, evidence: Json = {}): Json => ({ step: name, state, code: null, copy: null, checked_at: null, evidence, issues: [] })
const SECRETS_NONE: Json = { needed: 0, done: true, items: [], sources: { mcp_servers: { needed: 0, reason: null }, qa_targets: { needed: 0, reason: null }, provider_key: { needed: 0, reason: null } } }
const PEOPLE = (done: boolean): Json => ({ applies: true, done, holders: done ? 2 : 0, admins: 0, pending: null, reason: null, pending_reason: 'n' })
/** A group workspace's setup read with `done` of its four steps done; `eng` is furthest behind. */
const setup = (tenant: string, done: 1 | 2 | 3): Json => ({
  tenant_id: tenant,
  user: 'ana.b@example.com',
  user_hash: 'h',
  derived_at: '2026-10-25T09:00:00Z',
  steps: [step('github_connected', 'done', { login: 'ana' }), step('repos_chosen', done >= 2 ? 'done' : 'todo', done >= 2 ? { repositories: [{ full_name: 'example-org/api' }] } : {})],
  next_step: null,
  complete: false,
  source: 'derived',
  config_setup: { secrets: done >= 3 ? SECRETS_NONE : { ...SECRETS_NONE, needed: 1, done: false }, people: PEOPLE(false) },
})
const SETUPS: Record<string, Json> = { eng: setup('eng', 1), ops: setup('ops', 2) }

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

function serve() {
  globalThis.fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = urlOf(input)
    const tenant = new Headers(init?.headers).get('X-Swarm-Tenant')
    if (tenant !== null && !MINE.some((m) => m.tenant_id === tenant)) return Promise.resolve(json({ code: 'tenant_not_member', message: 'not a member' }, 403))
    if (url.includes('/v1/tenants/mine')) return Promise.resolve(json(MINE))
    if (url.includes('/v1/tenants/me')) return Promise.resolve(json(ME(tenant ?? DEFAULT)))
    if (url.includes('/v1/onboarding')) {
      const answer = SETUPS[tenant ?? '']
      return Promise.resolve(answer === undefined ? json({ code: 'tenant_not_member', message: 'not a member' }, 403) : json(answer))
    }
    if (url.includes('/v1/workspace/roles')) return Promise.resolve(json({ tenant_id: tenant, kind: 'group', default_role: 'member', default_source: 'grant', people: [], roles: [], audit: [] }))
    if (url.includes('/v1/workspace/members')) return Promise.resolve(json({ members: [] }))
    if (url.includes('/v1/runs')) return Promise.resolve(json({ runs: [], next_page_token: null }))
    return Promise.resolve(json({ pools: [] }))
  })
}

function urlOf(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input
  return input instanceof URL ? input.href : input.url
}

const go = vi.fn()

/** The list alone, the tab acting as `tab` (a stored pick, and the links the App would draw in it). */
async function list(tab: string) {
  vi.stubEnv('VITE_LIVE', '1')
  await vi.dynamicImportSettled()
  vi.resetModules()
  window.sessionStorage.setItem(PREF, tab)
  serve()
  const { setLinkWorkspace } = await import('../workspaceAddress')
  setLinkWorkspace(tab)
  const { WorkspacesYouAdminScreen } = await import('../WorkspacesYouAdmin')
  render(<WorkspacesYouAdminScreen go={go} />)
}

const lead = () => [...document.querySelectorAll<HTMLAnchorElement>('a')].find((a) => /^Open .*Config$/.test((a.textContent ?? '').replace('’', "'")))
const stepLink = (tenant: string) => document.querySelector<HTMLAnchorElement>(`.wya-row[data-tenant="${tenant}"] .cfg-progress-next a`)
const hrefOf = (a: HTMLAnchorElement | null | undefined) => a?.getAttribute('href') ?? ''

afterEach(async () => {
  const { cleanup } = await import('@testing-library/react')
  cleanup()
  go.mockReset()
  vi.unstubAllEnvs()
  vi.restoreAllMocks()
  window.sessionStorage.clear()
})

describe('Admin › Workspaces: each link names its own row', () => {
  it("the lead and eng's next step name eng while the tab is in ops", async () => {
    await list('ops')
    await waitFor(() => expect(lead()).toBeDefined())
    await waitFor(() => expect(stepLink('eng')).not.toBeNull())
    expect(lead()!.textContent).toMatch(/^Open eng/)
    // MUTATION: href={addressToPath(to)} -> the tab's ops is named and this fails.
    expect(hrefOf(lead())).toMatch(/[?&]workspace=eng$/)
    expect(hrefOf(stepLink('eng'))).toMatch(/[?&]workspace=eng$/)
    expect(hrefOf(lead())).not.toContain('workspace=ops')
    expect(hrefOf(stepLink('eng'))).not.toContain('workspace=ops')
  })

  it("ops's next step names ops while the tab is in eng", async () => {
    await list('eng')
    await waitFor(() => expect(stepLink('ops')).not.toBeNull())
    expect(hrefOf(stepLink('ops'))).toMatch(/[?&]workspace=ops$/)
    expect(hrefOf(stepLink('ops'))).not.toContain('workspace=eng')
  })

  it('a plain click goes to that same address and stores no pick itself', async () => {
    await list('ops')
    await waitFor(() => expect(lead()).toBeDefined())
    await waitFor(() => expect(stepLink('eng')).not.toBeNull())
    const writes = vi.spyOn(Storage.prototype, 'setItem')
    for (const a of [lead()!, stepLink('eng')!]) {
      go.mockReset()
      const href = hrefOf(a)
      const notPrevented = fireEvent.click(a)
      expect(notPrevented).toBe(false)
      // MUTATION: go(to) with the bare address -> the tab's ops would open and this fails.
      expect(go).toHaveBeenCalledWith(href)
    }
    // MUTATION: keep chooseTenant(tenantId) in the click handler -> swarm.tenant is written and this fails.
    expect(writes.mock.calls.filter(([k]) => k === PREF)).toEqual([])
    expect(window.sessionStorage.getItem(PREF)).toBe('ops')
  })

  it('a meta-click is left to the browser', async () => {
    await list('ops')
    await waitFor(() => expect(stepLink('eng')).not.toBeNull())
    for (const a of [lead()!, stepLink('eng')!]) {
      expect(fireEvent.click(a, { metaKey: true })).toBe(true)
    }
    expect(go).not.toHaveBeenCalled()
  })
})

describe("the spine's nav links follow the workspace in hand", () => {
  it('after a switch, the Runs link names the new workspace', async () => {
    vi.stubEnv('VITE_LIVE', '1')
    await vi.dynamicImportSettled()
    vi.resetModules()
    window.sessionStorage.setItem(PREF, 'eng')
    serve()
    const { App } = await import('../App')
    window.history.pushState(null, '', '/runs?workspace=eng')
    render(<App />)
    const runs = () => [...document.querySelectorAll<HTMLAnchorElement>('a.sk-pk')].find((a) => a.textContent?.trim() === 'Runs')
    await waitFor(() => expect(hrefOf(runs())).toBe('/runs?workspace=eng'))
    const switcher = () => document.querySelector<HTMLButtonElement>('.sk-tenant .sk-tsw')
    await waitFor(() => expect(switcher()).not.toBeNull())
    fireEvent.click(switcher()!)
    const row = () => [...document.querySelectorAll<HTMLButtonElement>('.sk-tpop .sk-to')].find((b) => (b.querySelector('b')?.textContent ?? '').startsWith('ops'))
    await waitFor(() => expect(row()).toBeDefined())
    fireEvent.click(row()!)
    await act(async () => {
      await new Promise((r) => setTimeout(r, 60))
    })
    await waitFor(() => expect(window.location.search).toBe('?workspace=ops'))
    // MUTATION: never set the link workspace (or set it only in an effect with no re-render) -> eng stays and this fails.
    expect(hrefOf(runs())).toBe('/runs?workspace=ops')
  })
})
