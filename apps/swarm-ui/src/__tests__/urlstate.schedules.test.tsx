// AUTOMATE › SCHEDULES FROM THE ROUTE (issue 524 rows 1-9, epic 529).
//
//   * The list's state word is `?state=`, written in place (no Back step),
//     carried by a card's Manage link, and read by the list drawn under an
//     open sheet.
//   * The sheet is keyed by its schedule: switching A to B never shows A.
//   * The Firings view and both pagers are `?firings=`, `?page=`, `?hpage=`.
//   * A bad tab, an unserved type and a non-admin's scope=all each get one
//     notice; tab=gate brings the gate section into view.
//   * Edit is a link to the editor's path.
//
// The harness below is App's router in small: the route's view and notice in
// a RouteParamsProvider, `onView` replacing or pushing into a list of
// entries, and `go` pushing. Placeholders only; nothing is token-shaped.
//
// MUTATIONS: bring back the filter's useState (the list under the sheet shows
// every row); drop key={scheduleId} (A's name while B is read); bring back
// Firings' useState (page=2 shows the first page); detailTabOf's silent
// fallback (no notice).

import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { holdScheduleClock, minutesAgo } from './scheduleclock'

const WAIT = { timeout: 4000 }

type Json = Record<string, unknown>
type Reply = { status: number; body: unknown }
type Handler = (method: string, path: string) => Reply | Promise<Reply> | null

function schedule(id: string, over: Json = {}): Json {
  return {
    schedule_id: id,
    tenant_id: 'eng',
    name: `Sweep ${id}`,
    type: 'issue-sweep',
    scope: { mode: 'all' },
    cron: '0 2 * * *',
    timezone: 'UTC',
    params: {},
    gate: { run: 'auto', plan: 'auto', merge: 'approve', approvers: 'members', approval_ttl_hours: 72 },
    budget: { per_run_usd: 15, per_day_usd: 120, max_concurrent: 4 },
    policy: { overlap: 'skip', catch_up: 'skip', jitter: true, dry_run: false, max_consecutive_failures: 3 },
    state: 'enabled',
    pause: null,
    owner: 'operator@example.com',
    created_by: 'operator@example.com',
    created_at: minutesAgo(10_000),
    next_run_at: minutesAgo(-300),
    last_firing: { firing_id: `${id}:0`, slot: minutesAgo(420), outcome: 'succeeded', ended_at: minutesAgo(400) },
    consecutive_failures: 0,
    revision: 3,
    words: 'every day at 02:00',
    tier: 'R2',
    spend_today: { day: '2026-10-27', reported_usd: 1, unreported_attempts: 0, coverage: 'complete' },
    pending_approvals: 0,
    state_word: 'active',
    ...over,
  }
}

function firing(id: string, n: number): Json {
  return {
    firing_id: `${id}:${n}`,
    schedule_id: id,
    type: 'issue-sweep',
    slot: minutesAgo(420 + n * 1440),
    fired_at: minutesAgo(417 + n * 1440),
    trigger: 'cron',
    state: 'done',
    work: [],
    skip: null,
    dry_run: null,
    approval_id: null,
    outcome: 'succeeded',
    cost: { reported_usd: 1, unreported_attempts: 0 },
    ended_at: minutesAgo(400 + n * 1440),
    largest_run_usd: 1,
    largest_run_unread: null,
  }
}

function type(name: string, over: Json = {}): Json {
  return {
    name,
    description: `The ${name} type.`,
    params_schema: { properties: {} },
    default_gate: { plan: 'auto', run: 'auto', merge: 'approve', approvers: 'members', approval_ttl_hours: 72 },
    floor_gate: { plan: 'auto', run: 'auto', merge: 'auto', approvers: 'members', approval_ttl_hours: 72 },
    min_interval_minutes: 15,
    budget_caps: { per_run_usd: 5, per_day_usd: 40, max_concurrent: 1 },
    scopes: ['repos'],
    creatable_scopes: ['repos'],
    available: true,
    disabled_reason: null,
    ...over,
  }
}

const A = schedule('sch_a')
const P = schedule('sch_p', { state: 'paused', next_run_at: null, state_word: 'paused' })
const FIRINGS = Array.from({ length: 25 }, (_, n) => firing('sch_a', n))

