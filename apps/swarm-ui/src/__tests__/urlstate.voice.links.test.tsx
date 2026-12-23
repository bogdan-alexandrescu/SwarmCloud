/* eslint-disable testing-library/no-node-access -- an anchor's href is read off the element */
/**
 * VOICE IT'S NAVIGATIONS ARE LINKS (issue 528 requirements 7 and 8, epic
 * 529): each is an anchor with a real href, so a cmd/ctrl/shift/middle press
 * is the browser's (a new tab) and a plain press navigates in the app.
 *
 *   * Talk's turn Trace: /voice/telemetry?s=<session>&open=<n>; a plain press
 *     goes through the session's navigate;
 *   * Settings' Traces: /voice/telemetry; inside App a plain press is the
 *     document's link handler, a push;
 *   * the floating Open Voice it: /voice/talk, through the shell's go;
 *   * the Navigate card's Open: its page (`offerPath`); a plain press posts
 *     the accept once and then navigates, a refused accept says so and stays,
 *     a press with metaKey posts nothing.
 *
 * Every metaKey press is asserted not prevented (the browser keeps it) and
 * not navigated in place.
 *
 * MUTATION: turn any of them back into a button -> its anchor case goes red;
 * prevent a metaKey press, or post the accept on it -> the metaKey cases go
 * red; navigate before the accept answers -> the refusal case goes red.
 *
 * Stubbed fetch only; no network, no credentials. Placeholders only.
 */
// eslint-disable-next-line testing-library/no-manual-cleanup -- the App case remounts over the same history
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { installMedia } from './voice.fakes'

type Json = Record<string, unknown>

const WAIT = { timeout: 30_000 }
/** App mounts the whole console: a case needs more than the default five seconds. */
const SLOW = 90_000
const DEFAULT = 'u-ann'
const SESSION = 'vs_' + '4'.repeat(32)
const PROJECT = 'vp_0001'

const MINE: Json[] = [{ tenant_id: DEFAULT, display_name: 'ann@example.com', kind: 'user', via: 'personal', role: { name: 'admin', source: 'personal' } }]
const ME: Json = {
  tenant: { tenant_id: DEFAULT, kind: 'user', display_name: 'Your workspace' },
  principal: { email: 'ann@example.com', domain: 'example.com', groups: [], is_admin: true },
  environment: 'dev',
  environment_declared: true,
}

const CATALOGUE = {
  engines: [
    { name: 'own', label: 'Own speech', uses_machine: true },
    { name: 'gpt-live', label: 'GPT-Live', uses_machine: false },
  ],
  machines: [{ name: 'g2-standard-4', vcpu: 4, memory_gb: 16, gpu: 'nvidia-l4', gpus: 1, usd_per_hour: 0.71, price_read_at: '2026-11-05', price_source: 'figure' }],
  stt_models: [{ name: 'qwen3-asr-0.6b', hf: 'Qwen/Qwen3-ASR-0.6B', revision: 'r', files: [], disk_gb: 2 }],
  tts_models: [{ name: 'kokoro-82m', hf: 'hexgrad/Kokoro-82M', revision: 'r', files: [], voices: ['af_heart'], default_voice: 'af_heart' }],
  conversation_models: [{ name: 'claude-haiku-5-5', label: 'Claude Haiku 5.5 (fastest)', model: 'claude-haiku-5-5', provider: 'anthropic' }],
  planner_models: [{ name: 'fable', label: 'Fable class (planning)', model: 'claude-fable-5-2' }],
  idle: [{ name: '5m', seconds: 300 }],
  zones: [{ name: 'us-central1-a', machine: true }],
  defaults: {},
  read_at: '2026-11-05',
}

const SETTINGS = {
  settings: {
    engine: 'gpt-live', machine: 'g2-standard-4', stt_model: 'qwen3-asr-0.6b', tts_model: 'kokoro-82m', tts_voice: 'af_heart',
    conversation_model: 'claude-haiku-5-5', planner_model: 'fable', idle: '5m', zone: 'us-central1-a', debug: true,
  },
  version: 3,
  updated_by: 'ann@example.com',
  updated_at: '2026-11-04T22:10:00Z',
  applied: null,
  pending: [],
  zones: ['us-central1-a'],
}

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

function urlOf(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input
  return input instanceof URL ? input.href : input.url
}

interface Call {
  method: string
  path: string
}

/** swarm-api as these cases need it; `accept` answers a Navigate card's accept. */
function api(accept: () => Promise<Response> = async () => json(200, { ok: true })): Call[] {
  const calls: Call[] = []
  globalThis.fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = urlOf(input)
    const method = init?.method ?? 'GET'
    const path = new URL(url, 'http://localhost').pathname
    calls.push({ method, path })
    if (url.includes('/v1/tenants/mine')) return Promise.resolve(json(200, MINE))
    if (url.includes('/v1/tenants/me')) return Promise.resolve(json(200, ME))
    if (path === '/v1/voice/settings/catalogue') return Promise.resolve(json(200, CATALOGUE))
    if (path === '/v1/voice/settings') return Promise.resolve(json(200, SETTINGS))
    if (path === '/v1/voice/sessions' && method === 'POST') {
      return Promise.resolve(json(200, { session_id: SESSION, project_id: PROJECT, answer_sdp: 'v=0 fake-answer' }))
    }
    if (path.endsWith('/accept') && method === 'POST') return accept()
    return Promise.resolve(json(503, { detail: 'Unavailable' }))
  }) as unknown as typeof fetch
  return calls
}

