// CAPACITY › LLM PROVIDERS › PLANS (docs/design/llm-providers.md §6; the
// owner's ask of 11 November 2026: the cards direction in place of the table).
//
// WHAT EACH CASE HOLDS:
//   * the cards group by vendor, one card a plan, off the account list
//     api.ts's fixture path serves (`loadAccountsBoard` is the real one here);
//   * each card leads with the 5-hour and 7-day quota LEFT (100 minus the
//     share used), each with a bar and its next reset as a local time (with
//     the day when not today) and the time until it;
//   * a stale window reads projected (`~`), an unmeasured one `unknown`, a
//     reset not served `reset unknown`;
//   * then the state, live holders over max agents, Voice it and the lends
//     as one line (who, holders over cap);
//   * ONE Manage control per card (the card opens it too), Resume only while
//     paused, no per-lend button: lends are edited in the Manage sheet;
//   * no text on a card below the body step, and a phone at 390 takes one
//     column with nothing wider than the viewport;
//   * every control in the Add plan, Manage and Lend sheets calls its api.ts
//     function once, with the right arguments;
//   * a control that fails says why in its sheet and leaves the card as it was;
//   * no plans is "No plans", the add control beside it and the read mark;
//   * `?account=` opens that plan's Manage sheet, and one naming a plan not
//     in the list draws neither a sheet nor its scrim;
//   * the page draws one h1;
//   * Add plan chooses its vendor first: Claude's sign-in as it was, or the
//     ChatGPT plan's device code, polled at the served interval until it is
//     filed (the sheet closes, the list reloads), it expires (said, with a
//     restart) or the sheet closes (polling stops); a failed start or poll
//     says why and leaves the sheet as it was; the sheet's words stay under
//     their count and its parts fit a phone at 390;
//   * Manage signs a plan in again (the owner's pick A of plans-resign-in):
//     "Sign in again" first while it reads Sign-in needed, "Replace sign-in"
//     last while healthy; both vendors start with the plan's own label and
//     its lends (never `[]`, which would end every lend); success re-reads
//     the list and the sheet stays open on the plan, Available, lends kept; a
//     borrower sees no control; a refused code and an expired device code
//     change nothing and offer Start again.
//   * a card that reads Sign-in needed has its own "Sign in again" (the
//     owner's report of 23 November 2026): in the owning workspace it opens
//     Manage at that section, focused; on a plan lent here it switches the
//     tab to the owner and opens the same, for a platform admin or an admin
//     of the owner, as `/v1/tenants/mine` says; anyone else gets no button
//     and the state's (i) names the owner; a healthy card has none; nothing
//     starts a sign-in until Start sign-in; the button fits a phone at 390.
//
// Placeholders only; nothing is token-shaped.

import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { AccountsBoard, ServedAccount } from '../api'
import type { Result } from '../fetch'
import PLANS_CSS from '../styles/llm-providers.css?raw'
import { RouteHarness, fakeHistory, type FakeHistory } from './routeharness'

const OK = { status: 'ok', fetchedAt: 0, data: { ok: true } } as const
const FAIL = {
  status: 'error',
  error: { kind: 'validation', httpStatus: 422, code: null, message: 'max_agents is above the limit' },
} as const

// The reads stay api.ts's own (its fixture path in this build); the writes are
// spies, so the fixture's rows never move and each call is counted.
const spies = vi.hoisted(() => ({
  setAccountState: vi.fn(),
  setAccountMaxAgents: vi.fn(),
  setAccountName: vi.fn(),
  setAccountLending: vi.fn(),
  setAccountPerWorkspaceMax: vi.fn(),
  setAccountModelClasses: vi.fn(),
  refreshAccount: vi.fn(),
  removeAccount: vi.fn(),
  beginAccountSignIn: vi.fn(),
  finishAccountSignIn: vi.fn(),
  beginDeviceSignIn: vi.fn(),
  pollDeviceSignIn: vi.fn(),
  mintSetupLink: vi.fn(),
  loadAccountsBoard: vi.fn(),
  loadMyTenants: vi.fn(),
  setAccountPools: vi.fn(),
}))

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  spies.loadAccountsBoard.mockImplementation(actual.loadAccountsBoard)
  return { ...actual, ...spies, USE_FIXTURES: true }
})
vi.mock('../Accounts', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../Accounts')>()),
  setAccountPools: spies.setAccountPools,
}))

const api = await import('../api')
const { chooseTenant, chosenTenant } = await import('../fetch')
const realLoad = (await vi.importActual<typeof import('../api')>('../api')).loadAccountsBoard
const { LlmProvidersScreen } = await import('../LlmProviders')

const WAIT = { timeout: 5000 } as const

/** The route the screen is mounted at (issue 520: the harness, not the address bar), and its history. */
let at = '/capacity/llm-providers/plans'
let hist: FakeHistory = fakeHistory(at)


/** The person's own workspace, theirs to manage: `/v1/tenants/mine` as it serves the owner of u-owner's plans. */
const PERSONAL = { tenant_id: 'u-owner', display_name: 'Your workspace (u-owner)', kind: 'user', via: 'personal', role: { name: 'admin', source: 'personal' } } as const

beforeEach(() => {
  spies.loadAccountsBoard.mockImplementation(realLoad)
  for (const k of Object.keys(spies) as (keyof typeof spies)[]) if (k !== 'loadAccountsBoard') spies[k].mockResolvedValue(OK)
  spies.loadMyTenants.mockResolvedValue({ status: 'ok', fetchedAt: 0, data: [PERSONAL] })
  spies.refreshAccount.mockResolvedValue({
    status: 'ok',
    fetchedAt: 0,
    data: { refresh: { tenant_id: 'u-owner', provider: 'anthropic', refreshed: true, reason: 'refreshed', expires_at: null }, account: {} },
  })
  spies.beginAccountSignIn.mockResolvedValue({
    status: 'ok',
    fetchedAt: 0,
    data: { authorize_url: 'https://sign-in.example.test/authorize', state: 'st-1', expires_in_seconds: 600 },
  })
  spies.mintSetupLink.mockResolvedValue({
    status: 'ok',
    fetchedAt: 0,
    data: { kind: 'pool-account', label: 'night', owner: 'owner@example.test', url: 'https://console.example.test/setup/link#one', path: '/setup/link', expires_at: null },
  })
})

afterEach(() => {
  at = '/capacity/llm-providers/plans'
  vi.useRealTimers()
  cleanup()
  window.history.replaceState(null, '', '/')
})

async function openPlans(): Promise<HTMLElement> {
  hist = fakeHistory(at)
  render(
    <RouteHarness path={at} history={hist}>
      <LlmProvidersScreen sub="plans" />
    </RouteHarness>,
  )
  return screen.findByRole('region', { name: 'Plans' }, WAIT)
}

/** A plan's card, by its label. */
function card(label: string): HTMLElement {
  return screen.getByRole('article', { name: label })
}

