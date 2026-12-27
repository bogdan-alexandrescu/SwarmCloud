/* eslint-disable testing-library/no-node-access -- the trace's turns and sessions are read by their data attributes, as voice.debug.trace.test.tsx reads them */
/**
 * VOICE IT › TELEMETRY ON THE ADDRESS, THROUGH APP (issue 528 requirements 1
 * and 5, epic 529), mounting the whole App over a stubbed API:
 *
 *   * /voice/telemetry?s=<id>&range=7d&metric=cost opens with that session
 *     picked, that range and that day figure;
 *   * /voice/telemetry?s=<id>&open=<n> keeps both keys once the reads land,
 *     and the trace draws that session with turn n open, again after a
 *     remount (a reload or a copied link);
 *   * a session press, in the page's list or the trace's, is one push that
 *     clears `open`; a range, a day figure or a turn press is written in
 *     place, so history does not grow;
 *   * a range, metric, session or turn the page will not take opens the
 *     default, says so in ONE link notice (route.badlinks.test.tsx's) and is
 *     removed from the bar in place;
 *   * a turn is opened only on the session the address names: never on the
 *     newest trace drawn in place of a session that has none.
 *
 * MUTATION: keep the range, the picked session or the metric in useState ->
 * the opens-with case goes red; read `?s=&open=` once off window.location in
 * DebugTrace -> the press cases go red (nothing is written back); write a
 * session press as a replace, or leave `open` behind -> the push case goes red.
 * Drop any one check of a link's value -> its bad-value case goes red; apply
 * `open` to whichever session the trace draws -> the untraced case goes red.
 *
 * Stubbed fetch only; no network, no credentials. Placeholders only.
 */
// eslint-disable-next-line testing-library/no-manual-cleanup -- the remount case unmounts App over the same history
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

type Json = Record<string, unknown>

const DEFAULT = 'u-ann'
const WAIT = { timeout: 10_000 }

const MINE: Json[] = [{ tenant_id: DEFAULT, display_name: 'ann@example.com', kind: 'user', via: 'personal', role: { name: 'admin', source: 'personal' } }]
const ME = {
  tenant: { tenant_id: DEFAULT, kind: 'user', display_name: 'Your workspace' },
  principal: { email: 'ann@example.com', domain: 'example.com', groups: [], is_admin: true },
  environment: 'dev',
  environment_declared: true,
}

const pct = (p50: number | null, p90: number | null, max: number | null) => ({ p50, p90, max })

function telSession(id: string, day: string, first: string): Json {
  return {
    session_id: id,
    tenant_id: 'ws-one',
    person: 'owner@example.com',
    generation: 1,
    first_at: first,
    last_at: first,
    day,
    minutes: 2,
    utterances: 4,
    syntheses: 3,
    stt_errors: 0,
    tts_errors: 0,
    stt_audio_s: 10,
    tts_audio_s: 12,
    metrics_samples: 24,
    percentiles: {
      stt_final_ms: pct(300, 400, 500),
      stt_first_partial_ms: pct(100, 150, 200),
      stt_rtf: pct(0.1, 0.1, 0.1),
      tts_first_audio_ms: pct(200, 250, 300),
      tts_rtf: pct(0.2, 0.2, 0.2),
    },
    peaks: { gpu_util_pct: 50, gpu_mem_used_mib: 1024, cpu_pct: 20, memory_used_mib: 2048, disk_used_gb: 10, vllm_queue: 0, kv_cache_pct: 5 },
    start_phases: {},
    machine_usd: 1,
    machine_usd_reason: null,
    stockouts: 0,
    stockouts_reason: null,
  }
}

