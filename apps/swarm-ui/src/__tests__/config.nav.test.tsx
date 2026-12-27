/**
 * CONFIG, ONE SECTION FOR SETTING UP A WORKSPACE (CONFIG-NAV; part of archived issue 2157,
 * the owner's decisions of 2026-10-23 and their pick of 2026-10-24, proposal E,
 * docs/web-ui/mockups/config-e.html S1a-S1g).
 *
 *   * Config is a section of its own, between Capacity and Admin, with its
 *     pages in the owner's order: GitHub access, Repositories, Secrets, MCP servers.
 *     People and roles and Workspace Settings were its last two until the
 *     admin routes lane (part of archived issue 2688) made them the workspace page's tabs;
 *     their addresses open that page.
 *   * Work keeps no Repositories, Setup or Access; Settings keeps Profile and
 *     API keys and nothing else.
 *   * Every old address lands on its new one -- paths, the old hash router's
 *     addresses and the addresses the pages themselves still name -- so a
 *     bookmark, an issue link, the plugin's console links and the API's
 *     notification links keep working.
 *   * The workspace secrets one-time link, minted by the API at
 *     `/settings/workspace/secrets?action=add&t=..`, still opens the add form,
 *     and its token still never enters the bar.
 *   * Admin is not drawn for a person in no group workspace (a member of one
 *     has Admin › Workspaces, owner 3 November), and its
 *     addresses keep their path and say the refusal in place once both
 *     reads say so (admin-shell-23, owner 2026-10-28, reversing CONFIG-NAV's
 *     redirect to Overview for this case); a workspace
 *     admin who is not a platform admin is sent from a platform Admin page
 *     to Workspaces you admin (ADMIN-REDIRECT, owner 2026-10-24).
 *   * The setup strip runs across every Config page, measured from
 *     `GET /v1/onboarding`; a step with no read is unknown, never done.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { screenLoaded } from './screenLoaded'
import { withWorkspace, withoutWorkspace } from '../workspaceAddress' // the bar names the workspace in hand too (issue 521)

type Json = Record<string, unknown>

// People and roles and Workspace Settings are the workspace page's tabs since
// the admin routes lane (part of archived issue 2688): the panel draws five pages (Plugins joined it, part of archived issue 2688), and
// SECTIONS keeps Workspace Settings for Add a new workspace's address alone.
// Plugins (part of archived issue 2688): the owner picked the settings table for Config › Plugins on 4 November 2026.
const CONFIG_PANEL = ['GitHub access', 'Repositories', 'Secrets', 'MCP servers', 'Plugins']
const CONFIG_TABS = [...CONFIG_PANEL, 'Workspace Settings']

const ME = (isAdmin: boolean, tenant = 'eng'): Json => ({
  tenant: { tenant_id: tenant, kind: tenant.startsWith('u-') ? 'user' : 'group', display_name: `${tenant}@example.com` },
  principal: { email: 'ana.b@example.com', domain: 'example.com', groups: [], is_admin: isAdmin },
  environment: 'dev',
  environment_declared: true,
})
const PERSONAL: Json = { tenant_id: 'u-ana', display_name: 'ana.b@example.com', kind: 'user', via: 'personal', role: { name: 'admin', source: 'personal' } }
const group = (id: string, role: string): Json => ({ tenant_id: id, display_name: `${id}@example.com`, kind: 'group', via: 'member', role: { name: role, source: 'override' } })

const step = (name: string, state: string): Json => ({ step: name, state, code: null, copy: null, checked_at: null, evidence: {}, issues: [] })
const ONBOARDING: Json = {
  tenant_id: 'eng',
  user: 'ana.b@example.com',
  user_hash: 'h',
  derived_at: '2026-10-24T09:00:00Z',
  steps: [step('signed_in', 'done'), step('github_connected', 'done'), step('app_installed', 'done'), step('orgs_enabled', 'done'), step('repos_chosen', 'todo'), step('access_verified', 'todo'), step('ready', 'todo')],
  next_step: 'repos_chosen',
  complete: false,
  source: 'derived',
}

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

/** The frame's two reads and the onboarding read, answered as given; `null` holds a read open. Everything else is a 404. */
function serve(me: Json | null, mine: Json[] | null, extra: (url: string) => unknown = () => undefined) {
  globalThis.fetch = vi.fn((input: RequestInfo | URL) => {
    const url = String(input)
    const more = extra(url)
    if (more !== undefined) return Promise.resolve(json(more))
    const reply = url.includes('/v1/tenants/mine') ? mine : url.includes('/v1/tenants/me') ? me : url.includes('/v1/onboarding') ? ONBOARDING : undefined
    if (reply === undefined) return Promise.resolve(json({ detail: 'Not Found' }, 404))
    if (reply === null) return new Promise<Response>(() => {})
    return Promise.resolve(json(reply))
  }) as unknown as typeof fetch
}

