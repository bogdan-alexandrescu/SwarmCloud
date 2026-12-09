/* eslint-disable testing-library/no-node-access -- the grid's rows and heads are read by their data attributes, as admin.peopleFilter.test.tsx does */
/**
 * PLATFORM PEOPLE ON THE ADDRESS (issue 527 requirements 5, 6 and 7, epic
 * 529). Inside a RouteParamsProvider keyed 'admin/people' standing in for
 * App's route:
 *
 *   * `?workspace=` names the grid's column and WINS over the device's stored
 *     choice, which a link never overwrites;
 *   * an address naming none, with a stored workspace the read serves, shows it
 *     and names it in the address IN PLACE (push false);
 *   * `?q=` is Find a person's text, written in place; cleared, the key goes;
 *   * `?person=<email>` opens that person's Manage drawer; Manage PUSHES, the
 *     drawer follows the view and closes when the key goes;
 *   * a workspace or a person no loaded row holds is said ONCE, its key removed
 *     in place, and nothing is said while the list is still loading;
 *
 * and, mounted with no provider, the filter, the search and the drawer still
 * work (local state).
 *
 * BREAK IT: keep the filter in useState -> the opens-on case fails; write
 * storage from a link -> the stored-choice check fails; push a filter or the
 * search -> the push-false checks fail; read with useRouteParam rather than
 * useRouteParamOrLocal -> the mounted-alone case fails.
 *
 * Stubbed fetch only; no network, no credentials. Placeholders only.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useState, type ReactNode } from 'react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

type Json = Record<string, unknown>

const WAIT = { timeout: 4000 }
const STORE = 'swarm.people.workspace'
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString()

function person(email: string, roles: Json): Json {
  return {
    email,
    display_name: null,
    teams: [],
    github: 'connected',
    workspace: { state: 'none', setup_url: '/setup#workspace', setup_command: '/sc:setup' },
    claude_account: { source: 'none', own: 0, lent: 0, lent_by: [], provider_key: false },
    loan_request: null,
    first_seen: ago(600),
    last_seen: ago(1),
    last_submitted: null,
    last_active: ago(1),
    roles,
  }
}

const COLUMNS = [
  { tenant_id: 'ws_a', group: 'ws_a@example.com', display_name: 'Workspace A', default_role: 'member', unavailable: false },
  { tenant_id: 'ws_b', group: 'ws_b@example.com', display_name: 'Workspace B', default_role: 'viewer', unavailable: false },
]
const ANN = person('ann@example.com', { ws_a: 'member', ws_b: 'none' })
const CARL = person('carl@example.com', { ws_a: 'member', ws_b: 'none' })
const HANNAH = person('hannah@example.com', { ws_a: 'none', ws_b: 'member' })
const DOC: Json = {
  scope: 'platform',
  workspaces: COLUMNS,
  workspaces_error: null,
  people: [ANN, CARL, HANNAH],
  count: 3,
  pending: 0,
  audit: [],
  lendable_accounts: [],
  lendable_error: null,
  admins: [],
  admins_error: null,
}

/** The API, its people read held until `release()` when `held` is set. */
function api(held = false): { release: () => void } {
  let release = () => {}
  const gate = held ? new Promise<void>((resolve) => { release = resolve }) : Promise.resolve()
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
    const url = input instanceof Request ? input.url : String(input)
    if (url === '/v1/admin/people') {
      await gate
      return json(DOC)
    }
    return json({ detail: 'Not Found' }, 404)
  })
  return { release: () => release() }
}

type Mods = { people: typeof import('../People'); rp: typeof import('../routeParam') }
let mods: Mods

beforeAll(async () => {
  vi.stubEnv('VITE_LIVE', '1')
  vi.resetModules()
  const [people, rp] = await Promise.all([import('../People'), import('../routeParam')])
  mods = { people, rp }
}, 120_000)

afterEach(() => {
  vi.restoreAllMocks()
  try {
    window.localStorage.clear()
  } catch {
    // jsdom's storage; nothing to clear.
  }
})

type Write = { view: string; push: boolean }

