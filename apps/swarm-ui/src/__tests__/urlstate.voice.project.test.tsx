/* eslint-disable testing-library/no-node-access -- the link notices are counted by their class and role, App's and the page's */
/**
 * VOICE IT'S PROJECT ON THE ADDRESS, THROUGH APP (issue 528 requirement 6,
 * epic 529), mounting the whole App over a stubbed API and faked media:
 *
 *   * Projects' Resume is an anchor whose href is /voice/talk?project=<id>,
 *     and a plain press lands there by a push (the document's link handler);
 *   * /voice/talk?project=vp_1, then Start talking, asks swarm-api to start a
 *     session on vp_1 and reads vp_1's open cards first;
 *   * when swarm-api opens another project, the bar's project is replaced by
 *     it with no new history step;
 *   * a value that is no project id leaves the bar in place, with one link notice;
 *   * nothing is handed over through sessionStorage any more.
 *
 * MUTATION: turn Resume back into a button -> the anchor case goes red; drop
 * App's `project` prop on the holder -> the start case goes red; let Talk
 * push the session's project, or not write it -> the replace case goes red.
 *
 * Stubbed fetch only; no network, no credentials. Placeholders only.
 */
// eslint-disable-next-line testing-library/no-manual-cleanup -- each case remounts App over the same history
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { installMedia } from './voice.fakes'

type Json = Record<string, unknown>

const DEFAULT = 'u-ann'
const WAIT = { timeout: 30_000 }
/** App mounts the whole console: a case needs more than the default five seconds. */
const SLOW = 180_000
const PROJECT = 'vp_1'
const OTHER = 'vp_2'
const SESSION = 'vs_' + '4'.repeat(32)

const MINE: Json[] = [{ tenant_id: DEFAULT, display_name: 'ann@example.com', kind: 'user', via: 'personal', role: { name: 'admin', source: 'personal' } }]
const ME: Json = {
  tenant: { tenant_id: DEFAULT, kind: 'user', display_name: 'Your workspace' },
  principal: { email: 'ann@example.com', domain: 'example.com', groups: [], is_admin: true },
  environment: 'dev',
  environment_declared: true,
}

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

function urlOf(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input
  return input instanceof URL ? input.href : input.url
}

interface Call {
  method: string
  path: string
  body: Json | null
}

/** An EventSource that never speaks: the session's stream is not what these cases read. */
class QuietEventSource extends EventTarget {
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSED = 2
  readyState = 1
  onerror: ((e: Event) => void) | null = null
  onopen: ((e: Event) => void) | null = null
  constructor(readonly url: string) {
    super()
  }
  close(): void {
    this.readyState = 2
  }
}

/** swarm-api as these cases need it; a start answers with `opened` as the session's project. */
function api(opened: string): Call[] {
  const calls: Call[] = []
  globalThis.fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = urlOf(input)
    const method = init?.method ?? 'GET'
    const path = new URL(url, 'http://localhost').pathname
    calls.push({ method, path, body: typeof init?.body === 'string' ? (JSON.parse(init.body) as Json) : null })
    if (url.includes('/v1/tenants/mine')) return Promise.resolve(json(200, MINE))
    if (url.includes('/v1/tenants/me')) return Promise.resolve(json(200, ME))
    if (path === '/v1/voice/settings') return Promise.resolve(json(200, { settings: { engine: 'gpt-live', debug: false } }))
    if (path === '/v1/voice/projects') {
      return Promise.resolve(json(200, { projects: [{ project_id: PROJECT, title: 'Bakery website', updated_at: '2026-12-01T10:00:00Z' }] }))
    }
    if (path === `/v1/voice/projects/${PROJECT}/cards`) return Promise.resolve(json(200, { cards: [] }))
    if (path === '/v1/voice/sessions' && method === 'POST') {
      return Promise.resolve(json(200, { session_id: SESSION, project_id: opened, answer_sdp: 'v=0 fake-answer' }))
    }
    return Promise.resolve(json(503, { detail: 'Unavailable' }))
  })
  return calls
}

async function mount(path: string, opened = PROJECT): Promise<Call[]> {
  vi.stubEnv('VITE_LIVE', '1')
  await vi.dynamicImportSettled()
  vi.resetModules()
  const calls = api(opened)
  const mod = await import('../App')
  window.history.pushState(null, '', path)
  render(<mod.App />)
  return calls
}

/** The bar's path and query, without the workspace key the console adds for the open workspace. */
function bar(): string {
  const q = new URLSearchParams(window.location.search)
  q.delete('workspace')
  const rest = q.toString()
  return window.location.pathname + (rest === '' ? '' : `?${rest}`)
}