// The real clock, taken before any case could fake it.
const realSetTimeout = globalThis.setTimeout
const realNow = performance.now.bind(performance)

/** The worker's module cache (vitest 3.2's vite-node runner): one entry per module, with its load. */
type ModuleEntry = { promise?: unknown; evaluated?: boolean }
function moduleCache(): Map<string, ModuleEntry> {
  const cache = (globalThis as { __vitest_worker__?: { moduleCache?: Map<string, ModuleEntry> } }).__vitest_worker__?.moduleCache
  if (cache === undefined) throw new Error('the vitest worker exposes no module cache; the guard on module loads across cases cannot run')
  return cache
}

/** The modules still loading: a load started and not yet finished. */
const loading = (): string[] => [...moduleCache().entries()].filter(([, m]) => m.promise !== undefined && m.evaluated !== true).map(([id]) => id)

async function app(path: string) {
  vi.stubEnv('VITE_LIVE', '1')
  // NO MODULE LOAD CROSSES A RESET (issue 460): an earlier case's lazy screen
  // still loading when this case resets the cache rebuilds it beside this
  // case's App, and the two loads can wait on each other for ever.
  expect(loading(), `${path}: modules of an earlier case still loading`).toEqual([])
  vi.resetModules()
  const mod = await import('../App')
  window.history.replaceState(null, '', path)
  render(<mod.App />)
  await screenLoaded()
  return mod
}

async function routing() {
  vi.resetModules()
  const [App, paths] = await Promise.all([import('../App'), import('../paths')])
  /** Where a path lands once the router has resolved and rewritten it. */
  const land = (path: string): string => {
    const [pathname, search = ''] = path.split('?')
    const p = paths.pathToAddress(pathname!, search === '' ? '' : `?${search}`)
    expect(p, `${path} is no address at all`).not.toBeNull()
    return paths.addressToPath(App.canonical(App.fromAddress(p!.address)))
  }
  return { App, paths, land }
}

/**
 * Resolves once no module is loading. A case that drew an Admin page drew its
 * lazy screen while the two reads were in flight, and that screen's module
 * graph goes on loading after the case: let it finish here, in the case that
 * started it, on the real clock, so the next case resets a quiet cache.
 */
async function moduleLoadsSettled(timeoutMs = 8_000): Promise<void> {
  const start = realNow()
  while (loading().length > 0) {
    if (realNow() - start >= timeoutMs) throw new Error(`modules still loading after ${timeoutMs} ms: ${loading().join(', ')}`)
    await new Promise((resolve) => realSetTimeout(resolve, 20))
  }
}

afterEach(async () => {
  cleanup()
  await moduleLoadsSettled()
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  localStorage.clear()
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})