/** An EventSource the test drives. */
class FakeEventSource extends EventTarget {
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSED = 2
  static all: FakeEventSource[] = []
  readyState = 1
  onerror: ((e: Event) => void) | null = null
  onopen: ((e: Event) => void) | null = null
  constructor(readonly url: string) {
    super()
    FakeEventSource.all.push(this)
  }
  close(): void {
    this.readyState = 2
  }
  frame(type: string, seq: number, data: Json): void {
    this.dispatchEvent(new MessageEvent(type, { data: JSON.stringify({ seq, type, ...data }), lastEventId: String(seq) }))
  }
}

function sessionStream(): FakeEventSource {
  const es = [...FakeEventSource.all].reverse().find((e) => e.url.includes(`/v1/voice/sessions/${SESSION}/events`))
  if (es === undefined) throw new Error("the session's stream did not open")
  return es
}

/** An href as the bar would show it: without the workspace key. */
function bare(href: string | null): string {
  const u = new URL(href ?? '', 'http://localhost')
  u.searchParams.delete('workspace')
  const rest = u.searchParams.toString()
  return u.pathname + (rest === '' ? '' : `?${rest}`)
}

/** The bar's path and query, without the workspace key. */
const bar = (): string => bare(window.location.pathname + window.location.search)

async function settle(ms = 30) {
  await act(async () => {
    await new Promise((r) => setTimeout(r, ms))
  })
}

/** The live modules, not api.ts's fixtures: USE_FIXTURES is decided at import. */
async function live<T>(load: () => Promise<T>): Promise<T> {
  vi.stubEnv('VITE_LIVE', '1')
  await vi.dynamicImportSettled()
  vi.resetModules()
  return load()
}

beforeEach(() => {
  FakeEventSource.all = []
  vi.stubGlobal('EventSource', FakeEventSource)
  installMedia({ audioContext: true })
  window.history.replaceState(null, '', '/help')
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  window.sessionStorage.clear()
  window.localStorage.clear()
})

describe("Talk's turn Trace", () => {
  it('is an anchor to the turn on Telemetry; a plain press navigates there, a metaKey press is the browser\'s', async () => {
    api()
    const { TalkPane, VoiceSessionHolder } = await live(async () => ({
      ...(await import('../voice/Talk')),
      ...(await import('../voice/session')),
    }))
    const navigate = vi.fn()
    render(
      <VoiceSessionHolder navigate={navigate} project={null}>
        <TalkPane />
      </VoiceSessionHolder>,
    )
    await settle()
    fireEvent.click(screen.getByRole('button', { name: 'Start talking' }))
    await waitFor(() => sessionStream(), WAIT)
    await act(async () => sessionStream().frame('trace.turn', 1, { n: 3, drawn: [], refused: [], none: 'answered_in_words' }))
    const line = await screen.findByRole('group', { name: 'Last planner turn' })
    expect(within(line).queryByRole('button', { name: 'Trace' })).toBeNull()
    const trace = within(line).getByRole('link', { name: 'Trace' })
    expect(bare(trace.getAttribute('href'))).toBe(`/voice/telemetry?s=${SESSION}&open=3`)

    const at = bar()
    expect(fireEvent.click(trace, { metaKey: true })).toBe(true)
    expect(navigate).not.toHaveBeenCalled()
    expect(bar()).toBe(at)

    expect(fireEvent.click(trace)).toBe(false)
    expect(navigate).toHaveBeenCalledTimes(1)
    expect(bare(navigate.mock.calls[0]?.[0] as string)).toBe(`/voice/telemetry?s=${SESSION}&open=3`)
  })
})

describe("Settings' Traces, through App", () => {
  it('is an anchor to /voice/telemetry; a plain press pushes it, a metaKey press stays', async () => {
    api()
    const mod = await live(() => import('../App'))
    window.history.pushState(null, '', '/voice/settings')
    render(<mod.App />)
    const traces = await screen.findByRole('link', { name: 'Traces' }, WAIT)
    expect(screen.queryByRole('button', { name: 'Traces' })).toBeNull()
    expect(bare(traces.getAttribute('href'))).toBe('/voice/telemetry')
    await settle(60)
    const before = window.history.length

    expect(fireEvent.click(traces, { metaKey: true })).toBe(true)
    await settle()
    expect(bar()).toBe('/voice/settings')
    expect(window.history).toHaveLength(before)

    fireEvent.click(traces)
    await waitFor(() => expect(bar()).toBe('/voice/telemetry'), WAIT)
    expect(window.history).toHaveLength(before + 1)
  }, SLOW)
})