/** Newest first, as the timeline serves them: vs_2 is the default pick. */
const TEL = [telSession('vs_2', '2026-11-10', '2026-11-10T09:00:00+00:00'), telSession('vs_1', '2026-11-09', '2026-11-09T08:00:00+00:00')]
/** A session with telemetry and no trace, older than seven days: only the wider ranges serve it. */
const UNTRACED = telSession('vs_3', '2026-10-20', '2026-10-20T08:00:00+00:00')
const DAYS = [
  { day: '2026-11-09', sessions: 1, minutes: 2, utterances: 4, syntheses: 3, stt_errors: 0, tts_errors: 0, stt_final_ms_p90: 400, tts_first_audio_ms_p90: 250, machine_usd: 1, machine_usd_reason: null, stockouts: 0, stockouts_reason: null },
  { day: '2026-11-10', sessions: 1, minutes: 2, utterances: 4, syntheses: 3, stt_errors: 0, tts_errors: 0, stt_final_ms_p90: 400, tts_first_audio_ms_p90: 250, machine_usd: 1, machine_usd_reason: null, stockouts: 0, stockouts_reason: null },
]

const turn = (n: number, said: string): Json => ({
  n,
  at: '2026-11-10T09:00:04+00:00',
  secs: 1,
  lines: [{ who: 'person', text: [said] }],
  handoff: null,
  read: [],
  drawn: [],
  none: 'Answered in words: no card needed.',
  none_code: 'answered_in_words',
  told: ['Done'],
  events: { pieces: 1, finals: 1, empty_finals: 0, handoffs: 0, barge_ins: 0 },
})

function trace(id: string, engine: string, started: string): Json {
  return {
    session_id: id,
    project_id: null,
    engine,
    engine_code: engine === 'Own speech' ? 'own' : 'gpt-live',
    started,
    minutes: 1,
    turns: [turn(1, `First turn of ${id}`), turn(2, `Second turn of ${id}`)],
    events: { pieces: 2, finals: 2, empty_finals: 0, handoffs: 0, barge_ins: 0, replies: 2 },
    scope: 'platform',
  }
}

const TRACES = [trace('vs_2', 'Own speech', '2026-11-10T09:00:00+00:00'), trace('vs_1', 'GPT-Live', '2026-11-09T08:00:00+00:00')]
const LIST = {
  sessions: TRACES.map((t) => ({ session_id: t.session_id, project_id: null, engine: t.engine, engine_code: t.engine_code, started: t.started, turns: 2, cards: 0, refused: 0 })),
  scope: 'platform',
}

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

function urlOf(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input
  return input instanceof URL ? input.href : input.url
}

/** Every URL App asked for, in order. */
let calls: string[] = []

function api(): void {
  calls = []
  globalThis.fetch = vi.fn((input: RequestInfo | URL) => {
    const url = urlOf(input)
    calls.push(url)
    if (url.includes('/v1/tenants/mine')) return Promise.resolve(json(200, MINE))
    if (url.includes('/v1/tenants/me')) return Promise.resolve(json(200, ME))
    if (url.includes('/v1/voice/trace/sessions/')) {
      const id = decodeURIComponent(url.split('/v1/voice/trace/sessions/')[1]!.split('?')[0]!)
      const found = TRACES.find((t) => t.session_id === id)
      return Promise.resolve(found ? json(200, found) : json(404, { code: 'not_found', message: 'no trace' }))
    }
    if (url.includes('/v1/voice/trace/sessions')) return Promise.resolve(json(200, LIST))
    if (url.includes('/v1/voice/telemetry/sessions/')) {
      const id = decodeURIComponent(url.split('/v1/voice/telemetry/sessions/')[1]!.split('?')[0]!)
      return Promise.resolve(json(200, { session: TEL.find((s) => s.session_id === id) ?? TEL[0], samples: [], scope: 'platform', tz: 'UTC' }))
    }
    if (url.includes('/v1/voice/telemetry/sessions')) {
      const q = new URL(url, 'http://localhost').searchParams
      const days = (Date.parse(q.get('to') ?? '') - Date.parse(q.get('from') ?? '')) / 86_400_000 + 1
      return Promise.resolve(json(200, { sessions: days > 7 ? [...TEL, UNTRACED] : TEL, scope: 'platform', tz: 'UTC' }))
    }
    if (url.includes('/v1/voice/telemetry/days')) return Promise.resolve(json(200, { days: DAYS, scope: 'platform', tz: 'UTC' }))
    return Promise.resolve(json(503, { detail: 'Unavailable' }))
  })
}

