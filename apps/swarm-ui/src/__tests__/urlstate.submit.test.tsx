// WORK › SUBMIT KEEPS WHAT A LINK HANDS IT IN THE URL (issue 523, rows 17-19).
//
//   * the chooser's three choices are links (/submit/task, /submit/workflow,
//     /submit/issue) drawn as buttons: a plain click goes through `go`, a
//     modified click is the browser's (a new tab);
//   * /submit/issue?issue=<ref> fills the reference and reads its preview on
//     mount, and submits nothing until the reader presses Plan; a malformed
//     reference fills the box with the form's own validation and reads nothing;
//   * /submit/task?profile=<name>&repo=<url> preselects the runner and the
//     repository; the prompt handed over stays in module memory and is never
//     written to the route; a profile the catalogue does not serve says so once.
//
// BREAK IT: draw a choice as a <button> -- no href. Keep IssueSubmit's
// reference in local state only -- the box is empty and nothing is read. Read
// Submit's profile from the prefill only -- the route's profile is ignored.
//
// Stubbed fetch for the issue form; the task form reads api.ts's fixtures. No
// network, no credentials.

import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'

const WAIT = { timeout: 8000 }
const JSON_HEADERS = { 'content-type': 'application/json' }

afterEach(() => {
  vi.unstubAllEnvs()
  vi.restoreAllMocks()
  localStorage.clear()
  sessionStorage.clear()
})

/** Click as a browser would; true when the click was left to the browser (no preventDefault), which jsdom then does not navigate. */
function clickLeftToBrowser(el: Element, init: MouseEventInit = {}): boolean {
  let left = false
  const after = (e: Event) => {
    left = !e.defaultPrevented
    e.preventDefault()
  }
  window.addEventListener('click', after, { once: true })
  fireEvent.click(el, init)
  return left
}

describe('the chooser: three links drawn as buttons', () => {
  it('each choice is an anchor with its form path; a plain click goes, a modified one is the browser’s', async () => {
    const { SubmitChooser } = await import('../SubmitChooser')
    const go = vi.fn()
    render(<SubmitChooser go={go} />)
    const cases = [
      ['Start an agent', '/submit/task', 'work/new'],
      ['Start a workflow', '/submit/workflow', 'work/new-workflow'],
      ['Start from an issue', '/submit/issue', 'work/new-issue'],
    ] as const
    for (const [name, href, address] of cases) {
      const link = screen.getByRole('link', { name })
      expect(link.tagName).toBe('A')
      expect(link.getAttribute('href')).toBe(href)
      expect(link.className).toMatch(/c-btn/)
      go.mockClear()
      expect(clickLeftToBrowser(link), 'a plain click is not left to the browser').toBe(false)
      expect(go).toHaveBeenCalledWith(address)
      go.mockClear()
      expect(clickLeftToBrowser(link, { metaKey: true }), 'a cmd-click is the browser’s').toBe(true)
      expect(go).not.toHaveBeenCalled()
    }
  })
})

const admission = {
  units: 1, headroom: 4, basis: 'measured', blockers: [], binding: [],
  counterfactual: [], complete: true, unread: [], uncapped: [],
}
const pool = (name: string) => ({
  name, hard_limit: 10, adaptive_target: null, quota_derived_limit: null, effective_limit: 10,
  active: 2, available: 8, enabled: true, updated_at: '2026-10-02T10:00:00Z',
})
const CAPACITY = {
  pools: [pool('global'), pool('tenant:eng'), pool('resource:standard')],
  runner_profiles: {
    'claude-code': { resource_class: 'standard', backend: 'CLOUD_RUN_JOB', provider: 'anthropic', units: 1,
      pools: ['global', 'tenant:eng', 'resource:standard'], admission },
  },
  tenant_id: 'eng',
  generated_at: '2026-10-02T10:00:00Z',
}
const PREVIEW = {
  issue: {
    ref: 'example-org/infra#12', owner: 'example-org', repo: 'infra', number: 12,
    url: 'https://github.com/example-org/infra/issues/12',
    repository_url: 'https://github.com/example-org/infra',
    title: 'The list shows no cost column', body: 'See what it cost.',
    body_truncated: false, body_redacted: false, labels: [], state: 'open', comments: 0,
  },
  tenant_id: 'eng',
}

function serveIssue() {
  const calls: { method: string; url: string }[] = []
  const stub = (input: string, init?: RequestInit): Promise<Response> => {
    const url = input
    const method = init?.method ?? 'GET'
    calls.push({ method, url })
    const reply = (status: number, body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status, headers: JSON_HEADERS }))
    if (url.startsWith('/v1/capacity')) return reply(200, CAPACITY)
    if (url.startsWith('/v1/providers')) return reply(200, { tenant_id: 'eng', providers: [{ provider: 'anthropic', credential_registered: true }], generated_at: '2026-10-02T10:00:00Z' })
    if (url.startsWith('/v1/issues/preview')) return reply(200, PREVIEW)
    if (url.startsWith('/v1/runs') && method === 'POST') return reply(201, { run: { id: 'run_new' } })
    return reply(404, { code: 'not_found', message: `no stub for ${url}` })
  }
  globalThis.fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => stub(input instanceof Request ? input.url : input.toString(), init))
  return calls
}

