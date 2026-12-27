// CONFIG › SECRETS, MCP SERVERS AND WORKSPACE SETTINGS, HELP AND THE GUIDE:
// VIEW STATE ON THE ADDRESS (issue 526 rows 25-29, 31 and 32), mounted in App
// so the real router reads and writes it.
//
// WHAT EACH CASE HOLDS:
//   * row 25: Secrets' two tabs are links; a click pushes, Back undoes it;
//   * row 26: Add a secret is a link to ?add=secret (pushed) and the wizard's
//     step rides as &step=, written in place; a link opens that step;
//   * row 27: a refused key in a secrets link is said once, by NAME ONLY:
//     never the value, never the one-time link's token or secret name;
//   * row 28: one MCP server is linked as ?server=<name>, pushed; a name the
//     list does not hold is said once;
//   * row 29: a ?part= Workspace Settings does not have is said once;
//   * row 31: Help's search rides as ?q=, written in place;
//   * row 32: the Guide's title search rides as ?q=, written in place, kept
//     on the page it opened with and cleared by a page change.
//
// BREAK IT: draw the tabs as buttons, open the wizard from state alone, keep
// the step in useState, drop a bad key silently or echo its value, keep the
// picked server off the address, fall back to Settings silently, or keep
// either search in useState -- the matching case fails.

