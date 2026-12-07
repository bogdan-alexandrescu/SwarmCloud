// SETTINGS › PROFILE, THE SCREEN (lane PROFILE-PAGE, part of archived issue 1505;
// docs/design/user-profile.md §4.1, §4.2). Five sections from one read of
// GET /v1/profile: you and your workspaces, your connections (exactly GitHub
// and TypeSafe, Q6), your bell, your time zone (VQ-023), your Claude accounts. Each section the API
// could not read says so; a save sends the whole set at the revision read.
//
// Fixtures only; no network. The planted secret-shaped fields hold a value
// built at runtime, so nothing here looks like a credential.

import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { serve, visible } from './repofixture'
import { withWorkspace } from '../workspaceAddress'

type Json = Record<string, unknown>

/** A value no screen may draw, built at runtime. */
const SENTINEL = 'tok-' + Array.from({ length: 16 }, (_, i) => ((i * 7 + 3) % 16).toString(16)).join('') + Date.now().toString(16)

function fixture(over: Json = {}): Json {
  return {
    identity: {
      email: 'ada@example.com',
      display_name: null,
      display_name_suggested: 'Ada Lovelace',
      domain: 'example.com',
      platform_role: null,
      is_admin: false,
      is_admin_unresolved: false,
      // Planted: never drawn.
      token: SENTINEL,
    },
    workspaces: [
      {
        tenant_id: 'u-ada',
        display_name: 'Your workspace (u-ada)',
        kind: 'user',
        role: { name: 'owner', source: 'derived', via: null },
        state: 'ready',
        selectable: true,
        is_acting: true,
        is_default: false,
      },
      {
        tenant_id: 'team-x',
        display_name: 'team-x@example.com',
        kind: 'group',
        role: { name: 'maintainer', source: 'assigned', via: 'team-x@example.com' },
        state: null,
        selectable: true,
        is_acting: false,
        is_default: true,
        secret_name: SENTINEL,
      },
    ],
    default_workspace: { tenant_id: 'team-x', source: 'profile', ignored: null },
    connections: {
      github: [
        {
          tenant_id: 'u-ada',
          state: 'active',
          forge_login: 'ada',
          method: 'app_user',
          access_expires_at: new Date(Date.now() + 3 * 3600_000).toISOString(),
          refreshed_at: new Date(Date.now() - 600_000).toISOString(),
          failure: null,
          secret_name: SENTINEL,
          token_id: SENTINEL,
        },
        { tenant_id: 'team-x', state: 'not_connected' },
      ],
      typesafe: {
        personal: { set: true, set_at: new Date(Date.now() - 86_400_000).toISOString(), set_by: 'ada@example.com', version: 3, secret_id: SENTINEL },
        acting_workspace: { tenant_id: 'u-ada', set: false, secret_id: SENTINEL },
        uses: 'user',
      },
    },
    notifications: {
      preferences: { muted: ['finished'], reminder: 'every_4h' },
      topics: ['approval', 'waiting_step', 'question', 'failed', 'finished', 'account', 'admin'],
    },
    claude_accounts: {
      personal_workspace: 'u-ada',
      accounts: [
        {
          account_id: 'u-ada:main',
          label: 'main',
          relation: 'own',
          state: 'AVAILABLE',
          windows: {
            five_hour: { utilization: 0.42, resets_at: new Date(Date.now() + 3600_000).toISOString() },
            seven_day: { utilization: 0.18, resets_at: new Date(Date.now() + 4 * 86_400_000).toISOString() },
          },
          lent_to_count: 1,
          stale: false,
          refresh_token: SENTINEL,
        },
      ],
      unreadable_document_count: 0,
    },
    revision: 4,
    unavailable: [],
    value: SENTINEL,
    ...over,
  }
}

function saved(body: Json, revision: number): Json {
  return {
    identity: { display_name: body.display_name ?? null, display_name_suggested: null },
    default_workspace: { tenant_id: body.default_workspace ?? 'u-ada', source: body.default_workspace ? 'profile' : 'personal', ignored: null },
    notifications: { preferences: body.notifications, topics: ['approval', 'waiting_step', 'question', 'failed', 'finished', 'account', 'admin'] },
    revision,
  }
}

