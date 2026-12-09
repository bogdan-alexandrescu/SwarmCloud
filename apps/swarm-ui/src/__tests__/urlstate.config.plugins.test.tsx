// CONFIG › PLUGINS' VIEW STATE ON THE ADDRESS (issue 526 rows 1-6), mounted in
// App so the real router (fromAddress, canonical, the path helpers, `go` and
// the RouteParamsProvider) reads and writes it.
//
// WHAT EACH CASE HOLDS:
//   * rows 1-2: every catalogue card, a built-in's included, is a link to
//     /config/plugins/<id>; a plain click pushes it, and the address opened
//     fresh (a reload) draws that plugin's page;
//   * row 3: Add plugin is a link to /config/plugins/add, and that address
//     opens Add plugin;
//   * row 4: the catalogue's own plugin page draws its tabs and its
//     breadcrumb as links (?tab= on the plugin's address); a tab it does not
//     draw is said once ('Ignored tab=x') before Overview;
//   * row 5: ?filter= picks the scope shown, a chip writes it in place
//     (history.length does not grow), and a value it does not take is said
//     once before All;
//   * row 6: ?tab=<id> opens that tab of a plugin's page on Config and on
//     Admin; a tab is a link, a click pushes, and Back returns to the
//     previous tab; an unknown tab is said once before Overview.
//
// BREAK IT: draw a card a button, drop the add branch from fromAddress, give
// the page's tabs `onSelect`, keep the filter in useState, push a filter, or
// read the tab off useState -- the matching case fails.
//
// Stubbed fetch only; no network, no credentials. Placeholders only.

import { configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { serve, visible, type Handler } from './repofixture'
import { withoutWorkspace } from '../workspaceAddress'

const { ErrorBoundary } = await import('../ErrorBoundary')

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

type Json = Record<string, unknown>

const TENANT = 'team-a'
const BASE = `/v1/workspaces/${TENANT}`
const PLATFORM_ID = 'p-0a1b2c3d4e5f'
const OWN_ID = 'w-1a2b3c4d5e6f'
const BUILT_IN = 'builtin:gstack'
const BUILT_IN_PATH = '/config/plugins/builtin%3Agstack'

function me(admin: boolean): Json {
  return {
    tenant: { tenant_id: TENANT, kind: 'group', display_name: 'team-a@example.com' },
    principal: { email: 'ana.b@example.com', domain: 'example.com', groups: [], is_admin: admin },
    environment: 'dev',
    environment_declared: true,
  }
}

function selected(): Json {
  return {
    tenant_id: TENANT,
    plugins: { allowed: ['gstack'] },
    defaults: { plugins: { allowed: [] } },
    set_at: null,
    set_by: null,
    can_edit: true,
    catalogue: [],
  }
}

function catalogue(): Json {
  return {
    scope: 'workspace',
    tenant_id: TENANT,
    built_in: [
      { install_id: BUILT_IN, name: 'gstack', version: '1.92.55', runner_profiles: ['claude-code'], skills: { unattended: ['review', 'investigate'] } },
    ],
    platform_installs: [
      {
        install_id: PLATFORM_ID, name: 'lint-kit', version: '2.4.0', description: 'Linters for every step',
        source: { kind: 'github', repository: 'example-org/lint-kit' },
        components: { skills: 3, commands: 0, agents: 0, hooks: 0, mcp_servers: 0 },
      },
    ],
    installs: [
      {
        install_id: OWN_ID, name: 'docs-helper', version: '0.3.1',
        source: { kind: 'github', repository: 'example-org/example-repo' },
        components: { skills: 1, commands: 0, agents: 0, hooks: 0, mcp_servers: 0 },
      },
    ],
    can_install: true,
  }
}

function version(): Json {
  return {
    version_id: 'v-000001', current: true, version: '0.3.1',
    manifest: { version: '0.3.1', license: 'MIT', description: 'Writes the docs', user_config: [] },
    source: { kind: 'github', repository: 'example-org/example-repo', commit: 'abc123'.padEnd(40, '0') },
    runnable_sha256: 'sha256:' + 'd'.repeat(64),
    components: { skills: [{ name: 'write-docs' }], hooks: [], mcp_servers: [], commands: [], agents: [] },
    requires: { runtimes: [], profiles: ['claude-code'] },
    hosts: [],
  }
}

async function mountApp(path: string, admin = false, extra: Handler = () => null) {
  serve((m, url, body) => {
    const own = extra(m, url, body)
    if (own !== null) return own
    const at = url.split('?')[0]!
    if (url.includes('/v1/tenants/mine')) return { status: 200, body: [] }
    if (url.includes('/v1/tenants/me')) return { status: 200, body: me(admin) }
    if (m !== 'GET') return null
    if (at === '/v1/plugins') return { status: 200, body: selected() }
    if (at === `${BASE}/plugin-catalogue`) return { status: 200, body: catalogue() }
    if (at === `${BASE}/plugin-defaults`) return { status: 200, body: { tenant_id: TENANT, defaults: [], can_edit: true } }
    if (at.endsWith('/versions')) return { status: 200, body: { versions: [version()] } }
    return null
  })
  vi.stubEnv('VITE_LIVE', '1')
  vi.resetModules()
  const mod = await import('../App')
  window.history.replaceState(null, '', path)
  return render(
    <ErrorBoundary>
      <mod.App />
    </ErrorBoundary>,
  )
}

// The bar without `workspace=` (issue 521); this file is about the plugin pages' own keys.
const bar = () => window.location.pathname + withoutWorkspace(window.location.search)
const hrefOf = (el: HTMLElement) => {
  const h = el.getAttribute('href') ?? ''
  const q = h.indexOf('?')
  return q === -1 ? h : h.slice(0, q) + withoutWorkspace(h.slice(q))
}
const notices = () => screen.queryAllByRole('status').map((n) => visible(n)).filter((t) => t.startsWith('Ignored') || t.endsWith('not found.'))
const grid = () => screen.findByRole('list', { name: 'The plugin catalogue' })

describe('rows 1 and 2: every card is a link to its plugin’s page', () => {
  it('draws the built-in card a link beside the installs’, and a click pushes its address', async () => {
    window.history.pushState(null, '', '/')
    await mountApp('/config/plugins')
    const cards = within(await grid()).getAllByRole('listitem')
    // MUTATION: draw the built-in card a button -> it has no link and this fails.
    expect(cards.map((c) => hrefOf(within(c).getByRole('link', { name: /^Open / })))).toEqual([BUILT_IN_PATH, `/config/plugins/${PLATFORM_ID}`, `/config/plugins/${OWN_ID}`])
    expect(within(cards[0]!).queryByRole('button', { name: 'Open gstack' })).toBeNull()
    const before = window.history.length
    fireEvent.click(within(cards[0]!).getByRole('link', { name: 'Open gstack' }))
    await waitFor(() => expect(bar()).toBe(BUILT_IN_PATH))
    expect(window.history).toHaveLength(before + 1)
    expect(await screen.findByRole('heading', { name: /gstack/ })).toBeTruthy()
  })

  it('opens a built-in’s page from its address alone, as a reload does', async () => {
    await mountApp(BUILT_IN_PATH)
    const tabs = await screen.findByRole('tablist', { name: 'gstack' })
    expect(within(tabs).getByRole('tab', { name: 'Overview' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.queryByRole('list', { name: 'The plugin catalogue' })).toBeNull()
    expect(bar()).toBe(BUILT_IN_PATH)
  })

  it('says a plugin the catalogue does not hold is not found, then draws the catalogue', async () => {
    await mountApp('/config/plugins/builtin%3Anone')
    await grid()
    expect(notices()).toEqual(['Plugin in this link not found.'])
  })
})

describe('row 3: Add plugin has an address', () => {
  it('draws Add plugin a link to /config/plugins/add, and that address opens it', async () => {
    await mountApp('/config/plugins')
    await grid()
    const add = screen.getByRole('link', { name: 'Add plugin' })
    // MUTATION: draw it a button that sets state -> no link and this fails.
    expect(hrefOf(add)).toBe('/config/plugins/add')
    fireEvent.click(add)
    await waitFor(() => expect(bar()).toBe('/config/plugins/add'))
    expect(await screen.findByRole('button', { name: 'Install' })).toBeTruthy()
  })

  it('opens Add plugin from its address alone, its breadcrumb a link back', async () => {
    await mountApp('/config/plugins/add')
    expect(await screen.findByRole('button', { name: 'Install' })).toBeTruthy()
    expect(bar()).toBe('/config/plugins/add')
    const crumb = screen.getAllByRole('navigation', { name: 'Breadcrumb' }).at(-1)!
    expect(hrefOf(within(crumb).getByRole('link', { name: 'Plugins' }))).toBe('/config/plugins')
  })

  it('after an install, its Settings is the new plugin’s address, and the bar shows it', async () => {
    window.history.pushState(null, '', '/')
    await mountApp('/config/plugins/add', false, (m, url) => {
      if (m === 'GET' && url === `${BASE}/plugin-catalogue/intakes/i-0001`) {
        return { status: 200, body: { intake_id: 'i-0001', state: 'pinned', install_id: OWN_ID, version_id: 'v-000001' } }
      }
      if (m === 'POST' && url === `${BASE}/plugin-catalogue/installs`) return { status: 202, body: { intake_id: 'i-0001', state: 'running', install_id: null } }
      return null
    })
    const install = await screen.findByRole('button', { name: 'Install' })
    fireEvent.change(screen.getByLabelText(/^Repository/, { selector: 'input' }), { target: { value: 'example-org/example-repo' } })
    fireEvent.change(screen.getByLabelText('Tag, branch or commit'), { target: { value: 'v0.3.1' } })
    fireEvent.click(install)
    fireEvent.click(await screen.findByRole('button', { name: 'Check' }))
    const preview = await screen.findByRole('region', { name: 'What the plugin contains' })
    const settings = await within(preview).findByRole('link', { name: 'Settings' })
    // MUTATION: open the installed plugin in-page (state) -> no address to follow.
    expect(hrefOf(settings)).toBe(`/config/plugins/${OWN_ID}?tab=settings`)
    const before = window.history.length
    fireEvent.click(settings)
    await waitFor(() => expect(bar()).toBe(`/config/plugins/${OWN_ID}?tab=settings`))
    expect(window.history).toHaveLength(before + 1)
  })
})

describe('row 4: the catalogue’s plugin page draws its tabs and breadcrumb as links', () => {
  it('a built-in’s Overview tab and its breadcrumb are links', async () => {
    await mountApp(BUILT_IN_PATH)
    const tabs = await screen.findByRole('tablist', { name: 'gstack' })
    // MUTATION: give the strip onSelect -> the tab is a button with no href.
    const overview = within(tabs).getByRole('tab', { name: 'Overview' })
    expect(overview.tagName).toBe('A')
    expect(hrefOf(overview)).toBe(BUILT_IN_PATH)
    const crumb = screen.getAllByRole('navigation', { name: 'Breadcrumb' }).at(-1)!
    expect(hrefOf(within(crumb).getByRole('link', { name: 'Plugins' }))).toBe('/config/plugins')
  })

  it('a one-time link’s plugin page links its tabs to the plugin’s address', async () => {
    vi.stubEnv('VITE_LIVE', '1')
    vi.resetModules()
    serve((_m, url) => {
      const at = url.split('?')[0]!
      if (at === '/v1/plugins') return { status: 200, body: selected() }
      if (at === `${BASE}/plugin-catalogue`) return { status: 200, body: catalogue() }
      if (at === `${BASE}/plugin-defaults`) return { status: 200, body: { tenant_id: TENANT, defaults: [], can_edit: true } }
      return null
    })
    const { ConfigPluginsScreen } = await import('../ConfigPlugins')
    const token = crypto.randomUUID().replaceAll('-', '')
    render(<ConfigPluginsScreen link={{ install_id: OWN_ID, field: 'style', token }} />)
    const tabs = await screen.findByRole('tablist', { name: 'docs-helper' })
    expect(within(tabs).getByRole('tab', { name: 'Settings' }).getAttribute('aria-selected')).toBe('true')
    expect(within(tabs).getAllByRole('tab').map(hrefOf)).toEqual([`/config/plugins/${OWN_ID}`, `/config/plugins/${OWN_ID}?tab=settings`])
  })

  it('says a tab a built-in does not draw once, then draws Overview', async () => {
    await mountApp(`${BUILT_IN_PATH}?tab=settings`)
    const tabs = await screen.findByRole('tablist', { name: 'gstack' })
    expect(within(tabs).getByRole('tab', { name: 'Overview' }).getAttribute('aria-selected')).toBe('true')
    expect(notices()).toEqual(['Ignored tab=settings'])
  })
})

describe('row 5: the catalogue filter rides as ?filter=', () => {
  it('opens on the filter the address names', async () => {
    await mountApp('/config/plugins?filter=platform')
    const cards = within(await grid()).getAllByRole('listitem')
    expect(cards.map((c) => within(c).getByRole('link', { name: /^Open / }).getAttribute('aria-label'))).toEqual(['Open lint-kit'])
    expect(screen.getByRole('button', { name: /^Platform/ }).getAttribute('aria-pressed')).toBe('true')
    expect(bar()).toBe('/config/plugins?filter=platform')
  })

  it('writes a chip in place: the bar follows, history.length does not grow', async () => {
    window.history.pushState(null, '', '/')
    await mountApp('/config/plugins')
    await grid()
    await waitFor(() => expect(bar()).toBe('/config/plugins'))
    const before = window.history.length
    fireEvent.click(screen.getByRole('button', { name: /^Built in/ }))
    await waitFor(() => expect(bar()).toBe('/config/plugins?filter=built_in'))
    expect(within(await grid()).getAllByRole('listitem')).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: /^All/ }))
    await waitFor(() => expect(bar()).toBe('/config/plugins'))
    // MUTATION: push for a chip and history.length is before + 2.
    expect(window.history).toHaveLength(before)
  })

  it('says a filter it does not take once, then shows All', async () => {
    await mountApp('/config/plugins?filter=bogus')
    expect(within(await grid()).getAllByRole('listitem')).toHaveLength(3)
    expect(screen.getByRole('button', { name: /^All/ }).getAttribute('aria-pressed')).toBe('true')
    expect(notices()).toEqual(['Ignored filter=bogus'])
  })
})