import { configure, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { visible } from './repofixture'
import { api, bar, barKey, mountApp, notices } from './repourlfixture'
import { addressToPath, pathToAddress, secretsLinkRefused } from '../paths'
import { withoutWorkspace } from '../workspaceAddress'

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

/** A one-time link's token, built at runtime. */
const token = () => ['lnk', 'Tk'].join('') + 'r7Q'.repeat(9)

const AT = '2026-10-20T09:30:00+00:00'
const STORED = {
  section: 'agents', store: 'workspace_secrets', name: 'search-api', scope: 'workspace', kind: 'api_key', status: 'set',
  set_at: AT, set_by: 'a', consumers: [], shadowed_by: [], shadows: [], can_manage: true,
}
const CONSUMERS = {
  consumers: [{ consumer: 'profile:claude-code', kind: 'profile', name: 'claude-code', slots: [{ slot: 'files', kinds: ['api_key', 'opaque'] }], grantable: true, note: '' }],
  kinds: ['api_key', 'opaque'],
  providers: ['brave', 'other'],
}
const MCP = {
  tenant_id: 'eng',
  can_manage: true,
  egress_addresses: ['203.0.113.17'],
  last_attached_complete: true,
  servers: ['docs-search', 'kb'].map((name) => ({
    name, url: `https://${name}.example.com/mcp`, description: '', auth: { mode: 'none' }, allowed_profiles: [], allowed_tools: [],
    enabled: true, revision: 1, updated_at: AT, updated_by: 'alice@example.com', last_attached_at: null,
  })),
}

/** The repositories fixture's tenant, plus Secrets' and MCP servers' reads. */
function consoleApi() {
  return api((m, url) => {
    const u = decodeURIComponent(url)
    if (m === 'GET' && u.startsWith('/v1/secrets/overview')) {
      const scope = new URLSearchParams(u.slice(u.indexOf('?') + 1)).get('scope') ?? 'workspace'
      return { status: 200, body: { tenant_id: 'eng', scope, personal_tenant_id: 'u-ana', can_manage: true, rows: [STORED] } }
    }
    if (m === 'GET' && u.startsWith('/v1/workspace/secrets/consumers')) return { status: 200, body: CONSUMERS }
    if (m === 'GET' && u.startsWith('/v1/mcp-servers')) return { status: 200, body: MCP }
    return null
  })
}

/** A link's href without `workspace=` (issue 521), as `bar()` reads the bar. */
const href = (a: Element) => {
  const h = a.getAttribute('href') ?? ''
  const q = h.indexOf('?')
  return q === -1 ? h : h.slice(0, q) + withoutWorkspace(h.slice(q))
}
const secretsTabs = () => within(screen.getByRole('tablist', { name: 'Secrets' })).getAllByRole('tab')
const selected = () => secretsTabs().find((t) => t.getAttribute('aria-selected') === 'true')?.textContent ?? null
const stepNow = (sheet: HTMLElement) =>
  visible(within(within(sheet).getByRole('list', { name: /steps/i })).getByRole('listitem', { current: 'step' })).replace(/^[\d✓]+/, '')

describe('row 25: Secrets’ tabs are links', () => {
  it('draws each tab with its address, pushes a switch and Back undoes it', async () => {
    consoleApi()
    // A fresh entry, so a Back an earlier case left does not hide a push.
    window.history.pushState(null, '', '/')
    await mountApp('/config/secrets')
    await screen.findByRole('heading', { level: 1, name: 'Secrets' })
    // MUTATION: draw the tabs as buttons (`onSelect`) -> no href.
    expect(secretsTabs().map(href)).toEqual(['/config/secrets', '/config/secrets?view=logins'])
    const before = window.history.length
    fireEvent.click(secretsTabs()[1]!)
    await waitFor(() => expect(bar()).toBe('/config/secrets?view=logins'))
    expect(window.history).toHaveLength(before + 1)
    expect(selected()).toBe('Browser logins')
    window.history.back()
    await waitFor(() => expect(bar()).toBe('/config/secrets'))
    await waitFor(() => expect(selected()).toBe('Secrets'))
  })
})

describe('row 26: Add a secret is an address, and its step rides with it', () => {
  it('is a link to ?add=secret that pushes and opens the sheet; Next writes &step= in place', async () => {
    consoleApi()
    // A fresh entry, so a Back an earlier case left does not hide a push.
    window.history.pushState(null, '', '/')
    await mountApp('/config/secrets')
    await screen.findByRole('heading', { level: 1, name: 'Secrets' })
    const add = await screen.findByRole('link', { name: /^add a secret$/i })
    // MUTATION: draw it as a button that sets state -> no link, no href.
    expect(href(add)).toBe('/config/secrets?add=secret')
    const before = window.history.length
    fireEvent.click(add)
    await waitFor(() => expect(bar()).toBe('/config/secrets?add=secret'))
    expect(window.history).toHaveLength(before + 1)
    const sheet = await screen.findByRole('dialog', { name: /add a secret/i })
    expect(stepNow(sheet)).toBe('Scope')
    fireEvent.click(within(sheet).getByRole('button', { name: /^next$/i }))
    // MUTATION: keep the step in useState -> the bar has no step.
    await waitFor(() => expect(barKey('step')).toBe('2'))
    expect(stepNow(sheet)).toBe('Destination')
    // Written in place: no Back step per step.
    expect(window.history).toHaveLength(before + 1)
    fireEvent.click(within(sheet).getByRole('button', { name: /^back$/i }))
    await waitFor(() => expect(bar()).toBe('/config/secrets?add=secret'))
  })

  it('opens the sheet at the linked step, and a step past an unmade choice shows that one', async () => {
    consoleApi()
    await mountApp('/config/secrets?add=secret&step=2')
    const sheet = await screen.findByRole('dialog', { name: /add a secret/i })
    expect(stepNow(sheet)).toBe('Destination')
    expect(bar()).toBe('/config/secrets?add=secret&step=2')
  })

  it('shows step 3 for a linked step 4 while no name is chosen', async () => {
    consoleApi()
    await mountApp('/config/secrets?add=secret&step=4')
    const sheet = await screen.findByRole('dialog', { name: /add a secret/i })
    // MUTATION: trust the linked step -> the one-time form step opens with no name.
    expect(stepNow(sheet)).toBe('Who reads it')
  })
})

describe('row 27: a refused key in a secrets link is said once, by name only', () => {
  it('reads the path with one notice naming the key, never its value', () => {
    const p = pathToAddress('/config/secrets', '?scope=foo')
    expect(p?.address).toBe('config/secrets')
    // MUTATION: drop it silently -> no notice.
    expect(p?.notice).toEqual({ kind: 'ignored-keys', keys: ['scope'] })
    expect(pathToAddress('/config/secrets', '?scope=personal')?.notice).toBeUndefined()
    // A key dropped only because the form leaves it out (an add link's name) is not refused.
    expect(secretsLinkRefused('action=add&name=search-api')).toBeUndefined()
    expect(secretsLinkRefused('bogus=1&step=9')).toEqual({ kind: 'ignored-keys', keys: ['bogus', 'step'] })
  })

  it('opens the workspace scope with one notice and a clean bar', async () => {
    consoleApi()
    await mountApp('/config/secrets?scope=foo')
    await screen.findByRole('heading', { level: 1, name: 'Secrets' })
    await waitFor(() => expect(notices()).toEqual(['Ignored scope']))
    expect(bar()).toBe('/config/secrets')
  })

  it('a one-time link: neither its token nor a refused secret name reaches the notice or the bar', async () => {
    const t = token()
    const badName = 'not a name/' + 'x'.repeat(3)
    // The path the API mints, with a name that fails the rule and an unknown key.
    const p = pathToAddress('/settings/workspace/secrets', `?${new URLSearchParams({ action: 'rotate', name: badName, extra: t, t }).toString()}`)
    expect(p?.address).toBe('config/secrets?action=rotate')
    // MUTATION: name the pairs ('Ignored name=..') -> the value is echoed.
    expect(p?.notice).toEqual({ kind: 'ignored-keys', keys: ['name', 'extra'] })
    consoleApi()
    await mountApp(`/settings/workspace/secrets?${new URLSearchParams({ action: 'rotate', name: badName, t }).toString()}`)
    await waitFor(() => expect(notices()).toEqual(['Ignored name']))
    await waitFor(() => expect(bar()).toBe('/config/secrets?action=rotate'))
    const page = document.body.textContent ?? ''
    expect(page).not.toContain(t)
    expect(page).not.toContain(badName)
    expect(window.location.href).not.toContain(t)
  })
})

describe('row 28: one MCP server has an address', () => {
  it('picks the linked server, links each name, and pushes a pick', async () => {
    consoleApi()
    // A fresh entry, so a Back an earlier case left does not hide a push.
    window.history.pushState(null, '', '/')
    await mountApp('/config/mcp-servers?server=kb')
    const table = await screen.findByRole('table', { name: 'Registered MCP servers' })
    const row = (name: string) => within(table).getAllByRole('row').find((r) => within(r).queryByRole('link', { name }) !== null)!
    // MUTATION: no ?server= -> no row is current.
    await waitFor(() => expect(row('kb').getAttribute('aria-current')).toBe('true'))
    expect(row('docs-search').getAttribute('aria-current')).toBeNull()
    const docs = within(table).getByRole('link', { name: 'docs-search' })
    expect(href(docs)).toBe('/config/mcp-servers?server=docs-search')
    const before = window.history.length
    fireEvent.click(docs)
    await waitFor(() => expect(bar()).toBe('/config/mcp-servers?server=docs-search'))
    expect(window.history).toHaveLength(before + 1)
    expect(row('docs-search').getAttribute('aria-current')).toBe('true')
    window.history.back()
    await waitFor(() => expect(row('kb').getAttribute('aria-current')).toBe('true'))
  })

  it('says a server the list does not hold once', async () => {
    consoleApi()
    await mountApp('/config/mcp-servers?server=nope')
    await screen.findByRole('table', { name: 'Registered MCP servers' })
    await waitFor(() => expect(notices()).toEqual(['MCP server in this link not found.']))
  })
})

describe('row 29: a ?part= Workspace Settings does not have is said once', () => {
  it('reads the path to the workspace page’s Settings with one notice', async () => {
    const p = pathToAddress('/config/workspace', '?part=bogus')
    // MUTATION: fall back to Settings silently -> no notice.
    expect(p?.notice).toEqual({ kind: 'ignored', pairs: [['part', 'bogus']] })
    expect(pathToAddress('/config/workspace', '?part=new')?.notice).toBeUndefined()
    expect(pathToAddress('/config/workspace')?.notice).toBeUndefined()
    vi.resetModules()
    const { fromAddress } = await import('../App')
    expect(fromAddress('config/workspace?part=bogus').notice).toEqual({ kind: 'ignored', pairs: [['part', 'bogus']] })
    expect(fromAddress('config/workspace?part=setup').notice).toBeUndefined()
  })

  it('draws the notice on the page it opens', async () => {
    consoleApi()
    await mountApp('/config/workspace?part=bogus')
    await waitFor(() => expect(notices()).toEqual(['Ignored part=bogus']))
  })
})

describe('row 31: Help’s search rides as ?q=', () => {
  const search = () => screen.getByRole<HTMLInputElement>('searchbox', { name: 'Search all topics' })

  it('opens with the search filled, and typing writes it in place', async () => {
    consoleApi()
    // A fresh entry, so a Back an earlier case left does not hide a push.
    window.history.pushState(null, '', '/')
    await mountApp('/help?q=lease')
    await screen.findByRole('heading', { level: 1, name: 'Help' })
    // MUTATION: keep the search in useState -> the box is empty.
    expect(search().value).toBe('lease')
    const before = window.history.length
    fireEvent.change(search(), { target: { value: 'fencing' } })
    await waitFor(() => expect(barKey('q')).toBe('fencing'))
    expect(window.history).toHaveLength(before)
    fireEvent.change(search(), { target: { value: '' } })
    await waitFor(() => expect(window.location.search).toBe(''))
  })

  it('writes the search before a topic’s fragment', () => {
    expect(addressToPath('help/reading-a-figure?q=lease')).toBe('/help/reading-a-figure?q=lease')
    expect(pathToAddress('/help/reading-a-figure', '?q=lease')?.address).toBe('help/reading-a-figure?q=lease')
  })
})

describe('row 32: the Guide’s title search rides as ?q=', () => {
  const search = () => screen.getByRole<HTMLInputElement>('searchbox', { name: "Search the guide's page titles" })

  it('opens with it, writes it in place, and a page change clears it', async () => {
    consoleApi()
    // A fresh entry, so a Back an earlier case left does not hide a push.
    window.history.pushState(null, '', '/')
    await mountApp('/guide/troubleshooting?q=quick')
    await screen.findByRole('heading', { level: 1, name: 'Troubleshooting' })
    // MUTATION: keep it in useState, or clear it as the page mounts -> the box is empty.
    expect(search().value).toBe('quick')
    const found = screen.getByRole('region', { name: 'Pages found' })
    const before = window.history.length
    fireEvent.change(search(), { target: { value: 'trouble' } })
    await waitFor(() => expect(bar()).toBe('/guide/troubleshooting?q=trouble'))
    expect(window.history).toHaveLength(before)
    fireEvent.change(search(), { target: { value: 'quick' } })
    await waitFor(() => expect(barKey('q')).toBe('quick'))
    const hit = within(screen.getByRole('region', { name: 'Pages found' })).getAllByRole('link')[0]!
    expect(found).toBeTruthy()
    fireEvent.click(hit)
    await waitFor(() => expect(window.location.pathname).not.toBe('/guide/troubleshooting'))
    // Cleared on the page change, as the table says.
    await waitFor(() => expect(search().value).toBe(''))
    expect(window.location.search).toBe('')
  })
})