describe('the Config section (CONFIG-NAV)', () => {
  it('lists exactly its pages, in owner\'s order, between Capacity and Admin', async () => {
    const { App } = await routing()
    const config = App.SECTIONS.find((s) => s.id === 'config')
    // MUTATION: drop the Config entry from SECTIONS -> fails.
    expect(config, 'there is no Config section').toBeDefined()
    expect(config!.label).toBe('Config')
    // MUTATION: swap Secrets and Repositories, or leave Workspace Settings out -> fails.
    expect(config!.tabs.map((t) => t.label)).toEqual(CONFIG_TABS)
    // MUTATION: put Config after Admin -> fails.
    // Voice it (voice-it.md §10) follows Admin, last.
    expect(App.SECTIONS.map((s) => s.id)).toEqual(['overview', 'work', 'automate', 'capacity', 'config', 'admin', 'voice'])
  })

  it('draws the five pages in the panel, and Config on the spine between Capacity and Admin', async () => {
    serve(ME(false), [PERSONAL, group('eng', 'member')])
    await app('/config/github')
    await waitFor(() => expect(document.querySelector('.sk-spine a[data-sec="config"]')).not.toBeNull())
    const spine = [...document.querySelectorAll('.sk-spine a[data-sec]')].map((a) => a.getAttribute('data-sec'))
    // MUTATION: leave Config out of the spine -> fails.
    expect(spine.indexOf('config')).toBe(spine.indexOf('capacity') + 1)
    const rows = [...document.querySelectorAll('.sk-panel .sk-pk .sk-pl')].map((e) => e.textContent)
    // MUTATION: list the panel's pages in another order -> fails.
    // MUTATION: leave People and roles or Workspace Settings in PANEL_PAGES.config -> fails.
    await waitFor(() => expect([...document.querySelectorAll('.sk-panel .sk-pk .sk-pl')].map((e) => e.textContent)).toEqual(CONFIG_PANEL))
    expect(rows.length).toBeGreaterThan(0)
    expect(document.querySelector('.sk-panel .sk-pk.is-on .sk-pl')?.textContent).toBe('GitHub access')
  })

  it('draws a personal workspace the same five pages: People and roles is no Config page now (S1e)', async () => {
    serve(ME(true, 'u-ana'), [PERSONAL])
    await app('/config/github')
    await waitFor(() => expect(document.querySelector('.sk-pfoot small')?.getAttribute('title')).toBe('ana.b@example.com'))
    await waitFor(() => expect([...document.querySelectorAll('.sk-panel .sk-pk .sk-pl')].map((e) => e.textContent)).toEqual(CONFIG_PANEL))
    expect(document.querySelector('.sk-pnote')?.textContent ?? '').not.toContain('People and roles')
  })

  it('knows a personal workspace from its own tenant, even for someone in no group', async () => {
    // `/v1/tenants/mine` answers empty for a member of no group: the personal
    // workspace is still the one in hand, as `me` says.
    serve(ME(false, 'u-ana'), [])
    await app('/config/github')
    await waitFor(() => expect(document.querySelector('.sk-pfoot small')?.getAttribute('title')).toBe('ana.b@example.com'))
    // MUTATION: read "personal" off the tenants list -> an empty list draws four steps, and this fails.
    await waitFor(() => expect([...document.querySelectorAll('.sk-panel .sk-pk .sk-pl')].map((e) => e.textContent)).toEqual(CONFIG_PANEL))
    const strip = await screen.findByRole('list', { name: 'Workspace setup steps' })
    expect(within(strip).getAllByRole('listitem')).toHaveLength(3)
  })

  it('takes Repositories, Setup and Access out of Work, and leaves Settings only Profile (API keys is Config › Secrets since SSC-UI)', async () => {
    const { App } = await routing()
    const work = App.SECTIONS.find((s) => s.id === 'work')!
    // MUTATION: leave Access in Work -> fails.
    for (const moved of ['repositories', 'setup', 'access']) expect(work.tabs.map((t) => t.id)).not.toContain(moved)
    vi.resetModules()
    const { PANEL_PAGES } = await import('../Spine')
    // MUTATION: leave Setup in the Work panel -> fails.
    expect(PANEL_PAGES.work.map((p) => p.key)).toEqual(['agents', 'workflows', 'runs', 'timeline'])
    // MUTATION: leave MCP servers under Profile -> fails.
    expect(PANEL_PAGES.profile.map((p) => p.label)).toEqual(['Profile'])
  })
})