describe('the floating Open Voice it', () => {
  it("is an anchor to /voice/talk; a plain press goes there, a metaKey press is the browser's", async () => {
    const { FloatingView } = await live(() => import('../voice/Floating'))
    const { stageFeed } = await import('../voice/Stage')
    const { MIC_START } = await import('../voice/mic')
    const held = {
      phase: 'live', problem: null, problemTip: null, lines: [], debug: false, turn: null, voice: null, micStream: null,
      voicePlaying: false, sessionId: SESSION, streamId: SESSION, projectId: PROJECT, talkMode: 'live', boot: [], speechState: null,
      fallback: null, dismissFallback: vi.fn(), tierLine: null, onPlan: false, level: null, typed: null, draft: '', setDraft: vi.fn(),
      cards: { lastSeq: 0, cards: [] }, meter: null, feed: stageFeed(), mic: MIC_START, setMuted: vi.fn(), setMode: vi.fn(), hold: vi.fn(),
      start: vi.fn(async () => undefined), end: vi.fn(async () => undefined), say: vi.fn(), quiet: vi.fn(),
      attach: vi.fn(() => () => undefined), navigate: vi.fn(),
    } as unknown as Parameters<typeof FloatingView>[0]['held']
    const go = vi.fn()
    render(<FloatingView held={held} go={go} />)
    expect(screen.queryByRole('button', { name: 'Open Voice it' })).toBeNull()
    const open = screen.getByRole('link', { name: 'Open Voice it' })
    expect(bare(open.getAttribute('href'))).toBe('/voice/talk')

    const at = bar()
    expect(fireEvent.click(open, { metaKey: true })).toBe(true)
    expect(go).not.toHaveBeenCalled()
    expect(bar()).toBe(at)

    expect(fireEvent.click(open)).toBe(false)
    expect(go).toHaveBeenCalledTimes(1)
    expect(go).toHaveBeenCalledWith('voice/talk')
  })
})

describe("the Navigate card's Open", () => {
  const offer = {
    card: {
      card_id: 'vc_nav_1',
      kind: 'navigate',
      project_id: PROJECT,
      session_id: SESSION,
      version: 1,
      state: 'proposed',
      title: 'Running agents',
      created_by: 'planner',
      references: null,
      summary: null,
      at: '2026-11-12T10:00:00Z',
      body: { destination: 'work/running', object: null, why: 'Three live, one waiting', accepted_by: null },
    },
  }
  const accepts = (calls: Call[]) => calls.filter((c) => c.method === 'POST' && c.path === `/v1/voice/sessions/${SESSION}/cards/vc_nav_1/accept`)

  async function card(accept?: () => Promise<Response>) {
    const calls = api(accept)
    const { CardList } = await live(() => import('../voice/CardList'))
    const { offerPath } = await import('../voice/cards/NavigateCard')
    const go = vi.fn()
    render(<CardList sessionId={SESSION} navigate={go} />)
    await settle()
    await act(async () => sessionStream().frame('card.upsert', 1, offer))
    const open = screen.getByRole('link', { name: 'Open' })
    expect(screen.queryByRole('button', { name: 'Open' })).toBeNull()
    expect(screen.getByRole('button', { name: 'No' })).toBeTruthy()
    return { calls, go, open, to: offerPath(offer.card.body) }
  }

  it('is an anchor to its page; a metaKey press posts nothing and stays', async () => {
    const { calls, go, open, to } = await card()
    expect(to).not.toBeNull()
    expect(open.getAttribute('href')).toBe(to)
    const at = bar()
    expect(fireEvent.click(open, { metaKey: true })).toBe(true)
    await settle()
    expect(accepts(calls)).toHaveLength(0)
    expect(go).not.toHaveBeenCalled()
    expect(bar()).toBe(at)
  })

  it('posts exactly one accept on a plain press, then navigates; a second press meanwhile does nothing', async () => {
    let answer: (r: Response) => void = () => undefined
    const { calls, go, open, to } = await card(() => new Promise<Response>((resolve) => (answer = resolve)))
    expect(fireEvent.click(open)).toBe(false)
    await settle()
    expect(open.getAttribute('aria-disabled')).toBe('true')
    expect(fireEvent.click(open)).toBe(false)
    await settle()
    expect(accepts(calls)).toHaveLength(1)
    expect(go).not.toHaveBeenCalled()
    await act(async () => answer(json(200, { ok: true })))
    await settle()
    expect(accepts(calls)).toHaveLength(1)
    expect(go).toHaveBeenCalledTimes(1)
    expect(go).toHaveBeenCalledWith(to)
  })

  it('says a refused accept in its alert and does not navigate', async () => {
    const { calls, go, open } = await card(async () => json(409, { code: 'conflict', message: 'The offer was already answered.' }))
    fireEvent.click(open)
    await settle(60)
    expect(accepts(calls)).toHaveLength(1)
    expect(screen.getByRole('alert').textContent).not.toBe('')
    expect(go).not.toHaveBeenCalled()
    // The offer stays open, and its Open is a live link again.
    expect(screen.getByRole('link', { name: 'Open' }).getAttribute('aria-disabled')).toBeNull()
  })
})