const me = (admin: boolean) => ({
  tenant: { tenant_id: 'eng', kind: 'group' },
  principal: { email: 'person@example.com', domain: 'example.com', groups: [], is_admin: admin },
})

/** The page's reads: the list of A and P, each schedule, the catalogue and the session. */
function reads(over: Record<string, Reply | (() => Reply | Promise<Reply>)> = {}): Handler {
  const base: Record<string, Reply> = {
    '/v1/schedules': {
      status: 200,
      body: { schedules: [A, P], tenant_id: 'eng', summary: { by_state: { active: 1, paused: 1 }, pending_approvals: 0, oldest_expires_at: null } },
    },
    '/v1/schedules/sch_a': { status: 200, body: { schedule: A, firings: FIRINGS } },
    '/v1/schedules/sch_p': { status: 200, body: { schedule: P, firings: [] } },
    '/v1/schedules/sch_a/audit': { status: 200, body: { audit: [] } },
    '/v1/schedule-types': { status: 200, body: { types: [type('issue-sweep'), type('cost-report')], tenant_id: 'eng' } },
    '/v1/approvals': { status: 200, body: { approvals: [], tenant_id: 'eng' } },
    '/v1/repositories': { status: 200, body: { repositories: [] } },
    '/v1/tenants/me': { status: 200, body: me(false) },
  }
  return (m, path) => {
    if (m === 'POST' && path === '/v1/schedules:preview') return { status: 200, body: { preview: { words: 'every day', next: [], min_gap_minutes: 1440, refusal: null } } }
    if (m !== 'GET') return null
    const o = over[path]
    if (o !== undefined) return typeof o === 'function' ? o() : o
    return base[path] ?? null
  }
}

function install(handler: Handler): string[] {
  const paths: string[] = []
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input instanceof Request ? input.url : input.toString()
    const path = url.split('?')[0] ?? url
    paths.push(path)
    const r = (await handler(init?.method ?? 'GET', path)) ?? { status: 404, body: { detail: 'Not Found' } }
    return new Response(JSON.stringify(r.body), { status: r.status, headers: { 'content-type': 'application/json' } })
  })
  return paths
}

/** App's router in small, at a path: the entries it wrote, and a `go` to move it. */
async function mount(path: string, handler: Handler) {
  const paths = install(handler)
  vi.stubEnv('VITE_LIVE', '1')
  vi.resetModules()
  const { SchedulesScreen } = await import('../Schedules')
  const { LinkNotice, RouteParamsProvider } = await import('../routeParam')
  const { addressToPath, pathToAddress } = await import('../paths')
  const at = path.indexOf('?')
  const start = pathToAddress(at === -1 ? path : path.slice(0, at), at === -1 ? '' : path.slice(at))!
  const queryOf = (address: string) => (address.includes('?') ? address.slice(address.indexOf('?') + 1) : '')
  const entries: string[] = [addressToPath(start.address) ?? path]
  const nav: { go: (to: string) => void } = { go: () => undefined }
  function Nav() {
    const [r, setR] = useState<{ view: string; notice: typeof start.notice | null }>({ view: queryOf(start.address), notice: start.notice ?? null })
    const onView = (next: string, opts: { push: boolean }) => {
      const p = addressToPath(next === '' ? 'automate/schedules' : `automate/schedules?${next}`) ?? ''
      if (opts.push) entries.push(p)
      else entries[entries.length - 1] = p
      setR({ view: next, notice: null })
    }
    const go = (to: string) => {
      if (to === 'automate/schedules' || to.startsWith('automate/schedules?')) onView(queryOf(to), { push: true })
    }
    nav.go = go
    return (
      <RouteParamsProvider value={{ routeKey: 'automate/schedules', view: r.view, onView, notice: r.notice ?? null }}>
        <LinkNotice />
        <SchedulesScreen view={r.view === '' ? null : r.view} go={go} />
      </RouteParamsProvider>
    )
  }
  render(<Nav />)
  return { entries, paths, nav }
}

const sheet = () => document.querySelector<HTMLElement>('aside.as-sheet')
const under = () => document.querySelector<HTMLElement>('.as-under')
const notices = (words: string) => screen.queryAllByText(words, { exact: true })