/** An href as the bar would show it: without the workspace key. */
function bare(href: string | null): string {
  const u = new URL(href ?? '', 'http://localhost')
  u.searchParams.delete('workspace')
  const rest = u.searchParams.toString()
  return u.pathname + (rest === '' ? '' : `?${rest}`)
}

async function settle(ms = 60) {
  await act(async () => {
    await new Promise((r) => setTimeout(r, ms))
  })
}

let setItem: ReturnType<typeof vi.spyOn>

beforeEach(() => {
  installMedia({ audioContext: true })
  vi.stubGlobal('EventSource', QuietEventSource)
  setItem = vi.spyOn(Storage.prototype, 'setItem')
})

afterEach(() => {
  cleanup()
  setItem.mockRestore()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  window.sessionStorage.clear()
  window.localStorage.clear()
})

/** No storage write ever carried a project id: the hand-off is the address alone. */
function noHandOff(): void {
  const carried = setItem.mock.calls.filter(([, value]) => String(value).includes(PROJECT) || String(value).includes(OTHER))
  expect(carried).toEqual([])
}

describe("Projects' Resume", () => {
  it('is an anchor to /voice/talk?project=<id>, and a plain press lands there by a push', async () => {
    await mount('/voice/projects')
    // By its text, not its role: a role query over the whole console is too slow to poll.
    const resume = await screen.findByText('Resume', { selector: 'a' }, WAIT)
    expect(resume.tagName).toBe('A')
    expect(bare(resume.getAttribute('href'))).toBe(`/voice/talk?project=${PROJECT}`)
    await settle()
    const before = window.history.length
    fireEvent.click(resume)
    await waitFor(() => expect(bar()).toBe(`/voice/talk?project=${PROJECT}`), WAIT)
    expect(window.history).toHaveLength(before + 1)
    expect(await screen.findByText('Start talking', { selector: 'button' }, WAIT)).toBeTruthy()
    noHandOff()
  }, SLOW)
})

describe('Talk on /voice/talk?project=', () => {
  const starts = (calls: Call[]) => calls.filter((c) => c.method === 'POST' && c.path === '/v1/voice/sessions')

  it("starts the session on the address's project and reads its cards first", async () => {
    const calls = await mount(`/voice/talk?project=${PROJECT}`)
    fireEvent.click(await screen.findByText('Start talking', { selector: 'button' }, WAIT))
    await waitFor(() => expect(starts(calls)).toHaveLength(1), WAIT)
    expect(starts(calls)[0]?.body?.project_id).toBe(PROJECT)
    expect(calls.some((c) => c.path === `/v1/voice/projects/${PROJECT}/cards`)).toBe(true)
    await settle()
    expect(bar()).toBe(`/voice/talk?project=${PROJECT}`)
    noHandOff()
  }, SLOW)

  it("replaces the bar's project with the one swarm-api opened, with no new history step", async () => {
    const calls = await mount(`/voice/talk?project=${PROJECT}`, OTHER)
    const startButton = await screen.findByText('Start talking', { selector: 'button' }, WAIT)
    await settle()
    const before = window.history.length
    fireEvent.click(startButton)
    await waitFor(() => expect(starts(calls)).toHaveLength(1), WAIT)
    await waitFor(() => expect(bar()).toBe(`/voice/talk?project=${OTHER}`), WAIT)
    expect(window.history).toHaveLength(before)
    noHandOff()
  }, SLOW)

  it('starts a new project from a bare /voice/talk, and drops a project that is not one', async () => {
    const calls = await mount('/voice/talk?project=nope', OTHER)
    fireEvent.click(await screen.findByText('Start talking', { selector: 'button' }, WAIT))
    await waitFor(() => expect(starts(calls)).toHaveLength(1), WAIT)
    expect(starts(calls)[0]?.body).not.toHaveProperty('project_id')
    await waitFor(() => expect(bar()).toBe(`/voice/talk?project=${OTHER}`), WAIT)
  }, SLOW)

  it('says once that a project value is no project id, and drops it from the bar in place', async () => {
    await mount('/voice/talk?project=nope')
    const before = window.history.length
    await screen.findByText('Start talking', { selector: 'button' }, WAIT)
    await waitFor(() => expect(bar()).toBe('/voice/talk'), WAIT)
    await settle()
    const notices = [...document.querySelectorAll('p.warn-text[role="status"]')].map((p) => p.textContent)
    expect(notices).toEqual(['Ignored project=nope'])
    expect(window.history).toHaveLength(before)
  }, SLOW)

  it('draws no notice for a project id', async () => {
    await mount(`/voice/talk?project=${PROJECT}`)
    await screen.findByText('Start talking', { selector: 'button' }, WAIT)
    await settle()
    expect(document.querySelectorAll('p.warn-text[role="status"]')).toHaveLength(0)
    expect(bar()).toBe(`/voice/talk?project=${PROJECT}`)
  }, SLOW)
})