describe('every old address lands on its new one', () => {
  const MOVED: readonly [string, string][] = [
    ['/access', '/config/github'],
    // GA-MOVE-VIEWS: Members was People and roles' tab, Browser logins Secrets'.
    // Members' GitHub is a fold of the workspace page's People tab now: the
    // workspace in hand's, named once a choice names it (App.tsx).
    ['/access?view=members', '/admin/workspaces?tab=people'],
    ['/access?view=logins', '/config/secrets?view=logins'],
    ['/repositories', '/config/repositories'],
    ['/repositories/register', '/config/repositories/register'],
    ['/repositories/tokens', '/config/repositories/tokens'],
    ['/repositories/tokens/permissions', '/config/repositories/tokens/permissions'],
    ['/repositories/acme%2Fapi', '/config/repositories/acme%2Fapi'],
    ['/repositories/acme%2Fapi/graph?view=tests&q=src', '/config/repositories/acme%2Fapi/graph?view=tests&q=src'],
    ['/repositories?page=qa-targets', '/config/repositories?page=qa-targets'],
    ['/setup', '/admin/workspaces?tab=setup'],
    ['/settings/workspace', '/admin/workspaces?tab=settings'],
    ['/settings/workspace/secrets', '/config/secrets'],
    ['/settings/workspace/secrets?action=rotate&name=gh-token', '/config/secrets?action=rotate&name=gh-token'],
    ['/settings/mcp-servers', '/config/mcp-servers'],
    ['/settings/people', '/admin/workspaces?tab=people'],
    // The pages that left Config for the workspace page (admin routes lane).
    ['/config/people', '/admin/workspaces?tab=people'],
    ['/config/people?view=members', '/admin/workspaces?tab=people'],
    ['/config/workspace', '/admin/workspaces?tab=settings'],
    ['/config/workspace/setup', '/admin/workspaces?tab=setup'],
    // Add a new workspace is no workspace's tab: it keeps its address.
    ['/config/workspace?part=new', '/config/workspace?part=new'],
    ['/config', '/config/github'],
  ]

  it.each(MOVED)('%s -> %s', async (old, now) => {
    const { land } = await routing()
    // MUTATION: drop any one entry of the old-path table in paths.ts -> its row fails.
    expect(land(old)).toBe(now)
  })

  it('round-trips every new address, so a Config link is written once and read back the same', async () => {
    const { land } = await routing()
    for (const [, now] of MOVED) expect(land(now), now).toBe(now)
  })

  it('lands the addresses the pages and the old hash router still name', async () => {
    const { App, paths } = await routing()
    const OLD: readonly [string, string][] = [
      ['work/access', '/config/github'],
      ['work/setup', '/admin/workspaces?tab=setup'],
      ['work/repositories', '/config/repositories'],
      ['work/repositories?repo=acme%2Fapi&tab=settings', '/config/repositories/acme%2Fapi/settings'],
      ['work/repositories?page=qa-targets', '/config/repositories?page=qa-targets'],
      ['settings/workspace', '/admin/workspaces?tab=settings'],
      ['settings/workspace/secrets?action=add', '/config/secrets?action=add'],
      ['settings/mcp-servers', '/config/mcp-servers'],
      ['settings/people', '/admin/workspaces?tab=people'],
      ['config/people', '/admin/workspaces?tab=people'],
      ['config/workspace', '/admin/workspaces?tab=settings'],
      ['config/workspace?part=setup', '/admin/workspaces?tab=setup'],
    ]
    for (const [address, path] of OLD) {
      // MUTATION: let addressToPath write the old path for an old address -> fails.
      expect(paths.addressToPath(address), address).toBe(path)
      // MUTATION: drop the address rewrite in fromAddress -> `#work/access` opens an agent called "access" and this fails.
      expect(paths.addressToPath(App.canonical(App.fromAddress(address))), `#${address}`).toBe(path)
    }
  })

  it('keeps the plugin\'s and the API\'s anchors on the setup page', async () => {
    const { paths } = await routing()
    // `/setup#workspace` is what swarm_api's notifications link to.
    // The checklist is the workspace page's Setup tab since the admin routes lane.
    expect(paths.pathToAddress('/setup', '', '#workspace')?.address).toBe('admin/workspaces?tab=setup')
  })

  it('rewrites the bar of an old bookmark in place', async () => {
    serve(ME(false), [PERSONAL, group('eng', 'admin')])
    await app('/settings/mcp-servers')
    // MUTATION: drop the normalise to the new path -> the bar keeps /settings/mcp-servers and this fails.
    await waitFor(() => expect(window.location.pathname).toBe('/config/mcp-servers'))
    expect(await screen.findByRole('heading', { level: 1, name: 'MCP servers' })).toBeTruthy()
  })
})

