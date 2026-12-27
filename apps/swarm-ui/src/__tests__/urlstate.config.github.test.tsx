// CONFIG › GITHUB ACCESS' VIEW STATE ON THE ADDRESS (issue 526 rows 7-12),
// mounted in App so the real router (fromAddress, canonical, popstate and the
// RouteParamsProvider) reads and writes it.
//
// WHAT EACH CASE HOLDS:
//   * row 7: a tab change goes through the router as ?view=, pushed, so Back
//     returns to Connection;
//   * row 8: Connection and Choose repositories are links to their addresses;
//   * row 9: the tab is the route's, so a navigation to ?view=choose while the
//     page is mounted switches it;
//   * row 10: ?owner= opens the chooser on that owner, over the one a phone
//     stored, and picking another owner writes it in place;
//   * row 11: ?q=, ?page= and ?only= are the chooser's search, page and
//     filter, read on open and written in place;
//   * row 12: any other ?view= is said once ('Ignored view=x') before
//     Connection.
//
// BREAK IT: write the tab with history.replaceState, give the strip
// `onSelect`, copy the view into useState, keep the owner, the search, the
// page or the filter in useState, or fall back silently -- the matching case
// fails.
//
// Stubbed fetch only; no network, no credentials. Placeholders only.

import { configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { serve, visible } from './repofixture'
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
  vi.unstubAllGlobals()
  localStorage.clear()
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})

type Json = Record<string, unknown>

const TENANT = 'eng'
const KEY = 'swarm.access.owner'
const ID = (n: number) => `repo_${String(n).padStart(16, '0')}`

function me(): Json {
  return {
    tenant: { tenant_id: TENANT, kind: 'group', display_name: 'eng@example.com' },
    principal: { email: 'ana.b@example.com', domain: 'example.com', groups: [], is_admin: false },
    environment: 'dev',
    environment_declared: true,
  }
}

const CONNECTION = {
  connection_id: 'github:eng:abc',
  forge: 'github',
  method: 'app_user',
  forge_login: 'octo-dev',
  forge_user_id: 42,
  token_id: 'tok_u',
  secret_name: `swarm-tenant-eng-git-u-${'0'.repeat(16)}`,
  state: 'active',
  failure: null,
  access_expires_at: new Date(Date.now() + 7 * 3600_000).toISOString(),
  refresh_expires_at: null,
  refreshed_at: new Date(Date.now() - 600_000).toISOString(),
  refreshing: false,
  created_at: new Date().toISOString(),
  connected_at: new Date().toISOString(),
  revoked_at: null,
}

const OWNER = (owner: string) => ({
  owner,
  owner_type: 'Organization',
  installation_id: 7,
  repository_selection: 'selected',
  install_state: 'installed',
  sso: 'ok',
  enabled: true,
  enabled_at: null,
  checked_at: null,
  install_url: null,
})

const GRANT = (n: number, repository: string) => ({
  repo_id: ID(n),
  repository,
  owner: repository.split('/')[0],
  mode: 'read',
  can_push: true,
  archived: false,
  granted_at: null,
  granted_by: 'dev@swarm.example.com',
  checks: { clone: { state: 'ok', code: null, checked_at: null } },
  verified_at: null,
})

const REPO = (n: number, owner: string, name: string) => ({
  repository: `${owner}/${name}`,
  owner,
  repo: name,
  repo_id: ID(n),
  visibility: 'private',
  archived: false,
  default_branch: 'main',
  can_push: true,
  registered: false,
  granted: false,
  mode: null,
})

const OWNERS = [OWNER('example-org'), OWNER('second-org')]

/** The repository lists asked for, each as `<owner>?<query>`. */
let asked: string[] = []

function api() {
  asked = []
  return serve((m, url) => {
    if (url.includes('/v1/tenants/mine')) return { status: 200, body: [] }
    if (url.includes('/v1/tenants/me')) return { status: 200, body: me() }
    if (m !== 'GET') return null
    if (url === '/v1/access') {
      return { status: 200, body: { tenant_id: TENANT, connection: CONNECTION, orgs: OWNERS, grants: [GRANT(1, 'example-org/example-docs')] } }
    }
    if (url === '/v1/access/orgs') return { status: 200, body: { tenant_id: TENANT, orgs_listed: true, install_url: null, owners: OWNERS } }
    const list = /^\/v1\/access\/orgs\/([^/]+)\/repositories\?(.*)$/.exec(url)
    if (list !== null) {
      const owner = list[1]!
      const q = new URLSearchParams(list[2])
      asked.push(`${owner}?${list[2]}`)
      const n = Number(q.get('page') ?? '1')
      const repos = owner === 'example-org' ? [REPO(n, owner, `example-page-${n}`)] : [REPO(10 + n, owner, `second-page-${n}`)]
      return {
        status: 200,
        body: {
          tenant_id: TENANT, owner, repositories: repos, page: n, per_page: 1, max_pages: 10,
          next_page: n < 3 ? n + 1 : null, capped: false, q: q.get('q'), total_count: 3,
        },
      }
    }
    return null
  })
}