function api(start: Json, write?: (body: Json) => { status: number; body: unknown }) {
  let current = start
  const calls = serve((m, url, body) => {
    if (m === 'GET' && url === '/v1/profile') return { status: 200, body: current }
    if (m === 'PUT' && url === '/v1/profile/preferences' && write) return write(body as Json)
    return null
  })
  return {
    calls,
    set: (j: Json) => {
      current = j
    },
  }
}

async function load() {
  vi.stubEnv('VITE_LIVE', '1')
  vi.resetModules()
  return import('../Profile')
}

async function drawn(start: Json = fixture(), write?: (body: Json) => { status: number; body: unknown }) {
  const server = api(start, write)
  const { ProfileScreen } = await load()
  render(<ProfileScreen />)
  await screen.findByText('ada@example.com')
  return server
}

const region = (name: string) => screen.getByRole('region', { name })
const headings = (el: HTMLElement) => within(el).queryAllByRole('heading', { level: 2 }).map((h) => visible(h))

afterEach(() => {
  vi.unstubAllEnvs()
  window.localStorage.clear()
  window.sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})

describe('Settings › Profile', () => {
  it('draws its five sections from one read', async () => {
    const { calls } = await drawn()
    expect(document.querySelectorAll('[data-profile-section]').length).toBe(5)
    expect(headings(region('Time zone'))).toEqual(['Time zone'])
    expect(headings(region('You and your workspaces'))).toEqual(['You'])
    expect(headings(region('Your connections'))).toEqual(['GitHub', 'TypeSafe key'])
    expect(headings(region('Notifications'))).toEqual(['Notifications'])
    expect(headings(region('Claude accounts'))).toEqual(['Claude accounts'])
    expect(visible(region('Claude accounts'))).toMatch(/main · yours · AVAILABLE · 5\u2011hour 42%/)
    expect(calls.filter((c) => c.url === '/v1/profile')).toHaveLength(1)
  })

  it('has exactly a GitHub card and a TypeSafe card for connections, and no SwarmCloud API keys (Q6)', async () => {
    await drawn()
    const connections = region('Your connections')
    expect(connections.querySelectorAll('section.c-card')).toHaveLength(2)
    expect(visible(document.body)).not.toMatch(/swarmcloud api key/i)
    // The one link to Config › Secrets (Settings › API keys until SSC-UI) is the TypeSafe card's own: it is that key's page.
    const keyLinks = Array.from(document.querySelectorAll('a[href^="/config/secrets"]'))
    expect(keyLinks).toHaveLength(1)
    expect(keyLinks[0]?.closest('section')?.querySelector('h2')?.textContent).toBe('TypeSafe key')
  })

  it('has one GitHub row per workspace (Q10), and never reads an unconnected one as an error', async () => {
    await drawn()
    const rows = within(region('Your connections')).getByRole('list', { name: /github/i }).querySelectorAll('li')
    expect(Array.from(rows).map((r) => r.getAttribute('data-tenant'))).toEqual(['u-ada', 'team-x'])
    expect(visible(rows[0] ?? null)).toMatch(/Connected · @ada · app_user/)
    expect(visible(rows[1] ?? null)).toMatch(/Not connected/)
  })

  it('draws a role it has never heard of verbatim, with its via (Q7)', async () => {
    await drawn()
    const team = within(region('You and your workspaces')).getByRole('list', { name: 'Your workspaces' }).querySelector('[data-tenant="team-x"]')
    expect(visible(team)).toMatch(/maintainer via team-x@example\.com/)
    const own = within(region('You and your workspaces')).getByRole('list', { name: 'Your workspaces' }).querySelector('[data-tenant="u-ada"]')
    expect(visible(own)).toMatch(/owner/)
    expect(visible(own)).not.toMatch(/via/)
  })

  it('offers the suggested name first, and shows a display_name_taken refusal in the API’s words', async () => {
    const message = 'That name is already used on SwarmCloud; choose another.'
    await drawn(fixture(), () => ({ status: 422, body: { code: 'display_name_taken', message } }))
    const field = screen.getByLabelText('Display name') as HTMLInputElement
    expect(field.value).toBe('Ada Lovelace')
    fireEvent.click(screen.getByRole('button', { name: 'Save name' }))
    expect(visible(await screen.findByRole('alert'))).toContain(message)
  })

  it('draws no field the API was not meant to send', async () => {
    await drawn()
    expect(document.body.innerHTML).not.toContain(SENTINEL)
  })

  it('links each summary to the page that owns it', async () => {
    await drawn()
    const link = (name: string) => within(region(name)).getAllByRole('link').map((a) => a.getAttribute('href'))
    expect(link('You and your workspaces')).toContain('/admin/workspaces?tab=setup')
    expect(link('Your connections')).toEqual(expect.arrayContaining(['/config/github', '/config/secrets']))
    expect(link('Claude accounts')).toContain('/capacity/llm-providers/plans')
  })

  it('names the row\'s workspace in the Access link for a workspace that is not the acting one', async () => {
    await drawn()
    const row = within(region('Your connections')).getByRole('list', { name: /github/i }).querySelector('[data-tenant="team-x"]')!
    const open = within(row as HTMLElement).getByRole('link')
    // A group workspace with no stored name is named by its id, as the switcher names it (VQ-056).
    expect(visible(open)).toMatch(/in team-x$/)
    // App's router takes the click (App.tsx, the document click handler); jsdom cannot navigate.
    const route = (e: Event) => e.preventDefault()
    document.addEventListener('click', route)
    // The href names team-x (issue 521): App's address picks it, so a cmd-click or a copy opens the same.
    expect(open.getAttribute('href')).toBe('/config/github?workspace=team-x')
    fireEvent.click(open)
    document.removeEventListener('click', route)
    // MUTATION: keep chooseTenant in the click handler -> the tab's pick is written here and this fails.
    expect(window.localStorage.getItem('swarm.tenant') ?? window.sessionStorage.getItem('swarm.tenant')).toBeNull()
  })

  it('saves the whole set with the revision it read', async () => {
    const seen: Json[] = []
    await drawn(fixture(), (body) => {
      seen.push(body)
      return { status: 200, body: saved(body, 5) }
    })
    fireEvent.click(screen.getByRole('checkbox', { name: /failed runs/i }))
    fireEvent.click(screen.getByRole('button', { name: 'Save notifications' }))
    await waitFor(() => expect(seen).toHaveLength(1))
    expect(seen[0]).toEqual({
      display_name: null,
      default_workspace: 'team-x',
      notifications: { muted: ['failed', 'finished'], reminder: 'every_4h' },
      revision: 4,
    })
    await waitFor(() => expect(visible(document.body)).toMatch(/Saved\. It applies to new sessions within a minute/))
    // The next save carries the revision the first one produced.
    fireEvent.change(screen.getByLabelText('Display name'), { target: { value: 'Ada King' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save name' }))
    await waitFor(() => expect(seen).toHaveLength(2))
    expect(seen[1]).toMatchObject({ display_name: 'Ada King', revision: 5 })
  })

  it('reads again when another tab saved first (409)', async () => {
    const server = await drawn(fixture(), () => ({ status: 409, body: { code: 'preferences_changed', message: 'changed' } }))
    server.set(fixture({ revision: 9, notifications: { preferences: { muted: [], reminder: 'daily' }, topics: ['approval'] } }))
    fireEvent.click(screen.getByRole('checkbox', { name: /finished runs/i }))
    fireEvent.click(screen.getByRole('button', { name: 'Save notifications' }))
    await waitFor(() => expect(server.calls.filter((c) => c.method === 'GET' && c.url === '/v1/profile')).toHaveLength(2))
    expect(visible(document.body)).toMatch(/changed in another tab/i)
    await waitFor(() => expect((screen.getByLabelText(/remind me again/i) as HTMLSelectElement).value).toBe('daily'))
  })

  it('says a section could not be read rather than drawing it empty', async () => {
    const { connections, claude_accounts: _accounts, ...rest } = fixture() as Json & { connections: Json }
    void _accounts
    await drawn({ ...rest, connections: { typesafe: connections.typesafe }, unavailable: ['github', 'claude_accounts'] })
    expect(visible(region('Your connections'))).toMatch(/GitHub connections could not be read/)
    expect(visible(region('Your connections'))).not.toMatch(/not connected/i)
    expect(visible(region('Claude accounts'))).toMatch(/could not be read/)
    expect((screen.getByLabelText('Display name') as HTMLInputElement).disabled).toBe(false)
  })

  it('disables every editor when the preferences could not be read', async () => {
    const { notifications: _n, ...rest } = fixture()
    void _n
    const { calls } = await drawn({ ...rest, revision: null, unavailable: ['preferences'] })
    expect(visible(document.body)).toMatch(/your preferences could not be read; retry shortly/i)
    expect((screen.getByLabelText('Display name') as HTMLInputElement).disabled).toBe(true)
    expect((screen.getByLabelText('Default workspace') as HTMLInputElement).disabled).toBe(true)
    expect((screen.getByLabelText(/remind me again/i) as HTMLInputElement).disabled).toBe(true)
    for (const box of screen.getAllByRole('checkbox')) expect((box as HTMLInputElement).disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Save name' }))
    expect(calls.filter((c) => c.method !== 'GET')).toEqual([])
  })
})

// CONFIG-COPY (part of archived issue 2157): CONFIG-NAV moved Work › Setup and Work › Access
// into Config, and the admin routes lane (part of archived issue 2688) moved Workspace setup
// to the selected workspace's own page. The page names them as Admin ›
// Workspaces › <the acting workspace's name> › Setup and Config › GitHub
// access, and links each at its own path rather than at the old address's
// redirect. The old Config › Workspace Settings › Workspace setup words are gone.
describe('Settings › Profile names the Config pages by their Config addresses (CONFIG-COPY)', () => {
  const OLD = /\bWork › (Setup|Access|Repositories)|(?<!Workspace )Settings › (Workspace|MCP servers)/

  it('draws no old address and links Workspace setup and GitHub access at their Config paths', async () => {
    await drawn()
    expect(visible(document.body)).not.toMatch(OLD)
    expect(visible(document.body)).not.toContain('Workspace Settings')
    const you = within(region('You and your workspaces'))
    // The acting workspace is the person's own, named as its page's breadcrumb names it.
    expect(you.getByRole('link', { name: 'Admin › Workspaces › Your workspace › Setup' }).getAttribute('href')).toBe('/admin/workspaces?tab=setup')
    const github = within(region('Your connections'))
    expect(withWorkspace(github.getByRole('link', { name: /^Config › GitHub access/ }).getAttribute('href') ?? '', null)).toBe('/config/github')
    const rows = github.getAllByRole('link', { name: /^Open Config › GitHub access/ })
    expect(rows.length).toBeGreaterThan(0)
    // Each row names its own workspace (issue 521).
    for (const a of rows) expect(a.getAttribute('href')).toMatch(/^\/config\/github\?workspace=[^&#]+$/)
  })

  it('sends a person with no personal workspace to the acting workspace\'s Setup tab, by its name', async () => {
    const f = fixture()
    // The group is the acting one; its served name is an address, so it is named by its id.
    const workspaces = (f.workspaces as Json[]).filter((w) => w.kind !== 'user').map((w) => ({ ...w, is_acting: true }))
    await drawn({ ...f, workspaces, claude_accounts: { ...(f.claude_accounts as Json), personal_workspace: null, accounts: [] } })
    expect(visible(document.body)).not.toMatch(OLD)
    expect(visible(document.body)).not.toContain('Workspace Settings')
    expect(visible(region('You and your workspaces'))).toContain('Request one on Admin › Workspaces › team-x › Setup.')
    const request = screen.getByRole('link', { name: 'Request one on Admin › Workspaces › team-x › Setup.' })
    expect(request.getAttribute('href')).toBe('/admin/workspaces?tab=setup')
  })

  it('keeps the Claude accounts sentence\'s closing period inside its link, so a wrapped link does not leave it on a line of its own', async () => {
    const f = fixture()
    await drawn({ ...f, claude_accounts: { ...(f.claude_accounts as Json), personal_workspace: null, accounts: [] } })
    const claude = within(region('Claude accounts'))
    const request = claude.getByRole('link', { name: 'Request one on Admin › Workspaces › Your workspace › Setup.' })
    expect(request.getAttribute('href')).toBe('/admin/workspaces?tab=setup')
    expect(request.parentElement?.lastChild).toBe(request)
  })
})

describe('Settings › Profile › Time zone (VQ-023, part of #2391)', () => {
  const LA = 'America/Los_Angeles'
  const zoneRadio = (value: string) =>
    region('Time zone').querySelector<HTMLInputElement>(`input[type="radio"][value="${value}"]`)

  /** MUTATION: start the card on the browser's zone instead of UTC. */
  it('starts on UTC, with UTC, the browser\u2019s zone and any other zone offered', async () => {
    await drawn()
    const { currentZone } = await import('../timezone')
    expect(currentZone()).toBe('UTC')
    expect(zoneRadio('utc')?.checked).toBe(true)
    expect(zoneRadio('other')).not.toBeNull()
    expect(visible(region('Time zone'))).toMatch(/Now \d\d:\d\d UTC/)
    expect((screen.getByRole('button', { name: 'Save time zone' }) as HTMLButtonElement).disabled).toBe(true)
  })

  /** MUTATION: drop the datalist, or offer only a fixed handful of zones. */
  it('searches every IANA zone the browser knows', async () => {
    await drawn()
    fireEvent.click(zoneRadio('other')!)
    const input = within(region('Time zone')).getByLabelText(/Search \d+ zones/)
    const list = document.getElementById(input.getAttribute('list') ?? '')
    const options = [...(list?.querySelectorAll('option') ?? [])].map((o) => o.getAttribute('value'))
    expect(options[0]).toBe('UTC')
    expect(options).toContain(LA)
    expect(options.length).toBeGreaterThan(300)
  })

  /** A server that holds the zone and saves it: each PUT moves the revision. */
  const holding = () => {
    let revision = 4
    const puts: Json[] = []
    const write = (body: Json) => {
      puts.push(body)
      revision += 1
      return { status: 200, body: { ...saved(body, revision), time_zone: body.time_zone ?? 'UTC', time_zone_source: 'profile' } }
    }
    return { puts, write, start: fixture({ time_zone: 'UTC', time_zone_source: 'default' }) }
  }

  /** MUTATION: say the zone is kept in this browser, as before the server held it. */
  it('says the zone is kept with the person’s profile and follows them to every browser', async () => {
    await drawn()
    const copy = visible(region('Time zone'))
    expect(copy).toMatch(/Kept with your profile, so it follows you to every browser you sign in to\./)
    expect(copy).not.toMatch(/in this browser for you|shows UTC until you pick/)
  })

  /** MUTATION: keep the pick in memory only, or key it by browser instead of by the signed-in person. */
  it('keeps the picked zone for the signed-in person and applies it to the page', async () => {
    const server = holding()
    await drawn(server.start, server.write)
    fireEvent.click(zoneRadio('other')!)
    fireEvent.change(within(region('Time zone')).getByLabelText(/Search \d+ zones/), { target: { value: LA } })
    expect(visible(region('Time zone'))).toMatch(/Now \d\d:\d\d P[DS]T/)
    fireEvent.click(screen.getByRole('button', { name: 'Save time zone' }))
    expect(window.localStorage.getItem('swarm.timezone:ada@example.com')).toBe(LA)
    const { currentZone } = await import('../timezone')
    expect(currentZone()).toBe(LA)
    await waitFor(() =>
      expect(within(region('Time zone')).getByRole('status').textContent).toBe(`Saved. Every time is now shown in ${LA}.`),
    )
    fireEvent.click(zoneRadio('utc')!)
    fireEvent.click(screen.getByRole('button', { name: 'Save time zone' }))
    expect(currentZone()).toBe('UTC')
    expect(window.localStorage.getItem('swarm.timezone:ada@example.com')).toBeNull()
    await waitFor(() => expect(server.puts.map((b) => b.time_zone)).toEqual([LA, 'UTC']))
  })

  /** MUTATION: say "Saved" as soon as the button is pressed, before the server has answered. */
  it('says "Saved" only once the server has saved the zone with the profile', async () => {
    const server = holding()
    await drawn(server.start, server.write)
    fireEvent.click(zoneRadio('other')!)
    fireEvent.change(within(region('Time zone')).getByLabelText(/Search \d+ zones/), { target: { value: LA } })
    fireEvent.click(screen.getByRole('button', { name: 'Save time zone' }))
    expect(visible(region('Time zone'))).not.toMatch(/Saved\./)
    expect(visible(within(region('Time zone')).getByRole('button', { name: /Saving/ }))).toMatch(/^Saving\u2026$/)
    await waitFor(() => expect(visible(region('Time zone'))).toMatch(`Saved. Every time is now shown in ${LA}.`))
    expect(server.puts.map((b) => b.time_zone)).toEqual([LA])
  })

  /** MUTATION: say "Saved" when the server save failed, or drop the way to try again. */
  it('says the zone is kept in this browser only when the server save failed, and tries again', async () => {
    const server = holding()
    let down = true
    await drawn(server.start, (body) =>
      down ? { status: 503, body: { code: 'preferences_unavailable', message: 'down' } } : server.write(body),
    )
    fireEvent.click(zoneRadio('other')!)
    fireEvent.change(within(region('Time zone')).getByLabelText(/Search \d+ zones/), { target: { value: LA } })
    fireEvent.click(screen.getByRole('button', { name: 'Save time zone' }))
    const alert = await within(region('Time zone')).findByRole('alert')
    expect(visible(alert)).toMatch(`${LA} could not be saved with your profile, so it is kept in this browser only.`)
    expect(visible(region('Time zone'))).not.toMatch(/Saved\./)
    const { currentZone } = await import('../timezone')
    expect(currentZone()).toBe(LA)
    down = false
    fireEvent.click(within(alert).getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(visible(region('Time zone'))).toMatch(`Saved. Every time is now shown in ${LA}.`))
    expect(within(region('Time zone')).queryByRole('alert')).toBeNull()
    expect(server.puts.map((b) => b.time_zone)).toEqual([LA])
  })

  /** MUTATION: send Profile's next save at the revision it read, before the zone pick moved it. */
  it('saves notifications after a zone pick without a false "changed in another tab"', async () => {
    // The API's revision rule: a PUT at any revision but the current one is a 409.
    let revision = 4
    const seen: Json[] = []
    await drawn(fixture({ time_zone: 'UTC', time_zone_source: 'default' }), (body) => {
      seen.push(body)
      if (body.revision !== revision) return { status: 409, body: { code: 'preferences_changed', message: 'changed' } }
      revision += 1
      return { status: 200, body: saved(body, revision) }
    })
    fireEvent.click(zoneRadio('other')!)
    fireEvent.change(within(region('Time zone')).getByLabelText(/Search \d+ zones/), { target: { value: LA } })
    fireEvent.click(screen.getByRole('button', { name: 'Save time zone' }))
    fireEvent.click(screen.getByRole('checkbox', { name: /failed runs/i }))
    fireEvent.click(screen.getByRole('button', { name: 'Save notifications' }))
    await waitFor(() => expect(visible(document.body)).toMatch(/Saved\. It applies to new sessions within a minute/))
    expect(visible(document.body)).not.toMatch(/changed in another tab/i)
    expect(seen.map((b) => [b.revision, b.time_zone ?? null])).toEqual([[4, LA], [5, null]])
  })

  /** MUTATION: save whatever was typed. */
  it('refuses a name that is not a zone, and keeps the one in force', async () => {
    await drawn()
    fireEvent.click(zoneRadio('other')!)
    fireEvent.change(within(region('Time zone')).getByLabelText(/Search \d+ zones/), { target: { value: 'Mars/Olympus_Mons' } })
    expect(visible(region('Time zone'))).toMatch(/Not a zone this browser knows/)
    fireEvent.click(screen.getByRole('button', { name: 'Save time zone' }))
    expect(within(region('Time zone')).getByRole('alert').textContent).toMatch(/is not a time zone this browser knows/)
    const { currentZone } = await import('../timezone')
    expect(currentZone()).toBe('UTC')
    expect(window.localStorage.getItem('swarm.timezone:ada@example.com')).toBeNull()
  })

  /** MUTATION: disable the zone with the server's preferences, which do not hold it. */
  it('stays editable when the server preferences could not be read', async () => {
    await drawn(fixture({ notifications: undefined, revision: null, unavailable: ['preferences'] }))
    expect(zoneRadio('other')?.disabled).toBe(false)
  })

  it('opens on the zone this person stored', async () => {
    window.localStorage.setItem('swarm.timezone:ada@example.com', LA)
    await drawn()
    await waitFor(() => expect(zoneRadio('other')?.checked ?? zoneRadio('browser')?.checked).toBe(true))
    const { currentZone } = await import('../timezone')
    expect(currentZone()).toBe(LA)
  })
})

// THE NO-PROSE RULE (owner's standing rule, 5 November 2026). A sentence that
// explains a label is that label's (i): the button's description, not a
// paragraph on the page. A way out of a card is a button, never an arrow link.
describe('Settings › Profile carries no explanatory prose on its surface', () => {
  /** The page's words with every (i)'s card left shut, as a reader sees it. */
  function shown(el: Element): string {
    const clone = el.cloneNode(true) as Element
    for (const n of clone.querySelectorAll('[data-help-description]')) n.remove()
    return visible(clone)
  }
  /** What the (i) named `About <label>` says, read through its aria-describedby. */
  function tip(label: string): string {
    const button = screen.getByRole('button', { name: `About ${label}` })
    return document.getElementById(button.getAttribute('aria-describedby') ?? '')?.textContent ?? ''
  }

  it('moves each explanation into the (i) beside the label it explains', async () => {
    await drawn()
    // MUTATION: put any paragraph back under its label -> it is on the surface: red.
    for (const gone of [/Shown to other people/, /Suggested from your sign-in/, /Where the console and \/sc open/, /Anything may be muted/, /Every time in the console/]) {
      expect(shown(document.body)).not.toMatch(gone)
    }
    expect(tip('Display name')).toBe(
      'Shown to other people beside your email, and used to name your agents’ commits. Letters, spaces and . ’ - only; up to 64 characters. Suggested from your sign-in. Others see your email alone until you save a name.',
    )
    expect(tip('Default workspace')).toMatch(/^Where the console and \/sc open when you have not picked a workspace/)
    expect(tip('What reaches your bell')).toMatch(/^Anything may be muted\. A muted item that needs you/)
    expect(tip('Time zone')).toMatch(/^Every time in the console is shown in this zone/)
  })

  it('says the suggestion only while the name is a suggestion', async () => {
    const f = fixture()
    await drawn({ ...f, identity: { ...(f.identity as Json), display_name: 'Ada' } })
    // MUTATION: always append the suggestion sentence -> red.
    expect(tip('Display name')).not.toMatch(/Suggested/)
  })

  it('opens an (i) on focus and shuts it on Escape', async () => {
    await drawn()
    const button = screen.getByRole('button', { name: 'About Time zone' })
    const card = document.getElementById(button.getAttribute('aria-describedby')!)!
    expect(card.hidden).toBe(true)
    fireEvent.focus(button)
    expect(card.hidden).toBe(false)
    fireEvent.keyDown(button, { key: 'Escape' })
    expect(card.hidden).toBe(true)
  })

  it('draws every way out of a card as a button, with no arrow', async () => {
    await drawn()
    // MUTATION: put CardLink back on any card -> its `→` is on the page: red.
    expect(shown(document.body)).not.toContain('→')
    const outs: [string, string][] = [
      ['Admin › Workspaces › Your workspace › Setup', '/admin/workspaces?tab=setup'],
      ['Config › GitHub access', '/config/github'],
      ['Config › Secrets', '/config/secrets'],
      ['LLM Providers', '/capacity/llm-providers/plans'],
    ]
    for (const [name, href] of outs) {
      const link = screen.getByRole('link', { name })
      expect(link.getAttribute('href')).toBe(href)
      expect(link.className).toMatch(/\bc-btn\b/)
    }
    // MUTATION: put `c-link` back on a GitHub row -> a text link: red.
    for (const row of screen.getAllByRole('link', { name: /^Open Config › GitHub access/ })) expect(row.className).toMatch(/\bc-btn\b/)
  })
})