describe('the workspace secrets one-time link', () => {
  const linkToken = () => ['lnk', 'tok'].join('') + 'Zq4'.repeat(10)
  const LIST = { tenant_id: 'eng', can_manage: true, secrets: [], platform_credentials: { runner_provider_keys: [], pool_accounts: { readable: true, accounts: [] } }, note: 'n' }
  const CONSUMERS = { consumers: [], kinds: ['api_key'], providers: ['other'] }

  it('opens Config › Secrets with its add form, and the token never stays in the bar', async () => {
    const token = linkToken()
    serve(ME(false), [PERSONAL, group('eng', 'admin')], (url) =>
      url.startsWith('/v1/workspace/secrets/consumers') ? CONSUMERS : url.startsWith('/v1/workspace/secrets') ? LIST : undefined,
    )
    const { SECRETS_LINK_PATH } = await import('../paths')
    // The path the API mints (swarm_api `WorkspaceSecrets.mint_link`): unchanged.
    expect(SECRETS_LINK_PATH).toBe('/settings/workspace/secrets')
    await app(`/settings/workspace/secrets?action=add&t=${token}`)
    // MUTATION: route the link's path to Workspace Settings instead -> no add form and this fails.
    expect(await screen.findByRole('form', { name: /add a secret/i })).toBeTruthy()
    expect(screen.getByText('Opened from a one-time link')).toBeTruthy()
    await waitFor(() => expect(window.location.pathname).toBe('/config/secrets'))
    // MUTATION: carry `t` through the redirect -> fails.
    expect(window.location.href).not.toContain(token)
    expect(withoutWorkspace(window.location.search)).toBe('?action=add')
  })
})

// THE ADMIN REFUSAL CASES ALLOW FOR A SLOW APP LOAD (issue 410). One case,
// "/admin/workspaces" below, timed out at 30s on a merge train's starved
// runner. Each case loads the whole app afresh, and it must: api.ts reads
// VITE_LIVE once, as it loads, and fetch.ts keeps settled reads in module
// state. Measured on 2026-11-24 in a 6-CPU agent container: one app load
// (`vi.resetModules()`, `import('../App')`, render, `screenLoaded()`) took
// 0.3-0.8s (median ~0.43s) unthrottled and 1.0-2.3s (median ~1.1s) pinned to
// one processor with two busy loops beside it; nearly all of it is the import.
// The refusal itself lands within milliseconds of the load, in both.
//
// No race of help.vq055.test.tsx's kind (issue 400) is here: these cases wait
// for the refusal itself, which, once both reads have answered, depends only
// on those reads and the route, so it does not go again; and the bar's rewrite
// of `/admin` runs in App's mount effect, before either read can answer.
// What is left is time, so, as there: each wait is 10s, not setup.ts' 2s,
// still a failure with a named message and not a hang, and each case's own
// timeout leaves the waits room to run out first. A case loads the app once:
// a loop of addresses in one case is a case per address, so a slow load costs
// one address its limit, not the next ones theirs.
const WAIT = { timeout: 10_000 }
const CASE_TIMEOUT = 60_000