class FakeSource {
  readonly url: string
  readyState = 1
  constructor(url: string) {
    this.url = url
  }
  addEventListener() {}
  close() {
    this.readyState = 2
  }
}

async function mount(path: string) {
  vi.stubEnv('VITE_LIVE', '1')
  await vi.dynamicImportSettled()
  vi.resetModules()
  api()
  const mod = await import('../App')
  window.history.pushState(null, '', path)
  render(<mod.App />)
  return mod
}

/** The bar's path and query, without the workspace key the console adds for the open workspace. */
function bar(): string {
  const q = new URLSearchParams(window.location.search)
  q.delete('workspace')
  const rest = q.toString()
  return window.location.pathname + (rest === '' ? '' : `?${rest}`)
}

const query = (): URLSearchParams => new URLSearchParams(window.location.search)

async function settle(ms = 80) {
  await act(async () => {
    await new Promise((r) => setTimeout(r, ms))
  })
}

const card = (): HTMLElement | null => document.querySelector<HTMLElement>('[data-card="trace"]')
const pageRow = (id: string): HTMLElement => document.querySelector<HTMLElement>(`.vtel-sessions [data-session="${id}"] button`)!
const traceRow = (id: string): HTMLElement => card()!.querySelector<HTMLElement>(`ol [data-session="${id}"] button`)!
const turnButton = (n: number): HTMLElement => within(card()!.querySelector<HTMLElement>(`tr[data-turn="${n}"]`)!).getByRole('button')

/** The page is drawn with the trace's session heading in place. */
async function loaded(engine: RegExp) {
  await screen.findByRole('heading', { level: 1, name: 'Telemetry' }, WAIT)
  await waitFor(() => expect(card()).not.toBeNull(), WAIT)
  await within(card()!).findByRole('heading', { level: 3, name: engine }, WAIT)
  await settle()
}

beforeEach(() => {
  vi.stubGlobal('EventSource', FakeSource)
})

afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  window.sessionStorage.clear()
  window.localStorage.clear()
})

describe('/voice/telemetry opens on the address', () => {
  it('?s=&range=7d&metric=cost opens with that session, range and metric', async () => {
    await mount('/voice/telemetry?s=vs_1&range=7d&metric=cost')
    await loaded(/GPT-Live/)
    const range = screen.getByRole('radiogroup', { name: 'Range' })
    expect(within(range).getByRole('radio', { name: '7 days' }).getAttribute('aria-checked')).toBe('true')
    expect(within(range).getByRole('radio', { name: '30 days' }).getAttribute('aria-checked')).toBe('false')
    const figure = screen.getByRole('radiogroup', { name: 'Day figure' })
    expect(within(figure).getByRole('radio', { name: 'Cost' }).getAttribute('aria-checked')).toBe('true')
    expect(within(figure).getByRole('radio', { name: 'Minutes' }).getAttribute('aria-checked')).toBe('false')
    expect(screen.getByTestId('vtel-days-total').textContent).toContain('7 days')
    expect(pageRow('vs_1').getAttribute('aria-pressed')).toBe('true')
    expect(pageRow('vs_2').getAttribute('aria-pressed')).toBe('false')
    // The picked session's detail is the one read.
    expect(calls.some((u) => u.includes('/v1/voice/telemetry/sessions/vs_1'))).toBe(true)
    expect(bar()).toBe('/voice/telemetry?s=vs_1&range=7d&metric=cost')
  })

  it('?s=&open= keeps both keys once the reads land and opens that turn, again after a remount', async () => {
    const path = '/voice/telemetry?s=vs_1&open=2'
    await mount(path)
    await loaded(/GPT-Live/)
    expect(bar()).toBe(path)
    expect(document.getElementById('vdg-turn-2')?.textContent).toContain('Second turn of vs_1')
    expect(document.getElementById('vdg-turn-1')).toBeNull()

    cleanup()
    const mod = await import('../App')
    render(<mod.App />)
    await loaded(/GPT-Live/)
    expect(bar()).toBe(path)
    expect(document.getElementById('vdg-turn-2')?.textContent).toContain('Second turn of vs_1')
  })
})