/** An element's text with its whitespace folded. */
function text(el: Element | null | undefined): string {
  return (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
}

/** A card's window: its figure, its reset time and the time until it. */
function win(c: HTMLElement, key: 'five_hour' | 'seven_day') {
  const w = c.querySelector(`[data-window="${key}"]`) as HTMLElement
  return { el: w, value: text(w.querySelector('.lpc-q-v')), at: text(w.querySelector('.lpc-q-time')), until: text(w.querySelector('.lpc-q-in')) }
}

/** The account list as served, with `caps` on one plan. */
function withCaps(label: string, caps: Partial<ServedAccount> & { pools?: string[] }): void {
  spies.loadAccountsBoard.mockImplementation(async () => {
    const r = (await realLoad()) as Result<AccountsBoard> & { status: 'ok' }
    const accounts = r.data.page.accounts.map((a) => (a.label === label ? { ...a, ...caps } : a))
    return { ...r, data: { ...r.data, page: { ...r.data.page, accounts } } }
  })
}

async function manage(label: string): Promise<HTMLElement> {
  fireEvent.click(within(card(label)).getByRole('link', { name: `Manage ${label}` }))
  return screen.findByRole('dialog')
}

/** `14:20`, or `Thu 09:00` on another day, in this test's own zone: the card's reset, worked out here. */
function expectedAt(at: number): string {
  const d = new Date(at)
  const n = new Date()
  const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
  return d.toDateString() === n.toDateString() ? hm : `${['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][d.getDay()]} ${hm}`
}

/** The rules of the sheet whose selector names a card class. */
function cardRules(): { sel: string; body: string }[] {
  const flat = PLANS_CSS.replace(/\/\*[\s\S]*?\*\//g, '')
  return [...flat.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((m) => ({ sel: m[1]!.trim(), body: m[2]! })).filter((r) => /\.lpc-/.test(r.sel))
}

describe('Plans: the cards', () => {
  it('groups the plans by vendor, one card a plan', async () => {
    const plans = await openPlans()
    const groups = [...plans.querySelectorAll('section')]
    // MUTATION: draw one flat list and the vendor groups are gone.
    expect(groups.map((g) => g.getAttribute('aria-label'))).toEqual(['Anthropic', 'OpenAI'])
    expect(groups.map((g) => text(g.querySelector('h2')).replace(/\s*\d+$/, ''))).toEqual(['Anthropic', 'OpenAI'])
    expect(within(groups[1]!).getAllByRole('article').map((a) => a.getAttribute('aria-label'))).toEqual(['codex-plan'])
    // Voice it's API key is a key, not a plan: API Keys is its page.
    expect(screen.queryByRole('article', { name: 'openai-key' })).toBeNull()
    expect(screen.queryByRole('table')).toBeNull()
  })

  it("leads each card with the 5-hour and 7-day quota LEFT, 100 minus the share used, each with a bar", async () => {
    await openPlans()
    const primary = card('primary')
    // primary has used 41% of its 5-hour and 63% of its 7-day window.
    // MUTATION: draw the share used and these read 41% and 63%.
    expect(win(primary, 'five_hour').value).toBe('59% left')
    expect(win(primary, 'seven_day').value).toBe('37% left')
    expect((win(primary, 'five_hour').el.querySelector('.lpc-qbar > b') as HTMLElement).style.width).toBe('59%')
    expect(text(card('codex-plan').querySelector('[data-window="five_hour"] .lpc-q-v'))).toBe('78% left')
    // The two figures come first on the card, before its state and holders.
    const order = [...primary.querySelectorAll('.lpc-quota, .lpc-facts')].map((e) => e.className)
    expect(order).toEqual(['lpc-quota', 'lpc-facts'])
  })

  it('draws each reset as its local time and the time until it, with the day when it is not today', async () => {
    const five = Date.now() + (2 * 60 + 10) * 60_000 + 30_000
    const seven = Date.now() + (3 * 24 + 5) * 3_600_000 + 30_000
    withCaps('primary', {
      windows: {
        five_hour: { utilization: 0.25, resets_at: new Date(five).toISOString(), reset: false },
        seven_day: { utilization: 0.5, resets_at: new Date(seven).toISOString(), reset: false },
      },
    })
    await openPlans()
    const w5 = win(card('primary'), 'five_hour')
    const w7 = win(card('primary'), 'seven_day')
    // MUTATION: drop the reset and these are empty.
    expect(w5.at).toBe(expectedAt(five))
    expect(w5.until).toBe('in 2h10m')
    expect(w7.at).toBe(expectedAt(seven))
    expect(w7.at).toMatch(/^(Sun|Mon|Tue|Wed|Thu|Fri|Sat) \d\d:\d\d$/)
    expect(w7.until).toBe('in 3d5h')
    expect(w5.value).toBe('75% left')
  })

  it('draws a stale window as projected, an unmeasured one as unknown, and an unserved reset as unknown', async () => {
    withCaps('primary', { stale: true })
    await openPlans()
    const stale = win(card('primary'), 'five_hour')
    // MUTATION: drop the mark and a stale figure reads as current.
    expect(stale.value).toBe('~59% left')
    expect(stale.el.classList.contains('is-projected')).toBe(true)
    cleanup()
    withCaps('primary', { observed_at: null })
    await openPlans()
    for (const k of ['five_hour', 'seven_day'] as const) {
      const w = win(card('primary'), k)
      // MUTATION: read a missing reading as 0% used and these say 100% left.
      expect(w.value).toBe('unknown')
      expect(w.at).toBe('unknown')
      expect(w.el.querySelector('.lpc-qbar > b')).toBeNull()
    }
    cleanup()
    withCaps('primary', {
      windows: { five_hour: { utilization: 0.4, resets_at: new Date(Date.now() - 3_600_000).toISOString(), reset: true } },
    })
    await openPlans()
    // A window past its reset has refilled: projected, never current; no next reset was served.
    expect(win(card('primary'), 'five_hour').value).toBe('~100% left')
    expect(win(card('primary'), 'five_hour').at).toBe('unknown')
    expect(win(card('primary'), 'seven_day').value).toBe('unknown')
  })

  it('then draws the state, live holders over max agents, Voice it and the lends as one line', async () => {
    withCaps('full-six', { pools: ['workspace', 'voice-it'], lends: { smoke: { max_agents: 2, monthly_spend_cap_usd: null, cap_set: true } }, lend_holders: { smoke: 3 } })
    await openPlans()
    expect(text(card('primary').querySelector('.llp-st'))).toBe('Available')
    expect(text(card('weekly-burn').querySelector('.llp-st'))).toBe('Paused')
    expect(text(card('retired-laptop').querySelector('.llp-st'))).toBe('Sign-in needed')
    expect(text(card('primary').querySelector('.lpc-agents'))).toBe('2/6 agents')
    expect(text(card('full-six').querySelector('.lpc-agents'))).toBe('6/6 agents')
    expect(text(card('full-six').querySelector('.lpc-voice'))).toBe('Voice it')
    expect(card('primary').querySelector('.lpc-voice')).toBeNull()
    const lends = card('full-six').querySelector('.lpc-lends')!
    // MUTATION: drop the lends line and the card says nothing of who borrows it.
    expect(text(lends)).toBe('Lent smoke 3/2')
    expect(lends.querySelector('.lpc-num.is-bad')).not.toBeNull()
    expect(card('primary').querySelector('.lpc-lends')).toBeNull()
  })

  it('marks a lend carried over from before lend caps, and draws no figure off a broker that serves no lends', async () => {
    withCaps('full-six', { lends: { smoke: { max_agents: 6, monthly_spend_cap_usd: null, cap_set: false } }, lend_holders: { smoke: 1 } })
    await openPlans()
    expect(text(card('full-six').querySelector('.lpc-lends'))).toBe('Lent smoke 1 cap not set')
    cleanup()
    spies.loadAccountsBoard.mockImplementation(realLoad)
    await openPlans()
    expect(text(card('full-six').querySelector('.lpc-lends'))).toBe('Lent smoke')
  })

  it('gives each card ONE Manage control, Resume only while paused, Sign in again only while it needs one, and no per-lend button', async () => {
    await openPlans()
    // Sign in again waits on the roles read: the owner is an admin of u-owner.
    await within(card('retired-laptop')).findByRole('button', { name: 'Sign in again retired-laptop' }, WAIT)
    const cards = screen.getAllByRole('article')
    expect(cards.length).toBeGreaterThan(3)
    const first: Readonly<Record<string, string>> = { 'weekly-burn': 'Resume', 'retired-laptop': 'Sign in again' }
    for (const c of cards) {
      // The card's controls: its buttons, then Manage, a link to the plan's sheet.
      const names = [...within(c).queryAllByRole('button'), ...within(c).queryAllByRole('link', { name: /^Manage / })].map((b) => b.textContent)
      const label = c.getAttribute('aria-label')!
      // A plan lent to this workspace is its owner's to manage: its card carries no control.
      const owned = c.getAttribute('data-plan')!.startsWith('u-owner:')
      // MUTATION: put a button on each lend line and full-six carries three.
      expect(names, label).toEqual(!owned ? [] : first[label] !== undefined ? [first[label], 'Manage'] : ['Manage'])
    }
    expect(cards.some((c) => !c.getAttribute('data-plan')!.startsWith('u-owner:'))).toBe(true)
    expect(screen.queryByRole('button', { name: /Edit lend/ })).toBeNull()
  })

  it('opens Manage from anywhere on the card', async () => {
    await openPlans()
    fireEvent.click(card('primary').querySelector('.lpc-quota')!)
    expect(await screen.findByRole('dialog', { name: 'primary' })).toBeTruthy()
  })

  it('draws no text on a card below the body step: the name at the lead step, the quota at the figure step', async () => {
    const rules = cardRules()
    expect(rules.length).toBeGreaterThan(20)
    for (const r of rules) {
      for (const m of r.body.matchAll(/font(?:-size)?\s*:\s*([^;]+)/g)) {
        // MUTATION: write a card label at --t-micro (or a raw 12px) and this names it.
        expect(m[1], r.sel).not.toMatch(/--t-(micro|meta)|\d+(\.\d+)?px/)
      }
    }
    const size = (sel: string) => rules.find((r) => r.sel === sel)?.body.match(/font-size:\s*([^;]+)/)?.[1]?.trim()
    expect(size('.lpc-card')).toBe('var(--t-body)')
    expect(size('.lpc-title')).toBe('var(--t-lead)')
    expect(size('.lpc-q-n')).toBe('var(--t-figure)')
    expect(size('.lpc-q-l')).toBe('var(--t-body)')
    expect(size('.lpc-q-at')).toBe('var(--t-body)')
    // The console's small button is --t-micro: the card's are the regular size, lifted to the body step.
    expect(size('.lpc-foot .c-btn')).toBe('var(--t-body)')
    await openPlans()
    for (const c of screen.getAllByRole('article')) {
      expect(c.querySelector('.c-btn.is-sm, .ctl-mark, .llp-dim'), c.getAttribute('aria-label')!).toBeNull()
    }
  })

  it('fits a phone at 390: one column, nothing wider than the viewport', () => {
    const rules = cardRules()
    const body = (sel: string) => rules.find((r) => r.sel === sel)?.body ?? ''
    // MUTATION: a grid track of a fixed 380px runs past a 390 viewport's padding.
    expect(body('.lpc-grid')).toMatch(/minmax\(min\(100%, \d+px\), 1fr\)/)
    expect(body('.lpc-card')).toMatch(/min-width: 0/)
    expect(body('.lpc-card')).toMatch(/max-width: 100%/)
    const phone = PLANS_CSS.slice(PLANS_CSS.indexOf('@media (max-width: 720px)'))
    expect(phone.slice(0, phone.indexOf('\n}'))).toMatch(/\.lpc-grid\s*\{\s*grid-template-columns:\s*minmax\(0, 1fr\);?\s*\}/)
    for (const r of rules) {
      for (const m of r.body.matchAll(/(?:^|;)\s*(?:min-)?width\s*:\s*(\d+)px/g)) expect(Number(m[1]), r.sel).toBeLessThanOrEqual(120)
    }
  })

  it('draws "No plans", Add plan and the read mark when there are none', async () => {
    spies.loadAccountsBoard.mockImplementation(async () => {
      const r = (await realLoad()) as Result<AccountsBoard> & { status: 'ok' }
      const accounts = r.data.page.accounts.filter((a) => a.provider === 'openai-api')
      return { ...r, data: { ...r.data, page: { ...r.data.page, accounts } } }
    })
    hist = fakeHistory(at)
    render(
      <RouteHarness path={at} history={hist}>
        <LlmProvidersScreen sub="plans" />
      </RouteHarness>,
    )
    const empty = await screen.findByRole('region', { name: 'No plans' }, WAIT)
    expect(within(empty).getByRole('heading', { name: /No plans/ })).toBeTruthy()
    expect(within(empty).getByRole('button', { name: 'Add plan' })).toBeTruthy()
    expect(empty.querySelector('.ctl-mark.is-zero')?.textContent).toBe('read · 0')
    expect(screen.queryByRole('region', { name: 'Plans' })).toBeNull()
  })

  it('draws one h1', async () => {
    await openPlans()
    expect(screen.getAllByRole('heading', { level: 1 }).map((h) => h.textContent)).toEqual(['LLM Providers'])
  })

  it('opens the Manage sheet of the plan ?account= names', async () => {
    at = '/capacity/llm-providers/plans?account=u-owner%3Afull-six'
    await openPlans()
    const sheet = await screen.findByRole('dialog', { name: 'full-six' })
    expect(within(sheet).getByRole('button', { name: 'Remove plan' })).toBeTruthy()
    expect(document.querySelector('.llp-scrim')).not.toBeNull()
  })

  it('draws no scrim when ?account= names a plan not in the list', async () => {
    at = '/capacity/llm-providers/plans?account=u-owner%3Agone'
    await openPlans()
    // MUTATION: draw the scrim for any linked id and the page is dimmed with nothing over it.
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(document.querySelector('.llp-scrim')).toBeNull()
    expect(document.querySelector('.llp-page.has-sheet')).toBeNull()
  })
})

describe('Plans: every control calls its route once', () => {
  it('Pause asks for a reason, then calls setAccountState', async () => {
    await openPlans()
    const s = await manage('primary')
    fireEvent.click(within(s).getByRole('button', { name: 'Pause' }))
    fireEvent.change(within(s).getByRole('textbox', { name: 'Reason' }), { target: { value: 'release run' } })
    fireEvent.click(within(s).getByRole('button', { name: 'Pause plan' }))
    await waitFor(() => expect(api.setAccountState).toHaveBeenCalledTimes(1))
    expect(api.setAccountState).toHaveBeenCalledWith('u-owner:primary', 'PAUSED', 'release run')
  })

  it('Drain asks for a reason, then calls setAccountState', async () => {
    await openPlans()
    const s = await manage('primary')
    fireEvent.click(within(s).getByRole('button', { name: 'Drain' }))
    fireEvent.change(within(s).getByRole('textbox', { name: 'Reason' }), { target: { value: 'moving off' } })
    fireEvent.click(within(s).getByRole('button', { name: 'Drain plan' }))
    await waitFor(() => expect(api.setAccountState).toHaveBeenCalledTimes(1))
    expect(api.setAccountState).toHaveBeenCalledWith('u-owner:primary', 'DRAINING', 'moving off')
  })

  it('Resume on a paused row calls setAccountState with AVAILABLE', async () => {
    await openPlans()
    fireEvent.click(within(card('weekly-burn')).getByRole('button', { name: 'Resume' }))
    await waitFor(() => expect(api.setAccountState).toHaveBeenCalledTimes(1))
    expect(api.setAccountState).toHaveBeenCalledWith('u-owner:weekly-burn', 'AVAILABLE', '')
  })

  it('Refresh calls refreshAccount', async () => {
    await openPlans()
    const s = await manage('primary')
    fireEvent.click(within(s).getByRole('button', { name: 'Refresh' }))
    await waitFor(() => expect(api.refreshAccount).toHaveBeenCalledTimes(1))
    expect(api.refreshAccount).toHaveBeenCalledWith('u-owner:primary')
  })

  it('Save sends each changed field to its own route, once', async () => {
    await openPlans()
    const s = await manage('primary')
    fireEvent.change(within(s).getByRole('spinbutton', { name: 'Max agents' }), { target: { value: '4' } })
    fireEvent.click(within(s).getByRole('button', { name: 'opus' }))
    fireEvent.change(within(s).getByRole('textbox', { name: 'Display name' }), { target: { value: 'Team main' } })
    fireEvent.click(within(s).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.setAccountName).toHaveBeenCalledTimes(1))
    expect(api.setAccountMaxAgents).toHaveBeenCalledTimes(1)
    expect(api.setAccountMaxAgents).toHaveBeenCalledWith('u-owner:primary', 4)
    expect(api.setAccountModelClasses).toHaveBeenCalledTimes(1)
    expect(api.setAccountModelClasses).toHaveBeenCalledWith('u-owner:primary', ['fable', 'sonnet', 'haiku'])
    expect(api.setAccountName).toHaveBeenCalledWith('u-owner:primary', 'Team main')
    expect(spies.setAccountPools).not.toHaveBeenCalled()
  })

  it('Share with Voice it asks for the label, then calls the Voice it pool route', async () => {
    await openPlans()
    const s = await manage('primary')
    fireEvent.click(within(s).getByRole('switch', { name: 'Share with Voice it' }))
    const save = within(s).getByRole('button', { name: 'Save' }) as HTMLButtonElement
    expect(save.disabled).toBe(true)
    fireEvent.change(within(s).getByRole('textbox', { name: 'Type primary to confirm' }), { target: { value: 'primary' } })
    fireEvent.click(save)
    await waitFor(() => expect(spies.setAccountPools).toHaveBeenCalledTimes(1))
    expect(spies.setAccountPools).toHaveBeenCalledWith('u-owner:primary', ['workspace', 'voice-it'], 'primary')
  })

  it('Lend adds the workspace with its agents cap to the whole set', async () => {
    await openPlans()
    const s = await manage('full-six')
    fireEvent.click(within(s).getByRole('button', { name: 'Lend' }))
    const lend = await screen.findByRole('dialog', { name: 'Lend full-six' })
    fireEvent.change(within(lend).getByRole('textbox', { name: 'Workspace' }), { target: { value: 'harbor' } })
    const agents = within(lend).getByRole('spinbutton', { name: 'Agents at once' })
    for (const bad of ['0', '7', '1.5']) {
      fireEvent.change(agents, { target: { value: bad } })
      expect((within(lend).getByRole('button', { name: 'Lend' }) as HTMLButtonElement).disabled, `${bad} armed Lend`).toBe(true)
    }
    fireEvent.change(agents, { target: { value: '3' } })
    fireEvent.click(within(lend).getByRole('button', { name: 'Lend' }))
    await waitFor(() => expect(api.setAccountLending).toHaveBeenCalledTimes(1))
    // smoke was lent before lend caps: it keeps the plan's own max agents, the limit it already had.
    expect(api.setAccountLending).toHaveBeenCalledWith('u-owner:full-six', { smoke: 6, harbor: 3 })
  })

  it("Edit lend opens on that lend and saves its new cap", async () => {
    withCaps('full-six', { lends: { smoke: { max_agents: 2, monthly_spend_cap_usd: null, cap_set: true } }, lend_holders: { smoke: 1 } })
    await openPlans()
    const s = await manage('full-six')
    fireEvent.click(within(s).getByRole('button', { name: 'Edit lend to smoke' }))
    const lend = await screen.findByRole('dialog', { name: 'Lend full-six' })
    expect((within(lend).getByRole('textbox', { name: 'Workspace' }) as HTMLInputElement).value).toBe('smoke')
    const agents = within(lend).getByRole('spinbutton', { name: 'Agents at once' }) as HTMLInputElement
    expect(agents.value).toBe('2')
    fireEvent.change(agents, { target: { value: '4' } })
    fireEvent.click(within(lend).getByRole('button', { name: 'Save cap' }))
    await waitFor(() => expect(api.setAccountLending).toHaveBeenCalledTimes(1))
    expect(api.setAccountLending).toHaveBeenCalledWith('u-owner:full-six', { smoke: 4 })
  })

  it('End takes the workspace off the list', async () => {
    await openPlans()
    const s = await manage('full-six')
    fireEvent.click(within(s).getByRole('button', { name: 'Edit lend to smoke' }))
    const lend = await screen.findByRole('dialog', { name: 'Lend full-six' })
    fireEvent.click(within(lend).getByRole('button', { name: 'End lend to smoke' }))
    await waitFor(() => expect(api.setAccountLending).toHaveBeenCalledTimes(1))
    expect(api.setAccountLending).toHaveBeenCalledWith('u-owner:full-six', [])
  })

  it('Remove plan asks for the label, then calls removeAccount', async () => {
    await openPlans()
    const s = await manage('overflow')
    fireEvent.click(within(s).getByRole('button', { name: 'Remove plan' }))
    const del = await screen.findByRole('dialog', { name: 'Remove plan overflow' })
    const go = within(del).getByRole('button', { name: 'Remove plan' }) as HTMLButtonElement
    expect(go.disabled).toBe(true)
    fireEvent.change(within(del).getByRole('textbox', { name: 'Type overflow to remove' }), { target: { value: 'overflow' } })
    fireEvent.click(go)
    await waitFor(() => expect(api.removeAccount).toHaveBeenCalledTimes(1))
    expect(api.removeAccount).toHaveBeenCalledWith('u-owner:overflow')
  })

  it('Add plan signs in here: begin, then the pasted code', async () => {
    await openPlans()
    fireEvent.click(screen.getByRole('button', { name: 'Add plan' }))
    const add = await screen.findByRole('dialog', { name: 'Add plan' })
    fireEvent.change(within(add).getByRole('textbox', { name: 'Label' }), { target: { value: 'night' } })
    fireEvent.click(within(add).getByRole('button', { name: 'Start sign-in' }))
    await waitFor(() => expect(api.beginAccountSignIn).toHaveBeenCalledTimes(1))
    expect(api.beginAccountSignIn).toHaveBeenCalledWith({ label: 'night', lend_to: [] })
    fireEvent.change(await within(add).findByRole('textbox', { name: 'Sign-in code' }), { target: { value: 'code-1' } })
    fireEvent.click(within(add).getByRole('button', { name: 'Add plan' }))
    await waitFor(() => expect(api.finishAccountSignIn).toHaveBeenCalledTimes(1))
    expect(api.finishAccountSignIn).toHaveBeenCalledWith({ state: 'st-1', code: 'code-1' })
  })

  it("Add plan by the plan's owner mints a one-time link", async () => {
    await openPlans()
    fireEvent.click(screen.getByRole('button', { name: 'Add plan' }))
    const add = await screen.findByRole('dialog', { name: 'Add plan' })
    fireEvent.click(within(add).getByRole('radio', { name: "The plan's owner" }))
    fireEvent.change(within(add).getByRole('textbox', { name: 'Label' }), { target: { value: 'night' } })
    fireEvent.change(within(add).getByRole('textbox', { name: "Owner's email" }), { target: { value: 'owner@example.test' } })
    fireEvent.click(within(add).getByRole('button', { name: 'Create link' }))
    await waitFor(() => expect(api.mintSetupLink).toHaveBeenCalledTimes(1))
    expect(api.mintSetupLink).toHaveBeenCalledWith({ kind: 'pool-account', label: 'night', owner: 'owner@example.test' })
    expect(await within(add).findByDisplayValue('https://console.example.test/setup/link#one')).toBeTruthy()
  })
})

describe('Plans: the per-workspace caps', () => {
  it('adds and removes a cap, and Save sends the whole map once', async () => {
    withCaps('full-six', { per_workspace_max: { smoke: 2 } })
    await openPlans()
    const s = await manage('full-six')
    const list = within(s).getByRole('table', { name: 'Per workspace' })
    expect((within(list).getByRole('spinbutton', { name: 'smoke max agents' }) as HTMLInputElement).value).toBe('2')
    fireEvent.click(within(s).getByRole('button', { name: 'Remove cap for smoke' }))
    fireEvent.click(within(s).getByRole('button', { name: 'Add workspace cap' }))
    fireEvent.change(within(s).getByRole('spinbutton', { name: 'u-owner max agents' }), { target: { value: '3' } })
    // Only the owner and its borrowers may carry a cap: with both listed, there is nothing left to add.
    fireEvent.click(within(s).getByRole('button', { name: 'Add workspace cap' }))
    expect(within(s).queryByRole('button', { name: 'Add workspace cap' })).toBeNull()
    fireEvent.click(within(s).getByRole('button', { name: 'Remove cap for smoke' }))
    fireEvent.click(within(s).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.setAccountPerWorkspaceMax).toHaveBeenCalledTimes(1))
    expect(api.setAccountPerWorkspaceMax).toHaveBeenCalledWith('u-owner:full-six', { 'u-owner': 3 })
    expect(api.setAccountMaxAgents).not.toHaveBeenCalled()
  })

  it('a failed save says why and leaves the row and the list as they were', async () => {
    withCaps('full-six', { per_workspace_max: { smoke: 2 } })
    spies.setAccountPerWorkspaceMax.mockResolvedValue(FAIL)
    await openPlans()
    const reads = spies.loadAccountsBoard.mock.calls.length
    const s = await manage('full-six')
    fireEvent.change(within(s).getByRole('spinbutton', { name: 'smoke max agents' }), { target: { value: '5' } })
    await act(async () => {
      fireEvent.click(within(s).getByRole('button', { name: 'Save' }))
    })
    expect((await within(s).findByRole('alert')).textContent).toContain('max_agents is above the limit')
    expect(api.setAccountPerWorkspaceMax).toHaveBeenCalledWith('u-owner:full-six', { smoke: 5 })
    expect(spies.loadAccountsBoard.mock.calls.length).toBe(reads)
    expect(text(card('full-six').querySelector('.lpc-agents'))).toBe('6/6 agents')
    expect((within(s).getByRole('spinbutton', { name: 'smoke max agents' }) as HTMLInputElement).value).toBe('5')
  })
})

describe('Plans: a control that fails', () => {
  it('says why in its sheet and leaves the row as it was', async () => {
    spies.setAccountMaxAgents.mockResolvedValue(FAIL)
    await openPlans()
    const reads = spies.loadAccountsBoard.mock.calls.length
    const s = await manage('primary')
    fireEvent.change(within(s).getByRole('spinbutton', { name: 'Max agents' }), { target: { value: '40' } })
    await act(async () => {
      fireEvent.click(within(s).getByRole('button', { name: 'Save' }))
    })
    // MUTATION: swallow the failure and the sheet says nothing.
    expect((await within(s).findByRole('alert')).textContent).toContain('max_agents is above the limit')
    expect(api.setAccountMaxAgents).toHaveBeenCalledTimes(1)
    expect(text(card('primary').querySelector('.lpc-agents'))).toBe('2/6 agents')
    expect(spies.loadAccountsBoard.mock.calls.length).toBe(reads)
    expect((within(s).getByRole('spinbutton', { name: 'Max agents' }) as HTMLInputElement).value).toBe('40')
  })
})

describe('Plans: Add plan chooses its vendor', () => {
  const DEVICE = {
    status: 'ok',
    fetchedAt: 0,
    data: { state: 'dev-state-1', user_code: 'WXYZ-7788', verification_uri: 'https://device.example.test/activate', expires_in_seconds: 900, interval_seconds: 7 },
  } as const
  const PENDING = { status: 'ok', fetchedAt: 0, data: { status: 'pending', interval_seconds: null } } as const
  const FILED = { status: 'ok', fetchedAt: 0, data: { status: 'filed', account: { account_id: 'u-owner:chat', label: 'chat', provider: 'openai' }, expires_at: null } } as const
  const EXPIRED = { status: 'ok', fetchedAt: 0, data: { status: 'expired' } } as const

  async function openAdd(): Promise<HTMLElement> {
    await openPlans()
    fireEvent.click(screen.getByRole('button', { name: 'Add plan' }))
    return screen.findByRole('dialog', { name: 'Add plan' })
  }

  /** Lets the spies' promises settle and moves the faked clock by `ms`. */
  async function tick(ms = 0): Promise<void> {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms)
    })
  }

  /** The ChatGPT path, labelled `chat`, started with the clock faked from the press on. */
  async function started(): Promise<HTMLElement> {
    const add = await openAdd()
    fireEvent.click(within(add).getByRole('radio', { name: 'ChatGPT' }))
    fireEvent.change(within(add).getByRole('textbox', { name: 'Label' }), { target: { value: 'chat' } })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    fireEvent.click(within(add).getByRole('button', { name: 'Start sign-in' }))
    await tick()
    return add
  }

  beforeEach(() => {
    spies.beginDeviceSignIn.mockResolvedValue(DEVICE)
    spies.pollDeviceSignIn.mockResolvedValue(PENDING)
  })

  it('shows both vendors, Claude chosen, and Claude keeps its sign-in', async () => {
    const add = await openAdd()
    const vendor = within(add).getByRole('radiogroup', { name: 'Vendor' })
    expect(within(vendor).getAllByRole('radio').map((r) => [text(r), r.getAttribute('aria-checked')])).toEqual([
      ['Claude', 'true'],
      ['ChatGPT', 'false'],
    ])
    expect(within(add).getByRole('radiogroup', { name: 'Signed in by' })).toBeTruthy()
    fireEvent.change(within(add).getByRole('textbox', { name: 'Label' }), { target: { value: 'night' } })
    fireEvent.click(within(add).getByRole('button', { name: 'Start sign-in' }))
    await waitFor(() => expect(api.beginAccountSignIn).toHaveBeenCalledWith({ label: 'night', lend_to: [] }))
    expect(api.beginDeviceSignIn).not.toHaveBeenCalled()
  })

  it('ChatGPT starts the device sign-in and shows the code and a button to its page', async () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    const add = await started()
    expect(api.beginDeviceSignIn).toHaveBeenCalledWith({ label: 'chat', lend_to: [] })
    expect(api.beginAccountSignIn).not.toHaveBeenCalled()
    expect(within(add).queryByRole('radiogroup', { name: 'Signed in by' })).toBeNull()
    expect((within(add).getByRole('textbox', { name: 'Device code' }) as HTMLInputElement).value).toBe('WXYZ-7788')
    fireEvent.click(within(add).getByRole('button', { name: 'Open sign-in' }))
    expect(open).toHaveBeenCalledWith('https://device.example.test/activate', '_blank', 'noopener')
    open.mockRestore()
  })

  it('polls at the interval the start answered, then at each poll\'s own', async () => {
    spies.pollDeviceSignIn.mockResolvedValueOnce({ status: 'ok', fetchedAt: 0, data: { status: 'pending', interval_seconds: 3 } })
    await started()
    await tick(6999)
    expect(api.pollDeviceSignIn).not.toHaveBeenCalled()
    await tick(1)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(1)
    expect(api.pollDeviceSignIn).toHaveBeenCalledWith({ state: 'dev-state-1' })
    await tick(2999)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(1)
    await tick(1)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(2)
    // A pending answer with no interval keeps the start's.
    await tick(6999)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(2)
    await tick(1)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(3)
  })

  it('closes and reloads the list once the plan is filed', async () => {
    spies.pollDeviceSignIn.mockResolvedValue(FILED)
    await started()
    const reads = spies.loadAccountsBoard.mock.calls.length
    await tick(7000)
    // The list's reload runs on the faked clock too.
    await tick(5000)
    vi.useRealTimers()
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Add plan' })).toBeNull())
    expect(spies.loadAccountsBoard.mock.calls.length).toBeGreaterThan(reads)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(1)
  })

  it('sets a changed max agents on the filed plan', async () => {
    spies.pollDeviceSignIn.mockResolvedValue(FILED)
    const add = await openAdd()
    fireEvent.click(within(add).getByRole('radio', { name: 'ChatGPT' }))
    fireEvent.change(within(add).getByRole('textbox', { name: 'Label' }), { target: { value: 'chat' } })
    fireEvent.change(within(add).getByRole('spinbutton', { name: 'Max agents' }), { target: { value: '3' } })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    fireEvent.click(within(add).getByRole('button', { name: 'Start sign-in' }))
    await tick()
    await tick(7000)
    await tick()
    expect(api.setAccountMaxAgents).toHaveBeenCalledWith('u-owner:chat', 3)
  })

  it('says max agents was not set when the filed answer names no plan', async () => {
    spies.pollDeviceSignIn.mockResolvedValue({ status: 'ok', fetchedAt: 0, data: { status: 'filed', account: null, expires_at: null } })
    const add = await openAdd()
    fireEvent.click(within(add).getByRole('radio', { name: 'ChatGPT' }))
    fireEvent.change(within(add).getByRole('textbox', { name: 'Label' }), { target: { value: 'chat' } })
    fireEvent.change(within(add).getByRole('spinbutton', { name: 'Max agents' }), { target: { value: '3' } })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    fireEvent.click(within(add).getByRole('button', { name: 'Start sign-in' }))
    await tick()
    await tick(7000)
    expect(within(add).getByRole('alert').textContent).toBe('Plan chat added; max agents not set: the platform did not name the plan')
    expect(api.setAccountMaxAgents).not.toHaveBeenCalled()
    await tick(60_000)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(1)
  })

  it('says the code expired, stops polling, and starts again on the button', async () => {
    spies.pollDeviceSignIn.mockResolvedValue(EXPIRED)
    const add = await started()
    await tick(7000)
    expect(text(add)).toContain('Code expired')
    expect(within(add).queryByRole('textbox', { name: 'Device code' })).toBeNull()
    await tick(60_000)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(1)
    spies.pollDeviceSignIn.mockResolvedValue(PENDING)
    fireEvent.click(within(add).getByRole('button', { name: 'Start again' }))
    await tick()
    expect(api.beginDeviceSignIn).toHaveBeenCalledTimes(2)
    expect((within(add).getByRole('textbox', { name: 'Device code' }) as HTMLInputElement).value).toBe('WXYZ-7788')
    await tick(7000)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(2)
  })

  it('reads the code as expired once its time is up, whatever the polls answered', async () => {
    spies.beginDeviceSignIn.mockResolvedValue({ ...DEVICE, data: { ...DEVICE.data, expires_in_seconds: 10 } })
    spies.pollDeviceSignIn.mockResolvedValue(FAIL)
    const add = await started()
    await tick(7000)
    expect(within(add).getByRole('alert').textContent).toContain('max_agents is above the limit')
    await tick(7000)
    expect(text(add)).toContain('Code expired')
    await tick(60_000)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(2)
  })

  it('stops polling when the sheet closes', async () => {
    const add = await started()
    await tick(7000)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(1)
    fireEvent.click(within(add).getByRole('button', { name: 'Close' }))
    await tick()
    expect(screen.queryByRole('dialog', { name: 'Add plan' })).toBeNull()
    await tick(60_000)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(1)
  })

  it('a failed start says why and leaves the sheet as it was', async () => {
    spies.beginDeviceSignIn.mockResolvedValue(FAIL)
    const add = await started()
    expect(within(add).getByRole('alert').textContent).toContain('max_agents is above the limit')
    expect(within(add).queryByRole('textbox', { name: 'Device code' })).toBeNull()
    expect(within(add).getByRole('button', { name: 'Start sign-in' })).toBeTruthy()
    expect((within(add).getByRole('textbox', { name: 'Label' }) as HTMLInputElement).value).toBe('chat')
    await tick(60_000)
    expect(api.pollDeviceSignIn).not.toHaveBeenCalled()
  })

  it('a failed poll says why, keeps the code and polls on', async () => {
    spies.pollDeviceSignIn.mockResolvedValueOnce(FAIL)
    const add = await started()
    await tick(7000)
    expect(within(add).getByRole('alert').textContent).toContain('max_agents is above the limit')
    expect((within(add).getByRole('textbox', { name: 'Device code' }) as HTMLInputElement).value).toBe('WXYZ-7788')
    await tick(7000)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(2)
    expect(within(add).queryByRole('alert')).toBeNull()
  })

  /**
   * The words a reader sees in the sheet, text node by text node (proseapp.tsx's
   * rule): what sits behind an (i) -- its hidden copy and its tooltip -- and the
   * (i) glyph itself are not on the surface, so they are left out.
   */
  function words(el: HTMLElement): string[] {
    const copy = el.cloneNode(true) as HTMLElement
    for (const n of copy.querySelectorAll('[data-help-description], [hidden], [role="tooltip"], .acct-i, style, script')) n.remove()
    const walk = document.createTreeWalker(copy, NodeFilter.SHOW_TEXT)
    const out: string[] = []
    for (let n = walk.nextNode(); n !== null; n = walk.nextNode()) out.push(...(n.textContent ?? '').split(/\s+/).filter((t) => /[\p{L}\p{N}]/u.test(t)))
    return out
  }

  it('keeps the sheet to its words: no explanatory prose on either path', async () => {
    const add = await openAdd()
    // Claude: the sheet's 20 words before this change; the choice's two names
    // take the place of the head's sub line, which repeated the vendor.
    expect(words(add).join(' ')).toBe("Add plan Claude ChatGPT Signed in by Me, here The plan's owner Label Max agents 1 Claude sign-in Start sign-in Cancel")
    fireEvent.click(within(add).getByRole('radio', { name: 'ChatGPT' }))
    fireEvent.change(within(add).getByRole('textbox', { name: 'Label' }), { target: { value: 'chat' } })
    expect(words(add).join(' ')).toBe('Add plan Claude ChatGPT Label Max agents 1 ChatGPT sign-in Start sign-in Cancel')
    fireEvent.click(within(add).getByRole('button', { name: 'Start sign-in' }))
    await within(add).findByRole('textbox', { name: 'Device code' })
    expect(words(add).join(' ')).toBe('Add plan Claude ChatGPT Label Max agents 1 ChatGPT sign-in Open sign-in 2 Code Cancel')
    for (const p of add.querySelectorAll('p')) expect(p.getAttribute('role')).toBe('alert')
  })

  it('fits a phone at 390: the device step is drawn only from rules with no fixed width past the viewport', async () => {
    const add = await started()
    const flat = PLANS_CSS.replace(/\/\*[\s\S]*?\*\//g, '')
    const rules = [...flat.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((m) => ({ sel: m[1]!.trim(), body: m[2]! }))
    const classes = new Set([...add.querySelectorAll('[class]')].flatMap((e) => [...e.classList]).filter((c) => c.startsWith('llp-')))
    expect(classes.size).toBeGreaterThan(0)
    for (const c of classes) {
      const own = rules.filter((r) => new RegExp(`\\.${c}(?![\\w-])`).test(r.sel))
      for (const r of own) for (const m of r.body.matchAll(/(?:^|;)\s*(?:min-)?width\s*:\s*(\d+)px/g)) expect(Number(m[1]), r.sel).toBeLessThanOrEqual(120)
    }
    expect(add.querySelector('[style*="width"]')).toBeNull()
  })
})