describe('Admin is drawn only for an admin (CONFIG-NAV)', () => {
  // SOMEONE WHO ADMINISTERS NOTHING IS TOLD SO IN PLACE (visual QA pass 1
  // admin-shell-23, part of archived issue 2596; owner 2026-10-28 reversed CONFIG-NAV's
  // redirect to Overview for this case): the address stays, and the page's
  // place says which page, the role and the workspace, with a link to Overview.
  it('refuses a member in place at /admin/limits, and draws Admin as their Workspaces alone', async () => {
    serve(ME(false), [PERSONAL, group('eng', 'member')])
    await app('/admin/limits')
    // MUTATION: keep the redirect to Overview (or drop the refusal) -> this is not found.
    const refusal = await waitFor(() => {
      const r = document.querySelector<HTMLElement>('[data-refused="admin"]')
      expect(r, 'no refusal').not.toBeNull()
      return r!
    }, WAIT)
    // In the refusal, not anywhere in the app: a query over the whole
    // document is slow, and a role query slowest -- 3.3s unthrottled and ~10s
    // on one busy processor for this link (jsdom computes each element's role
    // and name against the shipped sheet).
    expect(within(refusal).getByText('Pool limits is for platform admins')).toBeTruthy()
    expect(refusal.textContent).toMatch(/You are a member of \S+/)
    expect(within(refusal).getByRole('link', { name: 'Open Overview' })).toBeTruthy()
    expect(window.location.pathname).toBe('/admin/limits')
    // A member of a group workspace reaches Admin › Workspaces (owner, 3 November), and nothing else there.
    await waitFor(() => expect(document.querySelector('.sk-spine a[data-sec="admin"]')?.getAttribute('href')).toBe('/admin/workspaces'), WAIT)
  }, CASE_TIMEOUT)

  // QA1B-04 review: the owner of a personal workspace is its admin, as the
  // panel foot says, even when `/v1/tenants/mine` carries no stored role for it.
  // admin2-02 (visual QA pass 2, part of archived issue 2694): "You are an admin of <their own
  // workspace>" read as if they qualified; the refusal says it is their own.
  it('tells the personal-workspace owner it is their own workspace, with no stored role', async () => {
    const { role: _stored, ...unroled } = PERSONAL
    serve(ME(false, 'u-ana'), [unroled])
    await app('/admin/limits')
    await waitFor(() => expect(document.querySelector('[data-refused="admin"]')).not.toBeNull(), WAIT)
    const said = document.querySelector('[data-refused="admin"]')!.textContent
    // MUTATION: name the role by `roleOf` alone -> "your role in ... was not read" and this fails.
    expect(said).not.toContain('was not read')
    expect(said).toMatch(/You are not a platform admin · \S.* is your own workspace/)
    expect(said).not.toContain('an admin of')
  }, CASE_TIMEOUT)

  // QA1B-04 review: the refusal is drawn in the page's frame -- the gutter of
  // `.app` and the head of `PageHead` -- not flush against the panel.
  it('draws the refusal inside the page frame, under a head titled by the page', async () => {
    serve(ME(false), [PERSONAL, group('eng', 'member')])
    await app('/admin/people')
    await waitFor(() => expect(document.querySelector('[data-refused="admin"]')).not.toBeNull(), WAIT)
    const refusal = document.querySelector('[data-refused="admin"]')!
    // MUTATION: draw `<AdminRoleRefusal/>` alone in the children's place -> no frame and this fails.
    const work = refusal.closest('main.work')
    expect(work).not.toBeNull()
    expect(work!.parentElement!.classList.contains('app')).toBe(true)
    expect(work!.querySelector('.c-phead h1')?.textContent).toBe('Platform people')
    // The inset is `.app`'s own: a gutter on both sides at every width.
    const css = readFileSync(join(__dirname, '..', 'styles.css'), 'utf8')
    expect(css).toMatch(/\n\.app \{[^}]*padding: 0 var\(--app-pad\) 48px;/)
  }, CASE_TIMEOUT)

  // One test per address: each has its own time limit and a failure names the address.
  it.each(['/admin/tenants', '/admin/people', '/admin/workspaces', '/admin'])('refuses a member in place at the Admin address %s, deep links included', async (path) => {
    serve(ME(false), [PERSONAL])
    await app(path)
    // MUTATION: drop the refusal for a member (render the page's children) -> no refusal, and this fails.
    await waitFor(() => expect(document.querySelector('[data-refused="admin"]'), `${path}: no refusal`).not.toBeNull(), WAIT)
    // `/admin` is written as its first page; either way it stays in Admin.
    expect(window.location.pathname, path).toBe(path === '/admin' ? '/admin/limits' : path)
  }, CASE_TIMEOUT)

  it('does not redirect while either read is in flight', async () => {
    serve(null, [PERSONAL])
    await app('/admin/limits')
    await new Promise((r) => setTimeout(r, 30))
    // MUTATION: treat an unread session as "not an admin" -> redirected and this fails.
    expect(window.location.pathname).toBe('/admin/limits')
  }, CASE_TIMEOUT)

  // A case each (issue 410): one app load per case.
  it.each([
    ['a platform admin', '/admin/limits', ME(true), [PERSONAL]],
    ['a workspace admin', '/admin/workspaces', ME(false), [PERSONAL, group('eng', 'admin')]],
  ] as const)('keeps %s where they asked to go, %s', async (who, path, me, mine) => {
    serve(me, [...mine])
    await app(path)
    await waitFor(() => expect(document.querySelector('.sk-spine a[data-sec="admin"]'), `${who}: no Admin on the spine`).not.toBeNull(), WAIT)
    expect(window.location.pathname, who).toBe(path)
  }, CASE_TIMEOUT)
})

