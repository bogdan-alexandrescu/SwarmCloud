// ACCOUNT HEALTH'S PHONE SUB-TAB AND PICKED EVENT LIVE IN THE ROUTE.
//
//   * the phone's Incidents/Accounts choice is ?view=accounts, pushed: Back
//     returns to Incidents; the desktop layout never writes it;
//   * a pressed swimlane mark is ?event=<account_id>@<at>@<kind>, pushed, and
//     draws its detail; pressing it again removes the key; Back un-picks;
//     writing one key keeps the other;
//   * a phone mount at ?view=accounts&event=<id> opens Accounts with that
//     event's detail; on Incidents an ?event= draws nothing;
//   * an ?event= no mark has draws no detail and one notice 'Event in this
//     link not found.';
//   * App keeps both keys on /capacity/account-health with no 'Ignored' notice.
//
// BREAK IT: hold the sub-tab in useState again -- the harness view never
// moves. Split the id on '@' in findMark -- an account id with '@' is never
// found. Drop the notice from Timeline -- the unknown event says nothing.
//
// Fixture board and stubbed fetch only; no network, no credentials.

import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { AccountHealthBody } from '../AccountHealthPage'
import { loadAccountHealthBoard, type AccountHealthBoard } from '../api'
import { findMark, laneMarks, markId, spanStart, type HealthEvent, type LaneMark } from '../accountHealthModel'
import { ROUTE_PARAMS, splitQuery } from '../routeParams'
import { RouteHarness, fakeHistory, type FakeHistory } from './routeharness'
import { serve, visible } from './repofixture'

afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
  localStorage.clear()
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})

async function fixtureBoard(): Promise<AccountHealthBoard> {
  const r = await loadAccountHealthBoard()
  if (r.status !== 'ok' || r.data.health.kind !== 'ok') throw new Error('the fixture board did not load')
  return r.data
}

/** Every mark the swimlane draws for one account, in the order its buttons are drawn. */
function marksOf(b: AccountHealthBoard, accountId: string): LaneMark[] {
  if (b.health.kind !== 'ok') throw new Error('no health')
  const pool = b.health.pool
  const r = pool.accounts.find((x) => x.account_id === accountId)!
  return laneMarks(r, spanStart(pool, b.readAt), b.readAt)
}

function mount(b: AccountHealthBoard, path: string, phone: boolean): { h: FakeHistory; container: HTMLElement } {
  const h = fakeHistory(path)
  const { container } = render(
    <RouteHarness path={path} history={h}>
      <AccountHealthBody board={b} now={b.readAt} phone={phone} />
    </RouteHarness>,
  )
  return { h, container }
}

const shown = (h: FakeHistory) => h.entries[h.index]!

function back(h: FakeHistory) {
  act(() => {
    h.back()
  })
}

function notices(): string[] {
  return Array.from(document.querySelectorAll('[role="status"]'))
    .map((el) => visible(el))
    .filter((t) => /^Ignored |in this link not found\.$/.test(t))
}

const switchButton = (c: HTMLElement, name: string | RegExp) => within(c.querySelector('.ah-switch') as HTMLElement).getByRole('button', { name })

describe('markId and findMark', () => {
  const ev = (at: string, kind: HealthEvent['kind']): HealthEvent =>
    ({ at, kind, tenant_id: null, task_id: null, window: null, reset_at: null, message: null, own: true }) as HealthEvent
  const mk = (account_id: string, at: string, kind: HealthEvent['kind']): LaneMark => ({ account_id, event: ev(at, kind), family: 'lim', at: Date.parse(at) })

  it('names a mark by its account, its served time and its kind', () => {
    expect(markId(mk('eng:a', '2026-12-06T09:00:00Z', 'rate_limited'))).toBe('eng:a@2026-12-06T09:00:00Z@rate_limited')
  })

  it('finds the first mark with that id, compares whole strings, and returns null for none', () => {
    const a = mk('u@example.com', '2026-12-06T09:00:00Z', 'rate_limited')
    const twin = mk('u@example.com', '2026-12-06T09:00:00Z', 'rate_limited')
    const other = mk('u', '2026-12-06T09:00:00Z', 'rate_limited')
    const marks = [other, a, twin]
    expect(findMark(marks, markId(a))).toBe(a)
    expect(findMark(marks, 'u@example.com')).toBeNull()
    expect(findMark(marks, `${markId(a)}@x`)).toBeNull()
    expect(findMark(marks, null)).toBeNull()
    expect(findMark([], markId(a))).toBeNull()
  })
})