async function mountIssue(view: string, onView = vi.fn()) {
  vi.stubEnv('VITE_LIVE', '1')
  vi.resetModules()
  const { IssueSubmitScreen } = await import('../IssueSubmit')
  const { RouteParamsProvider: Provider } = await import('../routeParam')
  render(
    <Provider value={{ routeKey: 'work/new-issue', view, onView, notice: null }}>
      <IssueSubmitScreen go={vi.fn()} />
    </Provider>,
  )
  await screen.findByRole('heading', { name: 'Submit from a GitHub issue', level: 1 }, WAIT)
  return onView
}

describe('/submit/issue?issue=: the reference is the route’s', () => {
  it('fills the box, reads the preview and submits nothing', async () => {
    const calls = serveIssue()
    await mountIssue('issue=' + encodeURIComponent('example-org/infra#12'))
    const box = await screen.findByLabelText<HTMLInputElement>('Issue reference', {}, WAIT)
    expect(box.value).toBe('example-org/infra#12')
    await waitFor(() => expect(calls.some((c) => c.url.startsWith('/v1/issues/preview'))).toBe(true), WAIT)
    const asked = calls.find((c) => c.url.startsWith('/v1/issues/preview'))!
    expect(new URL(asked.url, 'https://console.example.test').searchParams.get('issue')).toBe('example-org/infra#12')
    await screen.findByText('The list shows no cost column', {}, WAIT)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('a malformed reference fills the box with the form’s validation and reads nothing', async () => {
    const calls = serveIssue()
    await mountIssue('issue=not-a-ref')
    const box = await screen.findByLabelText<HTMLInputElement>('Issue reference', {}, WAIT)
    expect(box.value).toBe('not-a-ref')
    expect(box.getAttribute('aria-invalid')).toBe('true')
    expect(calls.some((c) => c.url.startsWith('/v1/issues/preview'))).toBe(false)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('reading a typed reference pushes issue=, typing alone writes nothing', async () => {
    serveIssue()
    const onView = await mountIssue('')
    const box = await screen.findByLabelText<HTMLInputElement>('Issue reference', {}, WAIT)
    fireEvent.change(box, { target: { value: 'example-org/infra#12' } })
    expect(onView).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Read' }))
    expect(onView).toHaveBeenCalledWith('issue=' + encodeURIComponent('example-org/infra#12'), { push: true })
  })
})

describe('/submit/task?profile=&repo=: the handed runner and repository ride the route, the prompt never', () => {
  const REPO = 'https://github.com/example-org/example-web.git'
  /** The runner radios, by the profile name each one picks. */
  const runners = () => within(screen.getByRole('radiogroup', { name: 'runner' })).getAllByRole<HTMLInputElement>('radio')
  const picked = () => runners().filter((r) => r.checked).map((r) => r.value)
  const repoBox = () => screen.getByRole<HTMLInputElement>('textbox', { name: /^Repository url/ })
  const PROMPT = 'List the top-level files. Do not change anything.'

  it('preselects the route’s profile and repository and takes the prompt from memory only', async () => {
    vi.resetModules()
    const { prefillTask } = await import('../submitPrefill')
    const { SubmitScreen } = await import('../Submit')
    const { RouteParamsProvider: Provider } = await import('../routeParam')
    prefillTask({ profile: 'claude-code', prompt: PROMPT, repositoryUrl: REPO })
    const onView = vi.fn()
    const view = new URLSearchParams({ profile: 'claude-code', repo: REPO }).toString()
    render(
      <Provider value={{ routeKey: 'work/new', view, onView, notice: null }}>
        <SubmitScreen />
      </Provider>,
    )
    await waitFor(() => expect(picked()).toEqual(['claude-code']), WAIT)
    expect(repoBox().value).toBe(REPO)
    expect(screen.getByDisplayValue(PROMPT)).toBeTruthy()
    for (const [written] of onView.mock.calls as [string][]) {
      expect(written).not.toContain('prompt')
      expect(decodeURIComponent(written)).not.toContain(PROMPT)
      expect(new URLSearchParams(written).get('profile')).not.toContain(PROMPT)
    }
  })

  it('preselects from the route alone, after a reload has lost the memory', async () => {
    vi.resetModules()
    const { SubmitScreen } = await import('../Submit')
    const { RouteParamsProvider: Provider } = await import('../routeParam')
    const view = new URLSearchParams({ profile: 'claude-code', repo: REPO }).toString()
    render(
      <Provider value={{ routeKey: 'work/new', view, onView: vi.fn(), notice: null }}>
        <SubmitScreen />
      </Provider>,
    )
    await waitFor(() => expect(picked()).toEqual(['claude-code']), WAIT)
    expect(repoBox().value).toBe(REPO)
  })

  it('a profile the catalogue does not serve says so once and chooses nothing', async () => {
    vi.resetModules()
    const { SubmitScreen } = await import('../Submit')
    const { RouteParamsProvider: Provider } = await import('../routeParam')
    render(
      <Provider value={{ routeKey: 'work/new', view: 'profile=no-such-runner', onView: vi.fn(), notice: null }}>
        <SubmitScreen />
      </Provider>,
    )
    await waitFor(() => expect(runners().length).toBeGreaterThan(0), WAIT)
    expect(screen.getAllByText('Runner profile in this link not found.')).toHaveLength(1)
    expect(picked()).toEqual([])
  })
})