describe('Plans: Manage signs a plan in again', () => {
  const DEVICE = {
    status: 'ok',
    fetchedAt: 0,
    data: { state: 'dev-state-2', user_code: 'QRST-4455', verification_uri: 'https://device.example.test/activate', expires_in_seconds: 900, interval_seconds: 5 },
  } as const
  const REFUSED = {
    status: 'error',
    error: { kind: 'validation', httpStatus: 400, code: null, message: 'the code was already used or has expired' },
  } as const

  /** The sheet's section titles, top to bottom. */
  function sections(sheet: HTMLElement): string[] {
    return [...sheet.querySelectorAll('section.llp-ss')].map((s) => s.getAttribute('aria-label') ?? '')
  }

  /** The sign-in section of a sheet, under either of its titles. */
  function signIn(sheet: HTMLElement): HTMLElement {
    return (sheet.querySelector('section[aria-label="Sign in again"]') ?? sheet.querySelector('section[aria-label="Replace sign-in"]')) as HTMLElement
  }

  async function tick(ms = 0): Promise<void> {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms)
    })
  }

  beforeEach(() => {
    spies.beginDeviceSignIn.mockResolvedValue(DEVICE)
    spies.pollDeviceSignIn.mockResolvedValue({ status: 'ok', fetchedAt: 0, data: { status: 'pending', interval_seconds: null } })
  })

  it('puts "Sign in again" first while the plan needs a sign-in, and "Replace sign-in" last while it is healthy', async () => {
    await openPlans()
    expect(text(card('retired-laptop'))).toContain('Sign-in needed')
    // MUTATION: draw the section last whatever the state and this reads Leasing first.
    expect(sections(await manage('retired-laptop'))).toEqual(['Sign in again', 'Leasing', 'Limits', 'Lends', 'Voice it', 'Name'])
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(sections(await manage('primary'))).toEqual(['Leasing', 'Limits', 'Lends', 'Voice it', 'Name', 'Replace sign-in'])
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(sections(await manage('codex-plan')).at(-1)).toBe('Replace sign-in')
  })

  it('a Claude plan starts with its own label and its lends, opens the sign-in, and finishes with the pasted code', async () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    await openPlans()
    const sheet = await manage('retired-laptop')
    const sec = signIn(sheet)
    fireEvent.click(within(sec).getByRole('button', { name: 'Start sign-in' }))
    // MUTATION: send Add plan's `lend_to: []` and the plan's lend to eng ends.
    await waitFor(() => expect(api.beginAccountSignIn).toHaveBeenCalledWith({ label: 'retired-laptop', lend_to: ['eng'] }))
    expect(api.beginDeviceSignIn).not.toHaveBeenCalled()
    fireEvent.click(await within(sec).findByRole('button', { name: 'Open sign-in' }))
    expect(open).toHaveBeenCalledWith('https://sign-in.example.test/authorize', '_blank', 'noopener')
    open.mockRestore()
    const done = within(sec).getByRole('button', { name: 'Sign in again' }) as HTMLButtonElement
    expect(done.disabled).toBe(true)
    fireEvent.change(within(sec).getByRole('textbox', { name: 'Sign-in code' }), { target: { value: 'pasted-code' } })
    // The broker lifts REAUTH_REQUIRED when the new pair registers: the next read says Available.
    withCaps('retired-laptop', { state: 'AVAILABLE', reason: undefined })
    spies.finishAccountSignIn.mockResolvedValue({ status: 'ok', fetchedAt: 0, data: { account: { account_id: 'u-owner:retired-laptop', state: 'AVAILABLE' }, expires_at: null } })
    const reads = spies.loadAccountsBoard.mock.calls.length
    fireEvent.click(done)
    await waitFor(() => expect(api.finishAccountSignIn).toHaveBeenCalledWith({ state: 'st-1', code: 'pasted-code' }))
    // THE RESULT: the list re-read, the sheet still open, the plan Available with its lend, the section last.
    await waitFor(() => expect(sections(screen.getByRole('dialog', { name: 'retired-laptop' })).at(-1)).toBe('Replace sign-in'))
    expect(spies.loadAccountsBoard.mock.calls.length).toBeGreaterThan(reads)
    expect(api.setAccountState).not.toHaveBeenCalled()
    expect(text(card('retired-laptop'))).toContain('Available')
    expect(text(card('retired-laptop').querySelector('.lpc-lends'))).toContain('eng')
    const after = screen.getByRole('dialog', { name: 'retired-laptop' })
    expect(within(after).getByRole('button', { name: 'Edit lend to eng' })).toBeTruthy()
    expect(within(signIn(after)).getByRole('button', { name: 'Start sign-in' })).toBeTruthy()
  })

  it('puts the state back when the registered plan still reads Sign-in needed', async () => {
    await openPlans()
    const sec = signIn(await manage('retired-laptop'))
    fireEvent.click(within(sec).getByRole('button', { name: 'Start sign-in' }))
    fireEvent.change(await within(sec).findByRole('textbox', { name: 'Sign-in code' }), { target: { value: 'pasted-code' } })
    spies.finishAccountSignIn.mockResolvedValue({ status: 'ok', fetchedAt: 0, data: { account: { account_id: 'u-owner:retired-laptop', state: 'REAUTH_REQUIRED' }, expires_at: null } })
    fireEvent.click(within(sec).getByRole('button', { name: 'Sign in again' }))
    await waitFor(() => expect(api.setAccountState).toHaveBeenCalledWith('u-owner:retired-laptop', 'AVAILABLE', ''))
    expect(api.setAccountState).toHaveBeenCalledTimes(1)
  })

  it('a ChatGPT plan starts the device sign-in with its own label and its lends', async () => {
    await openPlans()
    const sec = signIn(await manage('codex-plan'))
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    fireEvent.click(within(sec).getByRole('button', { name: 'Start sign-in' }))
    await tick()
    // MUTATION: send `lend_to: []` and the plan's lend to smoke ends.
    expect(api.beginDeviceSignIn).toHaveBeenCalledWith({ label: 'codex-plan', lend_to: ['smoke'] })
    expect(api.beginAccountSignIn).not.toHaveBeenCalled()
    expect((within(sec).getByRole('textbox', { name: 'Device code' }) as HTMLInputElement).value).toBe('QRST-4455')
    expect(text(sec)).toContain('waiting · 15:00 left')
    await tick(5000)
    expect(api.pollDeviceSignIn).toHaveBeenCalledWith({ state: 'dev-state-2' })
  })

  it('a ChatGPT code that expires changes nothing and offers Start again, which starts with the lends again', async () => {
    spies.pollDeviceSignIn.mockResolvedValue({ status: 'ok', fetchedAt: 0, data: { status: 'expired' } })
    await openPlans()
    const sec = signIn(await manage('codex-plan'))
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    fireEvent.click(within(sec).getByRole('button', { name: 'Start sign-in' }))
    await tick()
    await tick(5000)
    expect(text(sec)).toContain('Code expired')
    expect(within(sec).queryByRole('textbox', { name: 'Device code' })).toBeNull()
    await tick(60_000)
    expect(api.pollDeviceSignIn).toHaveBeenCalledTimes(1)
    expect(api.setAccountState).not.toHaveBeenCalled()
    fireEvent.click(within(sec).getByRole('button', { name: 'Start again' }))
    await tick()
    expect(api.beginDeviceSignIn).toHaveBeenCalledTimes(2)
    expect(api.beginDeviceSignIn).toHaveBeenLastCalledWith({ label: 'codex-plan', lend_to: ['smoke'] })
  })

  it('a refused code leaves everything as it was and offers Start again', async () => {
    await openPlans()
    const sheet = await manage('retired-laptop')
    const sec = signIn(sheet)
    fireEvent.click(within(sec).getByRole('button', { name: 'Start sign-in' }))
    fireEvent.change(await within(sec).findByRole('textbox', { name: 'Sign-in code' }), { target: { value: 'spent-code' } })
    spies.finishAccountSignIn.mockResolvedValue(REFUSED)
    const reads = spies.loadAccountsBoard.mock.calls.length
    fireEvent.click(within(sec).getByRole('button', { name: 'Sign in again' }))
    expect((await within(sec).findByRole('alert')).textContent).toBe('Sign-in refused: the code was already used or has expired. Nothing changed.')
    const code = within(sec).getByRole('textbox', { name: 'Sign-in code' }) as HTMLInputElement
    expect(code.disabled).toBe(true)
    expect(code.value).toBe('')
    expect(within(sec).queryByRole('button', { name: 'Sign in again' })).toBeNull()
    // Nothing else moved: no state call, no re-read, the plan still Sign-in needed with its lend.
    expect(api.setAccountState).not.toHaveBeenCalled()
    expect(spies.loadAccountsBoard.mock.calls.length).toBe(reads)
    expect(sections(sheet)[0]).toBe('Sign in again')
    expect(text(card('retired-laptop'))).toContain('Sign-in needed')
    expect(within(sheet).getByRole('button', { name: 'Edit lend to eng' })).toBeTruthy()
    fireEvent.click(within(sec).getByRole('button', { name: 'Start again' }))
    await waitFor(() => expect(api.beginAccountSignIn).toHaveBeenCalledTimes(2))
    expect(api.beginAccountSignIn).toHaveBeenLastCalledWith({ label: 'retired-laptop', lend_to: ['eng'] })
  })

  it("draws no control for a borrower: the lent plan reads Sign-in needed and its sheet has no sign-in", async () => {
    withCaps('shared', { state: 'REAUTH_REQUIRED' })
    await openPlans()
    // The owner of a plan in the same state has the control...
    expect(within(await manage('retired-laptop')).getByRole('button', { name: 'Start sign-in' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    // ...the borrower of one has none.
    expect(text(card('shared'))).toContain('Sign-in needed')
    expect(within(card('shared')).queryAllByRole('button')).toEqual([])
    cleanup()
    at = '/capacity/llm-providers/plans?account=eng%3Ashared'
    await openPlans()
    const sheet = await screen.findByRole('dialog', { name: 'shared' })
    // MUTATION: draw the section outside the owner's gate and a borrower could re-register the owner's plan.
    expect(signIn(sheet)).toBeNull()
    expect(within(sheet).queryByRole('button', { name: /Start sign-in|Sign in again/ })).toBeNull()
  })

  it('keeps the section to one label a step: every explanation behind an (i)', async () => {
    await openPlans()
    const sec = signIn(await manage('retired-laptop'))
    const visible = (el: HTMLElement) => {
      const copy = el.cloneNode(true) as HTMLElement
      for (const n of copy.querySelectorAll('[hidden], [role="tooltip"], .acct-i')) n.remove()
      const walk = document.createTreeWalker(copy, NodeFilter.SHOW_TEXT)
      const out: string[] = []
      for (let n = walk.nextNode(); n !== null; n = walk.nextNode()) out.push(n.textContent ?? '')
      return out.join(' ').replace(/\s+/g, ' ').trim()
    }
    expect(visible(sec)).toBe('Sign in again 1 Claude sign-in Start sign-in Label, lends and settings kept')
    expect(sec.querySelectorAll('.acct-i').length).toBe(3)
    for (const p of sec.querySelectorAll('p')) expect(p.getAttribute('role')).toBe('alert')
  })
})

describe('Plans: a card that needs a sign-in has Sign in again', () => {
  const eng = (role: string | null, via: 'member' | 'platform_admin') => ({
    tenant_id: 'eng',
    display_name: 'Engineering',
    group: 'eng-team@example.test',
    kind: 'group' as const,
    via,
    ...(role === null ? {} : { role: { name: role, source: via === 'platform_admin' ? 'platform_admin' : 'override' } }),
  })

  /** The list as served, `shared` (lent here by eng) needing a sign-in; under eng once the tab switches there. */
  function lentNeedsSignIn(): void {
    spies.loadAccountsBoard.mockImplementation(async () => {
      const r = (await realLoad()) as Result<AccountsBoard> & { status: 'ok' }
      const accounts = r.data.page.accounts.map((a) => (a.label === 'shared' ? { ...a, state: 'REAUTH_REQUIRED', reason: 'refresh refused' } : a))
      return { ...r, data: { ...r.data, page: { ...r.data.page, accounts, tenant_id: chosenTenant() === 'eng' ? 'eng' : r.data.page.tenant_id } } }
    })
  }

  function mine(...choices: object[]): void {
    spies.loadMyTenants.mockResolvedValue({ status: 'ok', fetchedAt: 0, data: choices })
  }

  afterEach(() => {
    chooseTenant(null)
  })

  it('in the owning workspace, for an admin of it: the card opens Manage at "Sign in again", focused, and starts nothing', async () => {
    mine(PERSONAL)
    await openPlans()
    const c = card('retired-laptop')
    expect(text(c)).toContain('Sign-in needed')
    // MUTATION: leave the card with Manage alone and there is nothing named Sign in again on it.
    const press = await within(c).findByRole('button', { name: 'Sign in again retired-laptop' }, WAIT)
    // Beside the button the state is its dot and tip; the words stay for a screen reader (the prose ratchet).
    expect(text(c.querySelector('.llp-st .sk-vh'))).toBe('Sign-in needed')
    fireEvent.click(press)
    const sheet = await screen.findByRole('dialog', { name: 'retired-laptop' })
    const sec = sheet.querySelector('section[aria-label="Sign in again"]')
    // MUTATION: open Manage the way its own button does and focus stays on the sheet's heading.
    await waitFor(() => expect(document.activeElement).toBe(sec))
    expect(hist.entries[hist.index]).toContain('account=u-owner%3Aretired-laptop')
    expect(api.beginAccountSignIn).not.toHaveBeenCalled()
    expect(api.beginDeviceSignIn).not.toHaveBeenCalled()
  })

  for (const role of ['viewer', 'member']) {
    it(`in the owning workspace, for a ${role} of it: no button on the card`, async () => {
      mine({ ...PERSONAL, role: { name: role, source: 'override' } })
      await openPlans()
      await waitFor(() => expect(spies.loadMyTenants).toHaveBeenCalled())
      await act(async () => {
        await Promise.resolve()
      })
      const c = card('retired-laptop')
      expect(text(c)).toContain('Sign-in needed')
      // MUTATION: draw the button on every owned card and a viewer of the owner gets one.
      expect(within(c).queryByRole('button', { name: /Sign in again/ })).toBeNull()
      expect(within(c).getByRole('link', { name: 'Manage retired-laptop' })).toBeTruthy()
    })
  }

  for (const [who, owner] of [
    ['a platform admin', eng('admin', 'platform_admin')],
    ['an admin of the owner', eng('admin', 'member')],
  ] as const) {
    it(`on a lent card, for ${who}: switches this tab to the owner and opens Manage at "Sign in again"`, async () => {
      lentNeedsSignIn()
      mine(PERSONAL, owner)
      await openPlans()
      const c = card('shared')
      // MUTATION: offer the button on owned cards only and a lent card has none.
      const press = await within(c).findByRole('button', { name: 'Sign in again shared' }, WAIT)
      expect(within(c).queryByRole('link', { name: 'Manage shared' })).toBeNull()
      fireEvent.click(press)
      // MUTATION: open the sheet without switching and the tab still acts as u-owner.
      expect(chosenTenant()).toBe('eng')
      await waitFor(() => expect(screen.getByRole('dialog', { name: 'shared' }).querySelector('section[aria-label="Sign in again"]')).toBeTruthy(), WAIT)
      const sec = screen.getByRole('dialog', { name: 'shared' }).querySelector('section[aria-label="Sign in again"]')
      await waitFor(() => expect(document.activeElement).toBe(sec), WAIT)
      expect(api.beginAccountSignIn).not.toHaveBeenCalled()
    })
  }

  it('on a lent card, for a person who cannot manage the owner: no button, and the (i) names the owner', async () => {
    lentNeedsSignIn()
    mine(PERSONAL, eng('member', 'member'))
    await openPlans()
    await waitFor(() => expect(spies.loadMyTenants).toHaveBeenCalled())
    const c = card('shared')
    expect(text(c)).toContain('Sign-in needed')
    // MUTATION: count any membership as managing and the button is drawn here.
    expect(within(c).queryByRole('button', { name: /Sign in again/ })).toBeNull()
    // MUTATION: keep the old tip and it names nobody to ask.
    await waitFor(() => expect(c.querySelector('.llp-st')?.getAttribute('title')).toContain('Engineering'))
  })

  it('draws no button on a healthy card', async () => {
    mine(PERSONAL, eng('admin', 'platform_admin'))
    await openPlans()
    await waitFor(() => expect(spies.loadMyTenants).toHaveBeenCalled())
    for (const label of ['primary', 'codex-plan', 'shared']) {
      expect(within(card(label)).queryByRole('button', { name: /Sign in again/ }), label).toBeNull()
    }
    expect(within(card('primary')).getByRole('link', { name: 'Manage primary' })).toBeTruthy()
  })

  it('fits a phone at 390: the button is held inside its card', async () => {
    await openPlans()
    const press = await within(card('retired-laptop')).findByRole('button', { name: 'Sign in again retired-laptop' }, WAIT)
    const flat = PLANS_CSS.replace(/\/\*[\s\S]*?\*\//g, '')
    const rules = [...flat.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((m) => ({ sel: m[1]!.trim(), body: m[2]! }))
    // MUTATION: drop the cap and a long label in a 358px card runs past its edge.
    expect(rules.find((r) => r.sel === '.lpc-foot .c-btn')?.body).toMatch(/max-width:\s*100%/)
    expect(rules.find((r) => r.sel === '.lpc-foot')?.body).toMatch(/flex-wrap:\s*wrap/)
    for (const r of rules.filter((r) => /\.lpc-foot|\.c-btn/.test(r.sel) && /\.lpc-/.test(r.sel))) {
      for (const m of r.body.matchAll(/(?:^|;)\s*(?:min-)?width\s*:\s*(\d+)px/g)) expect(Number(m[1]), r.sel).toBeLessThanOrEqual(120)
    }
    expect(press.getAttribute('style')).toBeNull()
    expect(press.closest('.lpc-foot')).toBeTruthy()
  })
})