describe('the registry', () => {
  it('carries view and event on capacity/account-health, both pushed', () => {
    const spec = ROUTE_PARAMS['capacity/account-health'].params
    expect(Object.keys(spec)).toEqual(['view', 'event'])
    expect(spec.view.history).toBe('push')
    expect(spec.event.history).toBe('push')
    expect(spec.view.parse('accounts')).toBe('accounts')
    expect(spec.view.parse('timeline')).toBeNull()
    expect(splitQuery('capacity/account-health', 'view=accounts&event=x&bogus=1')).toEqual({ kept: 'view=accounts&event=x', ignored: [['bogus', '1']] })
  })
})

describe('the phone sub-tab is ?view=', () => {
  it('reads ?view=accounts', async () => {
    const b = await fixtureBoard()
    const { container } = mount(b, '/capacity/account-health?view=accounts', true)
    expect(switchButton(container, 'Accounts').getAttribute('aria-pressed')).toBe('true')
    expect(container.querySelector('[data-tile="verdict"]')).not.toBeNull()
  })

  it('reads a view outside the two as Incidents', async () => {
    const b = await fixtureBoard()
    const { container } = mount(b, '/capacity/account-health?view=timeline', true)
    expect(switchButton(container, /^Incidents/).getAttribute('aria-pressed')).toBe('true')
  })

  it('choosing Accounts pushes one entry, Incidents removes the key, and Back returns to the previous sub-tab', async () => {
    const b = await fixtureBoard()
    const { h, container } = mount(b, '/capacity/account-health', true)
    expect(switchButton(container, /^Incidents/).getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(switchButton(container, 'Accounts'))
    expect(h.entries).toEqual(['/capacity/account-health', '/capacity/account-health?view=accounts'])
    expect(switchButton(container, 'Accounts').getAttribute('aria-pressed')).toBe('true')
    expect(document.activeElement?.textContent).toBe('Accounts')
    fireEvent.click(switchButton(container, /^Incidents/))
    expect(shown(h)).toBe('/capacity/account-health')
    expect(h.entries).toHaveLength(3)
    back(h)
    expect(switchButton(container, 'Accounts').getAttribute('aria-pressed')).toBe('true')
    back(h)
    expect(switchButton(container, /^Incidents/).getAttribute('aria-pressed')).toBe('true')
    expect(container.querySelector('[data-tile="verdict"]')).toBeNull()
  })

  it('keeps the choice across a resize, and the desktop layout never writes view', async () => {
    const b = await fixtureBoard()
    const h = fakeHistory('/capacity/account-health')
    const at = (phone: boolean) => (
      <RouteHarness path="/capacity/account-health" history={h}>
        <AccountHealthBody board={b} now={b.readAt} phone={phone} />
      </RouteHarness>
    )
    const { rerender, container } = render(at(true))
    fireEvent.click(switchButton(container, 'Accounts'))
    rerender(at(false))
    expect(container.querySelector('[data-layout="desktop"]')).not.toBeNull()
    expect(shown(h)).toBe('/capacity/account-health?view=accounts')
    rerender(at(true))
    expect(switchButton(container, 'Accounts').getAttribute('aria-pressed')).toBe('true')
    expect(h.entries).toHaveLength(2)
  })
})

describe('the picked swimlane mark is ?event=', () => {
  it('a press pushes ?event=<id> and draws the detail; a second press removes it; Back un-picks', async () => {
    const b = await fixtureBoard()
    const { h, container } = mount(b, '/capacity/account-health', false)
    const button = container.querySelector<HTMLButtonElement>('[data-mark]')!
    const want = marksOf(b, button.dataset.markOf!)[0]!
    expect(container.querySelector('[data-picked]')).toBeNull()

    fireEvent.click(button)
    expect(h.entries).toEqual(['/capacity/account-health', `/capacity/account-health?event=${encodeURIComponent(markId(want))}`])
    expect(new URLSearchParams(shown(h).split('?')[1]).get('event')).toBe(markId(want))
    expect(container.querySelector('[data-picked]')).not.toBeNull()
    expect(container.querySelector<HTMLButtonElement>('[data-mark]')!.getAttribute('aria-pressed')).toBe('true')

    fireEvent.click(container.querySelector<HTMLButtonElement>('[data-mark]')!)
    expect(shown(h)).toBe('/capacity/account-health')
    expect(h.entries).toHaveLength(3)
    expect(container.querySelector('[data-picked]')).toBeNull()

    back(h)
    expect(container.querySelector('[data-picked]')).not.toBeNull()
    back(h)
    expect(container.querySelector('[data-picked]')).toBeNull()
    expect(container.querySelector<HTMLButtonElement>('[data-mark]')!.getAttribute('aria-pressed')).toBe('false')
    expect(notices()).toEqual([])
  })

  it('writing event keeps view and writing view keeps event', async () => {
    const b = await fixtureBoard()
    const { h, container } = mount(b, '/capacity/account-health?view=accounts', true)
    const button = container.querySelector<HTMLButtonElement>('[data-mark]')!
    const id = markId(marksOf(b, button.dataset.markOf!)[0]!)
    fireEvent.click(button)
    const q = new URLSearchParams(shown(h).split('?')[1])
    expect(q.get('view')).toBe('accounts')
    expect(q.get('event')).toBe(id)
    fireEvent.click(switchButton(container, /^Incidents/))
    const q2 = new URLSearchParams(shown(h).split('?')[1])
    expect(q2.get('view')).toBeNull()
    expect(q2.get('event')).toBe(id)
    // On Incidents the event is kept in the bar and draws nothing.
    expect(container.querySelector('[data-picked]')).toBeNull()
    expect(notices()).toEqual([])
  })

  it('a phone mount at ?view=accounts&event=<id> opens Accounts with that event’s detail', async () => {
    const b = await fixtureBoard()
    if (b.health.kind !== 'ok') throw new Error('no health')
    const acct = b.health.pool.accounts.find((r) => marksOf(b, r.account_id).length > 0)!.account_id
    const mk = marksOf(b, acct)[0]!
    const path = `/capacity/account-health?view=accounts&event=${encodeURIComponent(markId(mk))}`
    const { container } = mount(b, path, true)
    expect(switchButton(container, 'Accounts').getAttribute('aria-pressed')).toBe('true')
    const picked = container.querySelector<HTMLElement>('[data-picked]')
    expect(picked).not.toBeNull()
    const pressed = container.querySelectorAll<HTMLButtonElement>('[data-mark][aria-pressed="true"]')
    expect(pressed).toHaveLength(1)
    expect(pressed[0]!.dataset.markOf).toBe(acct)
    expect(notices()).toEqual([])
  })

  it('on the phone’s Incidents an ?event= draws nothing and no notice', async () => {
    const b = await fixtureBoard()
    const { container } = mount(b, '/capacity/account-health?event=nope', true)
    expect(container.querySelector('[data-picked]')).toBeNull()
    expect(notices()).toEqual([])
  })

  it.each([
    ['unknown', 'nope'],
    ['older than the span', 'eng:x@2020-01-01T00:00:00Z@rate_limited'],
  ])('an %s event draws no detail and one notice', async (_what, id) => {
    const b = await fixtureBoard()
    const { container } = mount(b, `/capacity/account-health?event=${encodeURIComponent(id)}`, false)
    expect(container.querySelector('[data-picked]')).toBeNull()
    expect(container.querySelectorAll('[data-mark][aria-pressed="true"]')).toHaveLength(0)
    expect(notices()).toEqual(['Event in this link not found.'])
  })

  it('draws no notice when the health read failed', async () => {
    const b = await fixtureBoard()
    const failed: AccountHealthBoard = { ...b, health: { kind: 'unreadable', reason: 'The health read timed out.' } }
    mount(failed, '/capacity/account-health?event=nope', false)
    expect(notices()).toEqual([])
  })
})

describe('mounted in App', () => {
  it('/capacity/account-health?view=accounts&event=x round-trips through fromAddress and canonical', async () => {
    const { fromAddress, canonical } = await import('../App')
    const r = fromAddress('capacity/account-health?view=accounts&event=x')
    expect(r.notice ?? null).toBeNull()
    expect(canonical(r)).toBe('capacity/account-health?view=accounts&event=x')
    expect(canonical(fromAddress('capacity/account-health?event=x&view=accounts'))).toBe('capacity/account-health?view=accounts&event=x')
  })

  it('keeps both keys in the bar with no Ignored notice', async () => {
    configure({ asyncUtilTimeout: 30_000 })
    try {
      serve((_m, url) => {
        if (url.includes('/v1/tenants/mine')) return { status: 200, body: [] }
        if (url.includes('/v1/tenants/me')) {
          return {
            status: 200,
            body: {
              tenant: { tenant_id: 'eng', kind: 'group', display_name: 'eng@example.com' },
              principal: { email: 'ana.b@example.com', domain: 'example.com', groups: [], is_admin: true },
              environment: 'dev',
              environment_declared: true,
            },
          }
        }
        return null
      })
      vi.stubEnv('VITE_LIVE', '1')
      window.history.replaceState(null, '', '/capacity/account-health?view=accounts&event=x')
      const { App } = await import('../App')
      render(<App />)
      await screen.findAllByText('Account health')
      await waitFor(() => expect(window.location.pathname + window.location.search).toBe('/capacity/account-health?view=accounts&event=x'))
      expect(notices().filter((t) => t.startsWith('Ignored'))).toEqual([])
    } finally {
      configure({ asyncUtilTimeout: 2000 })
    }
  }, 90_000)
})