beforeEach(() => holdScheduleClock())

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('the state word is the route (row 1)', () => {
  it('picking a word replaces, and the card carries it into the sheet', async () => {
    const { entries } = await mount('/automate/schedules', reads())
    await waitFor(() => expect(document.querySelector('section[data-schedule="sch_p"]')).not.toBeNull(), WAIT)
    fireEvent.click(within(screen.getByRole('group', { name: 'Show' })).getByRole('button', { name: /Paused/ }))
    await waitFor(() => expect(document.querySelector('section[data-schedule="sch_a"]')).toBeNull(), WAIT)
    expect(entries).toEqual(['/automate/schedules?state=paused'])
    const manage = within(document.querySelector<HTMLElement>('section[data-schedule="sch_p"]')!).getByRole('link', { name: 'Manage' })
    expect(manage.getAttribute('href')).toBe('/automate/schedules/sch_p?state=paused')
  })

  it('the list under an open sheet shows only the paused rows, and close returns to them', async () => {
    const { entries } = await mount('/automate/schedules/sch_p?state=paused', reads())
    await screen.findByRole('heading', { name: 'Sweep sch_p', level: 1 }, WAIT)
    await waitFor(() => expect(under()!.querySelector('section[data-schedule="sch_p"]')).not.toBeNull(), WAIT)
    expect(under()!.querySelector('section[data-schedule="sch_a"]')).toBeNull()
    fireEvent.click(within(sheet()!).getByRole('button', { name: 'Close this schedule' }))
    await waitFor(() => expect(sheet()).toBeNull(), WAIT)
    expect(entries.at(-1)).toBe('/automate/schedules?state=paused')
  })

  it('a value that is no filter word is named once and shows All', async () => {
    await mount('/automate/schedules?state=nope', reads())
    await waitFor(() => expect(document.querySelector('section[data-schedule="sch_a"]')).not.toBeNull(), WAIT)
    expect(document.querySelector('section[data-schedule="sch_p"]')).not.toBeNull()
    expect(notices('Ignored state=nope')).toHaveLength(1)
  })
})

describe('the sheet is keyed by its schedule (row 2)', () => {
  it("switching A to B while B is read never shows A's name, and B's 404 reads Not found", async () => {
    let answer!: (r: Reply) => void
    const pending = new Promise<Reply>((res) => {
      answer = res
    })
    const { nav } = await mount('/automate/schedules/sch_a', reads({ '/v1/schedules/sch_b': () => pending }))
    await screen.findByRole('heading', { name: 'Sweep sch_a', level: 1 }, WAIT)
    act(() => nav.go('automate/schedules?schedule=sch_b'))
    await waitFor(() => expect(within(sheet()!).getByRole('heading', { level: 1 }).textContent).toBe('sch_b'), WAIT)
    expect(within(sheet()!).queryByText('Sweep sch_a')).toBeNull()
    await act(async () => {
      answer({ status: 404, body: { detail: 'Not Found' } })
      await pending
    })
    await waitFor(() => expect([...sheet()!.querySelectorAll('h3')].map((h) => h.textContent?.trim())).toContain('Not found'), WAIT)
    expect(sheet()!.textContent).not.toContain('This schedule was deleted')
    expect(sheet()!.textContent).not.toContain('Sweep sch_a')
  })
})