describe('presses on /voice/telemetry write the address', () => {
  it('a session press in the page list is one push that clears open', async () => {
    await mount('/voice/telemetry?s=vs_2&open=1')
    await loaded(/Own speech/)
    const before = window.history.length
    fireEvent.click(pageRow('vs_1'))
    await waitFor(() => expect(query().get('s')).toBe('vs_1'))
    expect(query().get('open')).toBeNull()
    expect(window.history).toHaveLength(before + 1)
    await within(card()!).findByRole('heading', { level: 3, name: /GPT-Live/ }, WAIT)
    expect(pageRow('vs_1').getAttribute('aria-pressed')).toBe('true')
  })

  it('a session press in the trace list is one push that clears open', async () => {
    await mount('/voice/telemetry?open=1')
    await loaded(/Own speech/)
    const before = window.history.length
    fireEvent.click(traceRow('vs_1'))
    await waitFor(() => expect(query().get('s')).toBe('vs_1'))
    expect(query().get('open')).toBeNull()
    expect(window.history).toHaveLength(before + 1)
    await within(card()!).findByRole('heading', { level: 3, name: /GPT-Live/ }, WAIT)
  })

  it('a turn, range or metric press is written in place', async () => {
    await mount('/voice/telemetry?s=vs_2')
    await loaded(/Own speech/)
    const before = window.history.length

    fireEvent.click(turnButton(2))
    await waitFor(() => expect(query().get('open')).toBe('2'))
    expect(document.getElementById('vdg-turn-2')?.textContent).toContain('Second turn of vs_2')
    fireEvent.click(turnButton(2))
    await waitFor(() => expect(query().get('open')).toBeNull())

    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Day figure' })).getByRole('radio', { name: 'Utterances' }))
    await waitFor(() => expect(query().get('metric')).toBe('utterances'))

    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Range' })).getByRole('radio', { name: '90 days' }))
    await waitFor(() => expect(query().get('range')).toBe('90d'))
    await waitFor(() => expect(screen.getByTestId('vtel-days-total').textContent).toContain('90 days'), WAIT)

    expect(window.history).toHaveLength(before)
    expect(query().get('s')).toBe('vs_2')
  })
})

/** Every link notice drawn, App's and the page's (`LinkNotice`: a `warn-text` status). */
const notices = (): string[] => [...document.querySelectorAll('p.warn-text[role="status"]')].map((p) => p.textContent ?? '')
const checked = (group: string, name: string): string | null => within(screen.getByRole('radiogroup', { name: group })).getByRole('radio', { name }).getAttribute('aria-checked')
const openTurns = (): number => card()!.querySelectorAll('.vdg-trow-detail').length