describe('row 6: a plugin page’s tab rides as ?tab=', () => {
  it('Config: opens the tab the address names; a tab is a link, a click pushes and Back returns', async () => {
    window.history.pushState(null, '', '/')
    await mountApp(`/config/plugins/${OWN_ID}?tab=versions`)
    const tabs = await screen.findByRole('tablist', { name: 'docs-helper' })
    expect(within(tabs).getByRole('tab', { name: 'Versions' }).getAttribute('aria-selected')).toBe('true')
    expect(bar()).toBe(`/config/plugins/${OWN_ID}?tab=versions`)
    const usage = within(tabs).getByRole('tab', { name: 'Usage' })
    // MUTATION: draw the strip with onSelect -> the tab has no href.
    expect(hrefOf(usage)).toBe(`/config/plugins/${OWN_ID}?tab=usage`)
    const before = window.history.length
    fireEvent.click(usage)
    await waitFor(() => expect(bar()).toBe(`/config/plugins/${OWN_ID}?tab=usage`))
    expect(window.history).toHaveLength(before + 1)
    await waitFor(() => expect(within(screen.getByRole('tablist', { name: 'docs-helper' })).getByRole('tab', { name: 'Usage' }).getAttribute('aria-selected')).toBe('true'))
    window.history.back()
    await waitFor(() => expect(bar()).toBe(`/config/plugins/${OWN_ID}?tab=versions`))
    await waitFor(() => expect(within(screen.getByRole('tablist', { name: 'docs-helper' })).getByRole('tab', { name: 'Versions' }).getAttribute('aria-selected')).toBe('true'))
  })

  it('Admin: opens the tab the address names, and its tabs link /admin/plugins/<id>?tab=', async () => {
    await mountApp(`/admin/plugins/${PLATFORM_ID}?tab=usage`, true)
    const tabs = await screen.findByRole('tablist', { name: /lint-kit|docs-helper|p-0a1b2c3d4e5f/ })
    expect(within(tabs).getByRole('tab', { name: 'Usage' }).getAttribute('aria-selected')).toBe('true')
    expect(bar()).toBe(`/admin/plugins/${PLATFORM_ID}?tab=usage`)
    expect(within(tabs).getAllByRole('tab').map(hrefOf)).toEqual([
      `/admin/plugins/${PLATFORM_ID}`,
      `/admin/plugins/${PLATFORM_ID}?tab=versions`,
      `/admin/plugins/${PLATFORM_ID}?tab=usage`,
    ])
    fireEvent.click(within(tabs).getByRole('tab', { name: 'Versions' }))
    await waitFor(() => expect(bar()).toBe(`/admin/plugins/${PLATFORM_ID}?tab=versions`))
    window.history.back()
    await waitFor(() => expect(bar()).toBe(`/admin/plugins/${PLATFORM_ID}?tab=usage`))
    await waitFor(() => {
      const after = screen.getByRole('tablist', { name: /lint-kit|docs-helper|p-0a1b2c3d4e5f/ })
      expect(within(after).getByRole('tab', { name: 'Usage' }).getAttribute('aria-selected')).toBe('true')
    })
  })

  it('says a tab the page does not draw once, then draws Overview', async () => {
    await mountApp(`/config/plugins/${OWN_ID}?tab=bogus`)
    const tabs = await screen.findByRole('tablist', { name: 'docs-helper' })
    expect(within(tabs).getByRole('tab', { name: 'Overview' }).getAttribute('aria-selected')).toBe('true')
    expect(notices()).toEqual(['Ignored tab=bogus'])
  })
})