/** App's route, as far as the screen sees it: the view, and what it was told to write. */
function routed(initial: string, children: ReactNode): { writes: Write[]; view: () => string; setView: (v: string) => void } {
  const writes: Write[] = []
  const { RouteParamsProvider } = mods.rp
  let current = initial
  let set: (v: string) => void = () => {}
  function Route() {
    const [view, setView] = useState(initial)
    current = view
    set = setView
    return (
      <RouteParamsProvider
        value={{
          routeKey: 'admin/people',
          view,
          notice: null,
          onView: (next, opts) => {
            writes.push({ view: next, push: opts.push })
            setView(next)
          },
        }}
      >
        {children}
      </RouteParamsProvider>
    )
  }
  render(<Route />)
  return { writes, view: () => current, setView: (v) => set(v) }
}

const grid = () => document.querySelector<HTMLElement>('.pp-people')!
const heads = () => [...grid().querySelectorAll<HTMLElement>('thead th')].map((th) => th.textContent?.trim())
const emails = () => [...grid().querySelectorAll<HTMLElement>('tbody tr')].map((tr) => tr.dataset.email)
const filter = () => within(grid().querySelector<HTMLElement>('.c-card-h')!).getByRole('group', { name: 'Workspace' })
const pressed = () => within(filter()).getAllByRole('button').find((b) => b.getAttribute('aria-pressed') === 'true')?.textContent
const find = () => within(grid()).getByRole<HTMLInputElement>('searchbox', { name: 'Find a person' })
const rowOf = (email: string) => grid().querySelector<HTMLElement>(`tbody tr[data-email="${email}"]`)!
const notices = () => [...document.querySelectorAll('[role="status"]')].map((e) => (e.textContent ?? '').trim()).filter((t) => t.endsWith('in this link not found.'))
const loaded = () => waitFor(() => expect(document.querySelector('.pp-people tbody tr')).not.toBeNull(), WAIT)