describe('a value in the link the page will not take', () => {
  it.each([
    ['an unknown range', '?s=vs_1&range=1y', 'Ignored range=1y', '?s=vs_1', /GPT-Live/],
    ['an unknown metric', '?s=vs_1&metric=bogus', 'Ignored metric=bogus', '?s=vs_1', /GPT-Live/],
    ['a session that is not there', '?s=vs_gone&range=90d', 'Session in this link not found.', '?range=90d', /Own speech/],
    ['a session that is not there, with its turn', '?s=vs_gone&open=1', 'Session in this link not found.', '', /Own speech/],
    ['a turn past the last', '?s=vs_1&open=99', 'Turn in this link not found.', '?s=vs_1', /GPT-Live/],
    ['a turn that is not a number', '?s=vs_1&open=abc', 'Ignored open=abc', '?s=vs_1', /GPT-Live/],
    ['a turn of zero', '?s=vs_1&open=0', 'Ignored open=0', '?s=vs_1', /GPT-Live/],
    ['a turn with no session named', '?open=2', 'Turn in this link not found.', '', /Own speech/],
    ['several at once', '?s=vs_gone&open=x&range=1y&metric=bogus', 'Ignored open=x, range=1y, metric=bogus, s=vs_gone', '', /Own speech/],
    ['an unknown key beside a bad value', '?bogus=1&range=1y', 'Ignored bogus=1, range=1y', '', /Own speech/],
  ])('%s: the default, one notice, a clean bar and no Back step', async (_what, search, notice, clean, engine) => {
    await mount(`/voice/telemetry${search}`)
    const before = window.history.length
    await loaded(engine)
    await waitFor(() => expect(notices()).toEqual([notice]))
    expect(bar()).toBe(`/voice/telemetry${clean}`)
    expect(window.history).toHaveLength(before)
    expect(checked('Range', clean.includes('90d') ? '90 days' : '30 days')).toBe('true')
    expect(checked('Day figure', 'Minutes')).toBe('true')
    expect(pageRow(clean.includes('vs_1') ? 'vs_1' : 'vs_2').getAttribute('aria-pressed')).toBe('true')
    expect(openTurns()).toBe(0)
  })

  it('good values draw no notice', async () => {
    await mount('/voice/telemetry?s=vs_1&open=2&range=30d&metric=p90')
    await loaded(/GPT-Live/)
    expect(notices()).toEqual([])
    expect(openTurns()).toBe(1)
  })

  it('the notice goes on dismissing it, and on opening another session', async () => {
    await mount('/voice/telemetry?range=1y')
    await loaded(/Own speech/)
    expect(notices()).toEqual(['Ignored range=1y'])
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    expect(notices()).toEqual([])

    cleanup()
    await mount('/voice/telemetry?metric=bogus')
    await loaded(/Own speech/)
    expect(notices()).toEqual(['Ignored metric=bogus'])
    fireEvent.click(pageRow('vs_1'))
    await waitFor(() => expect(query().get('s')).toBe('vs_1'))
    expect(notices()).toEqual([])
  })
})

describe('the turn belongs to the session the address names', () => {
  it('a session with no trace keeps its place, and its turn is not opened on another session', async () => {
    await mount('/voice/telemetry?s=vs_3&open=2')
    await loaded(/Own speech/)
    expect(openTurns()).toBe(0)
    expect(notices()).toEqual(['Turn in this link not found.'])
    expect(bar()).toBe('/voice/telemetry?s=vs_3')
    expect(pageRow('vs_3').getAttribute('aria-pressed')).toBe('true')
  })

  it('a turn press names the session it opens, so the link reopens that turn', async () => {
    await mount('/voice/telemetry')
    await loaded(/Own speech/)
    const before = window.history.length
    fireEvent.click(turnButton(2))
    await waitFor(() => expect(bar()).toBe('/voice/telemetry?s=vs_2&open=2'))
    await settle()
    expect(document.getElementById('vdg-turn-2')?.textContent).toContain('Second turn of vs_2')
    expect(window.history).toHaveLength(before)
    expect(notices()).toEqual([])
  })

  it('a picked session a narrower range does not hold leaves the bar, with no word of a link', async () => {
    await mount('/voice/telemetry?s=vs_3')
    await loaded(/Own speech/)
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Range' })).getByRole('radio', { name: '7 days' }))
    await waitFor(() => expect(bar()).toBe('/voice/telemetry?range=7d'), WAIT)
    await settle()
    expect(notices()).toEqual([])
    expect(pageRow('vs_2').getAttribute('aria-pressed')).toBe('true')
  })
})