describe('the Firings view and both pagers are the route (rows 3, 4)', () => {
  it('?firings=timeline&hpage=2 draws the timeline on its second page, and Older replaces', async () => {
    const { entries } = await mount('/automate/schedules/sch_a?firings=timeline&hpage=2', reads())
    const pager = await waitFor(() => {
      const nav = sheet()!.querySelector<HTMLElement>('nav.sht-pager')
      expect(nav).not.toBeNull()
      return nav!
    }, WAIT)
    expect(pager.textContent).toContain('firings 11–20 of 25')
    fireEvent.click(within(pager).getByRole('button', { name: 'Older ›' }))
    await waitFor(() => expect(pager.textContent).toContain('firings 21–25 of 25'), WAIT)
    expect(entries).toEqual(['/automate/schedules/sch_a?firings=timeline&hpage=3'])
    // Back to the table keeps the timeline's page.
    fireEvent.click(within(sheet()!).getByRole('button', { name: 'Table' }))
    await waitFor(() => expect(entries).toEqual(['/automate/schedules/sch_a?hpage=3']), WAIT)
  })

  it('?page=2 draws the table on its second page, and Older replaces', async () => {
    const { entries } = await mount('/automate/schedules/sch_a?page=2', reads())
    const dim = await waitFor(() => {
      const el = sheet()!.querySelector<HTMLElement>('.as-pager .as-dim')
      expect(el).not.toBeNull()
      return el!
    }, WAIT)
    expect(dim.textContent).toContain('firings 11–20 of 25')
    fireEvent.click(within(sheet()!.querySelector<HTMLElement>('.as-pager')!).getByRole('button', { name: 'Older ›' }))
    await waitFor(() => expect(dim.textContent).toContain('firings 21–25 of 25'), WAIT)
    expect(entries).toEqual(['/automate/schedules/sch_a?page=3'])
  })

  it('a page that is not a positive integer is named once', async () => {
    await mount('/automate/schedules/sch_a?page=zero', reads())
    await screen.findByRole('heading', { name: 'Sweep sch_a', level: 1 }, WAIT)
    await waitFor(() => expect(notices('Ignored page=zero')).toHaveLength(1), WAIT)
  })
})

describe("the sheet's tab (row 6)", () => {
  it('?tab=bogus opens History with one notice and no open fold', async () => {
    await mount('/automate/schedules/sch_a?tab=bogus', reads())
    await screen.findByRole('heading', { name: 'Sweep sch_a', level: 1 }, WAIT)
    await waitFor(() => expect(sheet()!.querySelector('[data-sec="gate"]')).not.toBeNull(), WAIT)
    expect(notices('Ignored tab=bogus')).toHaveLength(1)
    expect(document.querySelector('[data-open="open"]')).toBeNull()
  })

  it('?tab=gate brings the gate section into view, with no notice', async () => {
    const into = vi.fn()
    Element.prototype.scrollIntoView = into
    await mount('/automate/schedules/sch_a?tab=gate', reads())
    await waitFor(() => expect(into).toHaveBeenCalled(), WAIT)
    const gate = sheet()!.querySelector('[data-sec="gate"]')
    expect(into.mock.contexts).toContain(gate)
    expect(screen.queryByText(/^Ignored /)).toBeNull()
  })
})

describe('New schedule with a type the catalogue does not serve (row 7)', () => {
  it('says so once and starts on the first usable type', async () => {
    await mount('/automate/schedules/new?type=nosuch', reads())
    const f = await screen.findByTestId('sc-form', undefined, WAIT)
    const group = within(f).getByRole('radiogroup', { name: 'Type' })
    const checked = within(group).getAllByRole('radio').filter((r) => r.getAttribute('aria-checked') === 'true')
    expect(checked).toHaveLength(1)
    expect(checked[0]!.textContent).toContain('issue-sweep')
    expect(notices('Schedule type in this link not found.')).toHaveLength(1)
  })

  it('a malformed type is answered by the path, once', async () => {
    await mount('/automate/schedules/new?type=BAD!', reads())
    await screen.findByTestId('sc-form', undefined, WAIT)
    expect(notices('Schedule type in this link not found.')).toHaveLength(1)
  })
})

describe("a non-admin's scope=all (row 8)", () => {
  it('is named once, their own list drawn, and the admin read never made', async () => {
    const { paths } = await mount('/automate/schedules?scope=all', reads())
    await waitFor(() => expect(document.querySelector('section[data-schedule="sch_a"]')).not.toBeNull(), WAIT)
    expect(notices('Ignored scope=all')).toHaveLength(1)
    expect(paths).not.toContain('/v1/admin/schedules')
  })
})

describe("the sheet's Edit (row 9)", () => {
  it('is a link to the editor', async () => {
    await mount('/automate/schedules/sch_a', reads())
    await screen.findByRole('heading', { name: 'Sweep sch_a', level: 1 }, WAIT)
    const edit = await within(sheet()!).findByRole('link', { name: 'Edit' }, WAIT)
    expect(edit.tagName).toBe('A')
    expect(edit.getAttribute('href')).toMatch(/\/edit$/)
  })
})