/** Stub `matchMedia`, which jsdom does not have: `phone` matches the 560px query. */
function media(phone: boolean): void {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: phone && query.includes('560'),
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  }))
}

async function mountApp(path: string, phone = false) {
  api()
  media(phone)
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

// The bar without `workspace=` (issue 521); this file is about GitHub access' own keys.
const bar = () => window.location.pathname + withoutWorkspace(window.location.search)
const hrefOf = (el: HTMLElement) => {
  const h = el.getAttribute('href') ?? ''
  const q = h.indexOf('?')
  return q === -1 ? h : h.slice(0, q) + withoutWorkspace(h.slice(q))
}
const strip = () => screen.findByRole('tablist', { name: 'GitHub access' })
const tab = async (name: string) => within(await strip()).getByRole('tab', { name })
const selectedTab = async () => within(await strip()).queryAllByRole('tab', { selected: true })[0]?.textContent ?? null
const notices = () => screen.queryAllByRole('status').map((n) => visible(n)).filter((t) => t.startsWith('Ignored') || t.endsWith('not found.'))
const navigate = (path: string) => {
  window.history.pushState(null, '', path)
  window.dispatchEvent(new PopStateEvent('popstate'))
}

describe('rows 7 and 8: the tabs are links, and a tab change is a Back step', () => {
  it('draws Connection and Choose repositories as links to their addresses', async () => {
    await mountApp('/config/github')
    // MUTATION: give the strip `onSelect` -> its tabs are buttons with no href.
    expect(within(await strip()).getAllByRole('tab').map((t) => t.hasAttribute('href'))).toEqual([true, true])
    expect(hrefOf(await tab('Connection'))).toBe('/config/github')
    expect(hrefOf(await tab('Choose repositories'))).toBe('/config/github?view=choose')
  })

  it('pushes ?view=choose through the router, and Back returns to Connection', async () => {
    window.history.pushState(null, '', '/')
    await mountApp('/config/github')
    await screen.findByRole('button', { name: 'Disconnect GitHub' })
    const before = window.history.length
    fireEvent.click(await tab('Choose repositories'))
    await waitFor(() => expect(bar()).toBe('/config/github?view=choose'))
    // MUTATION: write the tab with history.replaceState -> the length stays.
    expect(window.history).toHaveLength(before + 1)
    expect(await screen.findByRole('heading', { name: 'Choose repositories', level: 2 })).toBeTruthy()
    window.history.back()
    await waitFor(() => expect(bar()).toBe('/config/github'))
    await waitFor(async () => expect(await selectedTab()).toBe('Connection'))
    expect(await screen.findByRole('button', { name: 'Disconnect GitHub' })).toBeTruthy()
  })
})

describe('row 9: the tab is the route’s', () => {
  it('switches to Choose repositories on a navigation to ?view=choose while mounted', async () => {
    await mountApp('/config/github')
    await screen.findByRole('button', { name: 'Disconnect GitHub' })
    expect(await selectedTab()).toBe('Connection')
    // MUTATION: copy the view into useState once -> the tab stays on Connection.
    navigate('/config/github?view=choose')
    await waitFor(async () => expect(await selectedTab()).toBe('Choose repositories'))
    expect(await screen.findByRole('heading', { name: 'Choose repositories', level: 2 })).toBeTruthy()
  })
})

describe('row 10: the picked owner rides as ?owner=', () => {
  it('opens on the address’s owner on a desktop, and a pick writes it in place', async () => {
    await mountApp('/config/github?view=choose&owner=second-org')
    // MUTATION: ignore ?owner= -> the first enabled owner's list is drawn.
    expect(await screen.findByText('second-org/second-page-1')).toBeTruthy()
    expect(bar()).toBe('/config/github?view=choose&owner=second-org')
    const before = window.history.length
    // The one owner card not picked is example-org's.
    fireEvent.click(within(screen.getByRole('list', { name: 'Owners your connection reaches' })).getByRole('button', { pressed: false }))
    await waitFor(() => expect(bar()).toBe('/config/github?view=choose&owner=example-org'))
    // MUTATION: push the owner -> the length grows.
    expect(window.history).toHaveLength(before)
    expect(await screen.findByText('example-org/example-page-1')).toBeTruthy()
  })

  it('wins over the owner a phone stored', async () => {
    sessionStorage.setItem(KEY, 'example-org')
    await mountApp('/config/github?view=choose&owner=second-org', true)
    const select = await screen.findByRole<HTMLSelectElement>('combobox', { name: /^Owner/ })
    // MUTATION: read storage before the address -> example-org is selected.
    expect(select.value).toBe('second-org')
    expect(await screen.findByText('second-org/second-page-1')).toBeTruthy()
    fireEvent.change(select, { target: { value: 'example-org' } })
    await waitFor(() => expect(bar()).toBe('/config/github?view=choose&owner=example-org'))
    expect(sessionStorage.getItem(KEY)).toBe('example-org')
  })
})

describe('row 11: the chooser’s search, page and filter ride on the address', () => {
  it('opens with the address’s owner and search, and asks GitHub for them', async () => {
    sessionStorage.setItem(KEY, 'second-org')
    await mountApp('/config/github?view=choose&owner=example-org&q=api', true)
    const search = await screen.findByRole<HTMLInputElement>('searchbox', { name: "Search example-org's repositories" })
    // MUTATION: start the search in useState('') -> the box is empty and no q is asked.
    expect(search.value).toBe('api')
    await waitFor(() => expect(asked).toContain('example-org?page=1&q=api'))
    expect(asked.some((a) => a.startsWith('second-org'))).toBe(false)
  })

  it('writes a search, the page and the filter in place', async () => {
    await mountApp('/config/github?view=choose&owner=example-org')
    expect(await screen.findByText('example-org/example-page-1')).toBeTruthy()
    const before = window.history.length
    fireEvent.click(screen.getByRole('button', { name: 'Next page' }))
    await waitFor(() => expect(bar()).toBe('/config/github?view=choose&owner=example-org&page=2'))
    expect(await screen.findByText('example-org/example-page-2')).toBeTruthy()
    const search = screen.getByRole('searchbox', { name: "Search example-org's repositories" })
    fireEvent.change(search, { target: { value: 'docs' } })
    fireEvent.submit(screen.getByRole('search'))
    // A new search starts on its first page.
    await waitFor(() => expect(bar()).toBe('/config/github?view=choose&owner=example-org&q=docs'))
    await waitFor(() => expect(asked).toContain('example-org?page=1&q=docs'))
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Show' })).getByRole('radio', { name: 'Chosen' }))
    await waitFor(() => expect(bar()).toBe('/config/github?view=choose&owner=example-org&q=docs&only=chosen'))
    // MUTATION: push any of the three -> the length grows.
    expect(window.history).toHaveLength(before)
  })

  it('opens on the address’s page and filter', async () => {
    await mountApp('/config/github?view=choose&owner=example-org&page=3&only=chosen')
    const show = await screen.findByRole('radiogroup', { name: 'Show' })
    // MUTATION: keep the filter in useState('all') -> All is checked.
    expect(within(show).getByRole('radio', { name: 'Chosen' }).getAttribute('aria-checked')).toBe('true')
    await waitFor(() => expect(asked).toContain('example-org?page=3'))
  })
})

describe('row 12: a view the page does not have is said once', () => {
  it('says "Ignored view=x" once, opens Connection, and leaves it off the bar', async () => {
    const value = ['not', 'a', 'tab'].join('-')
    await mountApp(`/config/github?view=${value}`)
    await screen.findByRole('button', { name: 'Disconnect GitHub' })
    expect(await selectedTab()).toBe('Connection')
    // MUTATION: fall back silently -> no notice.
    await waitFor(() => expect(notices()).toEqual([`Ignored view=${value}`]))
    expect(bar()).toBe('/config/github')
  })

  it('says a key the page does not carry once too', async () => {
    await mountApp('/config/github?view=choose&bogus=1')
    await screen.findByRole('heading', { name: 'Choose repositories', level: 2 })
    expect(notices()).toEqual(['Ignored bogus=1'])
  })
})