describe('a workspace admin on a platform Admin page is refused in place, and a bare /admin goes to Workspaces you admin (ADMIN-REDIRECT)', () => {
  // owner 2026-10-24, "Redirect, in a later lane": the nav never links a
  // workspace admin to a platform page, and a typed or bookmarked one sent
  // them to the one Admin page they are shown. Visual QA pass 2 admin2-01
  // (part of archived issue 2694) applies owner 2026-10-28's admin-shell-23 rule to them
  // too: a platform page is refused in place, with a link to Workspaces you
  // admin; only the bare /admin, Admin itself, still lands there.
  // Not /admin/people since ADMIN-PEOPLE-ROLES (part of archived issue 2157): a workspace
  // admin has a scoped People and roles page there (the case below).
  const PLATFORM_PAGES = ['/admin/limits', '/admin/tenants', '/admin/runner-sizes', '/admin/counts', '/admin']

  // One case per address (issue 410): five app loads in one case were five
  // chances at its one time limit, and a failure names the address.
  it.each(PLATFORM_PAGES)('refuses a workspace admin in place on the platform Admin address %s, and sends the bare /admin to /admin/workspaces', async (path) => {
    serve(ME(false), [PERSONAL, group('eng', 'admin')])
    await app(path)
    if (path === '/admin') {
      await waitFor(() => expect(window.location.pathname, path).toBe('/admin/workspaces'), WAIT)
    } else {
      // MUTATION: redirect the workspace admin again -> no refusal, and the address changes.
      await waitFor(() => expect(document.querySelector('[data-refused="admin"]')?.textContent, path).toContain('is for platform admins'), WAIT)
      expect(window.location.pathname, path).toBe(path)
    }
    expect(document.querySelector('.sk-spine a[data-sec="admin"]'), path).not.toBeNull()
  }, CASE_TIMEOUT)

  it('renders Platform people at /admin/people for a workspace admin instead of redirecting (ADMIN-PEOPLE-ROLES)', async () => {
    const scoped = {
      scope: 'workspaces',
      workspaces: [{ tenant_id: 'eng', group: 'eng@example.com', display_name: 'Engineering', default_role: 'member', unavailable: false }],
      workspaces_error: null,
      people: [{ email: 'ana.b@example.com', display_name: null, roles: { eng: 'admin' }, last_active: null }],
      count: 1,
      pending: 0,
    }
    serve(ME(false), [PERSONAL, group('eng', 'admin')], (url) => (url.includes('/v1/admin/people') ? scoped : undefined))
    await app('/admin/people')
    await screen.findByRole('heading', { name: 'Platform people', level: 1 }, WAIT)
    await waitFor(() => expect(document.querySelector('.pp-grid th[data-tenant="eng"]')).not.toBeNull(), WAIT)
    await new Promise((r) => setTimeout(r, 30))
    // MUTATION: keep People out of a workspace admin's Admin pages -> the
    // redirect sends them to /admin/workspaces and this fails.
    expect(window.location.pathname).toBe('/admin/people')
    const rows = [...document.querySelectorAll('.sk-panel .sk-pk .sk-pl')].map((e) => e.textContent)
    // Their workspaces' group, then the In Automate links (CONFIG-PANEL-E); no platform page.
    expect(rows.slice(0, 2)).toEqual(['Platform people', 'Workspaces'])
    expect(rows.join(' ')).not.toMatch(/Pool limits|Runner sizes|Tenants|Platform counts/)
    // The Admin item still lands on Workspaces you admin, as ADMIN-REDIRECT drew it.
    expect(document.querySelector('.sk-spine a[data-sec="admin"]')?.getAttribute('href')).toBe('/admin/workspaces')
  }, CASE_TIMEOUT)

  it('rewrites the bare /admin in place, so Back does not return to it', async () => {
    serve(ME(false), [PERSONAL, group('eng', 'admin')])
    const push = vi.spyOn(window.history, 'pushState')
    await app('/admin')
    await waitFor(() => expect(window.location.pathname).toBe('/admin/workspaces'), WAIT)
    // MUTATION: navigate with `go` (a push) -> Back lands on /admin/limits again.
    expect(push).not.toHaveBeenCalled()
    push.mockRestore()
  }, CASE_TIMEOUT)

  // One case per page and one per role (issue 410): one app load per case.
  it.each(PLATFORM_PAGES.filter((p) => p !== '/admin'))('never redirects a platform admin, from the Admin page %s', async (path) => {
    serve(ME(true), [PERSONAL, group('eng', 'admin')])
    await app(path)
    await waitFor(() => expect(document.querySelector('.sk-spine a[data-sec="admin"]'), `${path}: no Admin on the spine`).not.toBeNull(), WAIT)
    await new Promise((r) => setTimeout(r, 30))
    // MUTATION: redirect on the stored role alone -> a platform admin who
    // also administers a group is sent away and this fails.
    expect(window.location.pathname, path).toBe(path)
  }, CASE_TIMEOUT)

  it.each(['member', 'viewer'])('refuses a %s in place, never sending them to Workspaces you admin', async (role) => {
    serve(ME(false), [PERSONAL, group('eng', role)])
    await app('/admin/tenants')
    // MUTATION: send everyone refused to /admin/workspaces -> this fails.
    await waitFor(() => expect(document.querySelector('[data-refused="admin"]'), `${role}: no refusal`).not.toBeNull(), WAIT)
    expect(window.location.pathname, role).toBe('/admin/tenants')
  }, CASE_TIMEOUT)

  it('does not redirect a workspace admin while the identity read is in flight', async () => {
    serve(null, [PERSONAL, group('eng', 'admin')])
    await app('/admin/limits')
    await new Promise((r) => setTimeout(r, 30))
    // MUTATION: decide on `/v1/tenants/mine` alone -> a platform admin whose
    // `/v1/tenants/me` is still loading would be redirected; this fails.
    expect(window.location.pathname).toBe('/admin/limits')
  }, CASE_TIMEOUT)
})