describe('Platform people: ?workspace=, ?q= and ?person=', () => {
  it('opens on the address: only its column, the rows matching q, and the named drawer; the stored choice is left alone', async () => {
    window.localStorage.setItem(STORE, 'ws_b')
    api()
    const { writes } = routed('workspace=ws_a&person=ann%40example.com&q=ann', <mods.people.PeopleScreen />)
    await loaded()
    // MUTATION: let storage win over the address -> Workspace B's column, hannah's row.
    expect(heads()).toContain('Workspace A')
    expect(heads()).not.toContain('Workspace B')
    expect(emails()).toEqual(['ann@example.com'])
    expect(pressed()).toBe('Workspace A')
    expect(find().value).toBe('ann')
    await screen.findByRole('dialog', { name: 'Manage ann@example.com' }, WAIT)
    // A link never overwrites the device's own choice, and opening it wrote nothing.
    expect(window.localStorage.getItem(STORE)).toBe('ws_b')
    expect(writes).toEqual([])
    expect(notices()).toEqual([])
  })

  it('writes the workspace and the search in place, and Manage as a push; clearing person closes the drawer', async () => {
    api()
    const r = routed('', <mods.people.PeopleScreen />)
    await loaded()
    fireEvent.click(within(filter()).getByRole('button', { name: 'Workspace A' }))
    expect(r.writes.at(-1)).toEqual({ view: 'workspace=ws_a', push: false })
    expect(window.localStorage.getItem(STORE)).toBe('ws_a')
    expect(emails()).toEqual(['ann@example.com', 'carl@example.com'])
    fireEvent.change(find(), { target: { value: 'carl' } })
    expect(r.writes.at(-1)).toEqual({ view: 'workspace=ws_a&q=carl', push: false })
    expect(emails()).toEqual(['carl@example.com'])
    fireEvent.change(find(), { target: { value: '' } })
    expect(r.writes.at(-1)).toEqual({ view: 'workspace=ws_a', push: false })
    fireEvent.click(within(rowOf('carl@example.com')).getByRole('button', { name: 'Manage' }))
    // MUTATION: keep `managing` in useState -> no write.
    expect(r.writes.at(-1)).toEqual({ view: 'workspace=ws_a&person=carl%40example.com', push: true })
    await screen.findByRole('dialog', { name: 'Manage carl@example.com' }, WAIT)
    // Back: the router hands the screen the view without the key.
    r.setView('workspace=ws_a')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull(), WAIT)
    // Every workspace removes the key.
    fireEvent.click(within(filter()).getByRole('button', { name: 'Every workspace' }))
    expect(r.writes.at(-1)).toEqual({ view: '', push: false })
    expect(window.localStorage.getItem(STORE)).toBeNull()
  })

  it("the drawer's own Close removes the key", async () => {
    api()
    const r = routed('person=ann%40example.com', <mods.people.PeopleScreen />)
    const dialog = await screen.findByRole('dialog', { name: 'Manage ann@example.com' }, WAIT)
    fireEvent.click(within(dialog).getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull(), WAIT)
    expect(r.view()).toBe('')
  })

  it('names a stored workspace the read serves in the address, in place and once', async () => {
    window.localStorage.setItem(STORE, 'ws_b')
    api()
    const r = routed('', <mods.people.PeopleScreen />)
    await loaded()
    expect(pressed()).toBe('Workspace B')
    expect(emails()).toEqual(['hannah@example.com'])
    // MUTATION: push it, or leave the bar bare -> fails.
    await waitFor(() => expect(r.writes).toEqual([{ view: 'workspace=ws_b', push: false }]), WAIT)
  })

  it('a stored workspace the read does not serve opens every workspace and writes nothing', async () => {
    window.localStorage.setItem(STORE, 'gone')
    api()
    const r = routed('', <mods.people.PeopleScreen />)
    await loaded()
    expect(pressed()).toBe('Every workspace')
    expect(r.writes).toEqual([])
    expect(notices()).toEqual([])
  })

  it('a workspace the read does not serve: every workspace, the key removed in place, one notice, none while loading', async () => {
    const gate = api(true)
    const r = routed('workspace=ws_gone&q=a', <mods.people.PeopleScreen />)
    await screen.findByRole('heading', { name: 'Platform people', level: 1 }, WAIT)
    // MUTATION: judge the address before the list is read -> a notice and a write now.
    expect(notices()).toEqual([])
    expect(r.writes).toEqual([])
    gate.release()
    await loaded()
    await waitFor(() => expect(notices()).toEqual(['Workspace in this link not found.']), WAIT)
    expect(r.writes).toEqual([{ view: 'q=a', push: false }])
    expect(pressed()).toBe('Every workspace')
  })

  it('a person no row holds: nothing opens, the key removed in place, one notice, none while loading', async () => {
    const gate = api(true)
    const r = routed('person=nobody%40example.com', <mods.people.PeopleScreen />)
    await screen.findByRole('heading', { name: 'Platform people', level: 1 }, WAIT)
    expect(notices()).toEqual([])
    expect(r.writes).toEqual([])
    gate.release()
    await loaded()
    await waitFor(() => expect(notices()).toEqual(['Person in this link not found.']), WAIT)
    expect(r.writes).toEqual([{ view: '', push: false }])
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('mounted with no provider, it still filters, searches and opens the drawer', async () => {
    api()
    render(<mods.people.PeopleScreen />)
    await loaded()
    fireEvent.click(within(filter()).getByRole('button', { name: 'Workspace A' }))
    expect(emails()).toEqual(['ann@example.com', 'carl@example.com'])
    fireEvent.change(find(), { target: { value: 'carl' } })
    expect(find().value).toBe('carl')
    expect(emails()).toEqual(['carl@example.com'])
    fireEvent.click(within(rowOf('carl@example.com')).getByRole('button', { name: 'Manage' }))
    const dialog = await screen.findByRole('dialog', { name: 'Manage carl@example.com' }, WAIT)
    fireEvent.click(within(dialog).getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull(), WAIT)
    expect(notices()).toEqual([])
  })

  it('mounted with no provider, storage that throws still leaves the page right', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('storage is off')
    })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('storage is off')
    })
    api()
    render(<mods.people.PeopleScreen />)
    await loaded()
    expect(pressed()).toBe('Every workspace')
    fireEvent.click(within(filter()).getByRole('button', { name: 'Workspace B' }))
    expect(emails()).toEqual(['hannah@example.com'])
  })
})