describe('the setup strip (proposal E)', () => {
  // ONE CASE PER PAGE, NOT ONE LOOP (archived pull request 2305's CI, 2026-10-25): seven full
  // app mounts in one case overran the 30s test timeout on a slow runner, and
  // the timed-out loop went on mounting pages into the next case, which then
  // found two setup strips. Each page now has its own timeout and cleanup.
  // The strip lands ~1.7s after App mounts on an idle machine, close to
  // setup.ts' 2s `asyncUtilTimeout`, so its own wait is 10s: still a failure,
  // not a hang (MCP-LEAD-FORM, 2026-10-25).
  const STRIP_WAIT = { timeout: 10_000 }
  // People and roles and Workspace Settings are the workspace page's tabs now,
  // and the page draws its own setup chip and checklist (WorkspacePage.tsx).
  it.each(['/config/github', '/config/repositories', '/config/secrets', '/config/mcp-servers'])(
    'runs across every Config page: %s',
    async (path) => {
      serve(ME(false), [PERSONAL, group('eng', 'admin')])
      await app(path)
      // MUTATION: mount the strip on GitHub access only -> every other row fails.
      const strip = await screen.findByRole('list', { name: 'Workspace setup steps' }, STRIP_WAIT)
      expect(within(strip).getAllByRole('listitem').length, path).toBe(4)
    },
  )

  it('carries a compact form for the phone that names the next measured step (S2d)', async () => {
    serve(ME(false), [PERSONAL, group('eng', 'admin')])
    await app('/config/secrets')
    await screen.findByRole('list', { name: 'Workspace setup steps' }, STRIP_WAIT)
    await waitFor(() => expect(document.querySelector('.cfg-compact')?.textContent ?? '').toContain('Next: Choose repositories'), STRIP_WAIT)
    const compact = document.querySelector('.cfg-compact')!
    // MUTATION: drop the compact form -> the phone shows four stacked steps and this fails.
    expect(compact.textContent).toContain('Setup 1 of 4 steps')
    // MUTATION: link the compact form to Workspace setup while a step is next -> fails.
    expect(withWorkspace(compact.querySelector('a')?.getAttribute('href') ?? '', null)).toBe('/config/repositories')
    cleanup()
  })

  it('measures GitHub and repositories from the onboarding read and never calls an unread step done', async () => {
    vi.resetModules()
    // Named at run time, so the file's other cases run (and fail on their own) before the module exists.
    const mod = './../ConfigSetup'
    const { setupSteps } = (await import(/* @vite-ignore */ mod)) as {
      setupSteps: (doc: unknown, personal: boolean) => { label: string; state: string }[]
    }
    const steps = setupSteps(ONBOARDING, false)
    expect(steps.map((s) => s.label)).toEqual(['GitHub connected', 'Repositories chosen', 'Secrets set', 'People invited'])
    // MUTATION: read github_connected as todo -> fails.
    expect(steps.map((s) => s.state)).toEqual(['done', 'todo', 'unknown', 'unknown'])
    // MUTATION: count an unknown step as done -> fails.
    expect(steps.filter((s) => s.state === 'done')).toHaveLength(1)
    // No read: every step unknown, none done.
    expect(setupSteps(null, false).every((s) => s.state === 'unknown')).toBe(true)
    // A personal workspace has nobody to invite (S1e).
    expect(setupSteps(ONBOARDING, true).map((s) => s.label)).toEqual(['GitHub connected', 'Repositories chosen', 'Secrets set'])
  })
})
