// LLM PROVIDERS' ADDRESS SAYS WHAT IT DID WITH A LINK.
//
//   * LLM providers carries `account` and nothing else: a `?view=timeline`
//     (Plans' path, or the legacy `#capacity/accounts`) is dropped with
//     'Ignored view=timeline', the bar keeping only `?account=`;
//   * a `?account=` naming no plan draws Plans, no sheet, and one notice
//     'Plan in this link not found.';
//   * an owned plan card's title and Manage are links to that plan's sheet:
//     a plain click opens it through the route (one Back step), a click with
//     a modifier is the browser's (a new tab), never the route's;
//   * a sub-page segment that is not one (`/capacity/llm-providers/nonsense`)
//     opens Plans with one 'Page in this link not found.' and the bar
//     rewritten to /capacity/llm-providers/plans.
//
// BREAK IT: keep `view` in the registry's llm-providers entry -- no Ignored
// notice. Drop the notice from Plans -- an unknown plan says nothing. Leave
// Manage a button -- no href. Read any segment as Plans in fromAddress -- the
// bad segment says nothing.
//
// Stubbed fetch for App; the screen cases read api.ts's fixtures. No network,
// no credentials.

import { act, configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { ROUTE_PARAMS } from '../routeParams'
import { withWorkspace } from '../workspaceAddress'
import { serve, visible } from './repofixture'

const { ErrorBoundary } = await import('../ErrorBoundary')

const SLOW_LOAD_WAIT = 10_000
beforeAll(() => {
  configure({ asyncUtilTimeout: SLOW_LOAD_WAIT })
  return () => {
    configure({ asyncUtilTimeout: 2000 })
  }
})

afterEach(() => {
  vi.unstubAllEnvs()
  localStorage.clear()
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})

function me() {
  return {
    tenant: { tenant_id: 'eng', kind: 'group', display_name: 'eng@example.com' },
    principal: { email: 'ana.b@example.com', domain: 'example.com', groups: [], is_admin: true },
    environment: 'dev',
    environment_declared: true,
  }
}

/** The modules the test worker is still evaluating (route.badlinks.test.tsx `importsInFlight`). */
function importsInFlight(): string[] {
  const worker = (globalThis as { __vitest_worker__?: { moduleCache?: Map<string, { promise?: unknown; evaluated?: boolean }> } }).__vitest_worker__
  if (worker?.moduleCache === undefined) throw new Error('importsInFlight: no vitest worker module cache to read')
  return [...worker.moduleCache.entries()].filter(([, m]) => m.promise !== undefined && m.evaluated !== true).map(([id]) => id)
}

/** A fresh module graph once the previous case's has settled (route.badlinks.test.tsx `freshAppGraph`). */
async function freshGraph(): Promise<void> {
  await vi.dynamicImportSettled()
  expect(importsInFlight(), 'a module import from the previous case is still in flight at vi.resetModules()').toEqual([])
  vi.resetModules()
}

async function mountApp(path: string, holdMe?: Promise<void>) {
  serve((_m, url) => {
    if (url.includes('/v1/tenants/mine')) return { status: 200, body: [] }
    if (url.includes('/v1/tenants/me')) return { status: 200, body: me() }
    return null
  })
  if (holdMe !== undefined) {
    // The same stub, with /v1/tenants/me answered only once `holdMe` resolves.
    const stub = globalThis.fetch
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).includes('/v1/tenants/me')) await holdMe
      return stub(input, init)
    }) as unknown as typeof fetch
  }
  vi.stubEnv('VITE_LIVE', '1')
  await freshGraph()
  window.history.replaceState(null, '', path)
  const mod = await import('../App')
  render(
    <ErrorBoundary>
      <mod.App />
    </ErrorBoundary>,
  )
}

function notices(): string[] {
  return Array.from(document.querySelectorAll('[role="status"]'))
    .map((el) => visible(el))
    .filter((t) => /^Ignored |in this link not found\.$/.test(t))
}

const bar = () => window.location.pathname + window.location.search

// THE ADDRESS ONCE IT HAS SETTLED. App names the workspace in hand on a scoped
// page (`&workspace=eng`, issue 521) once /v1/tenants/me answers, some tens of
// milliseconds after the route's own rewrite. Expecting the bar without it
// passed only while `waitFor` happened to sample inside that window, and on a
// loaded runner it sampled after and timed out at ten seconds. So each case
// waits for the whole settled bar: the route's keys exactly, then the
// workspace, as the last pair.
const settled = (landed: string) => withWorkspace(landed, me().tenant.tenant_id)

describe('the settled bar is reached in two steps', () => {
  // The cause, shown rather than argued: with /v1/tenants/me held back, the
  // route's rewrite lands the bar WITHOUT the workspace; releasing the answer
  // adds `workspace=eng`. A bare `expect(bar()).toBe(landed)` can therefore
  // only pass while it samples between the two, a window as wide as the
  // tenants/me round trip.
  it('rewrites first, names the workspace when /v1/tenants/me answers', async () => {
    let release: () => void = () => {}
    const held = new Promise<void>((resolve) => {
      release = resolve
    })
    const landed = '/capacity/llm-providers/plans?account=a'
    await mountApp('/capacity/llm-providers/plans?account=a&view=timeline', held)
    await waitFor(() => expect(bar()).toBe(landed))
    expect(bar()).not.toBe(settled(landed))
    release()
    await waitFor(() => expect(bar()).toBe(settled(landed)))
  })

  // The old form of the nonsense?account=a case, run against the same hold:
  // once /v1/tenants/me has answered, `expect(bar()).toBe(landed)` can never
  // pass again, so on a runner where the answer beat the first sample it
  // timed out. A short timeout here only keeps the demonstration quick.
  it('the bare bar of the nonsense?account=a case never matches once the answer is in', async () => {
    let release: () => void = () => {}
    const held = new Promise<void>((resolve) => {
      release = resolve
    })
    const landed = '/capacity/llm-providers/plans?account=a'
    await mountApp('/capacity/llm-providers/nonsense?account=a', held)
    await waitFor(() => expect(bar()).toBe(landed))
    release()
    await waitFor(() => expect(bar()).toBe(settled(landed)))
    await expect(waitFor(() => expect(bar()).toBe(landed), { timeout: 300 })).rejects.toThrow()
  })
})

describe('LLM providers carries account and no view', () => {
  it('the registry\'s entry has account alone', () => {
    expect(Object.keys(ROUTE_PARAMS['capacity/llm-providers'].params)).toEqual(['account'])
  })

  const CASES: Array<[string, string]> = [
    ['/capacity/llm-providers/plans?view=timeline', '/capacity/llm-providers/plans'],
    ['/capacity/llm-providers/plans?account=a&view=timeline', '/capacity/llm-providers/plans?account=a'],
    ['/#capacity/accounts?account=a&view=timeline', '/capacity/llm-providers/plans?account=a'],
  ]
  it.each(CASES)('%s says Ignored view=timeline and keeps only ?account=', async (path, landed) => {
    await mountApp(path)
    await waitFor(() => expect(notices()).toEqual(['Ignored view=timeline']))
    await waitFor(() => expect(bar()).toBe(settled(landed)))
  })
})

describe('a sub-page segment that is not one', () => {
  const CASES: Array<[string, string]> = [
    ['/capacity/llm-providers/nonsense', '/capacity/llm-providers/plans'],
    ['/capacity/llm-providers/plans/extra', '/capacity/llm-providers/plans'],
    ['/#capacity/llm-providers/nonsense', '/capacity/llm-providers/plans'],
    ['/capacity/llm-providers/nonsense?account=a', '/capacity/llm-providers/plans?account=a'],
  ]
  it.each(CASES)('%s opens Plans with one Page notice', async (path, landed) => {
    await mountApp(path)
    await waitFor(() => expect(notices()).toEqual(['Page in this link not found.']))
    await waitFor(() => expect(bar()).toBe(settled(landed)))
    await screen.findByRole('heading', { level: 1, name: 'LLM Providers' })
  })

  it('with an ignored key too, keeps one notice: the not-found one', async () => {
    await mountApp('/capacity/llm-providers/nonsense?bogus=1')
    await waitFor(() => expect(notices()).toEqual(['Page in this link not found.']))
    await waitFor(() => expect(bar()).toBe(settled('/capacity/llm-providers/plans')))
  })

  const PLAIN = ['/capacity/llm-providers', '/capacity/llm-providers/plans', '/capacity/llm-providers/api-keys', '/capacity/accounts', '/#capacity/accounts']
  it.each(PLAIN)('%s carries no notice', async (path) => {
    await mountApp(path)
    await screen.findByRole('heading', { level: 1, name: 'LLM Providers' })
    await waitFor(() => expect(window.location.pathname.startsWith('/capacity/llm-providers/')).toBe(true))
    expect(notices()).toEqual([])
  })
})

/** Plans mounted under the route harness at `path`, reading api.ts's fixtures; its fake history. */
async function openPlans(path: string) {
  await freshGraph()
  const { RouteHarness, fakeHistory } = await import('./routeharness')
  const { LlmProvidersScreen } = await import('../LlmProviders')
  const h = fakeHistory(path)
  render(
    <RouteHarness path={path} history={h}>
      <LlmProvidersScreen sub="plans" />
    </RouteHarness>,
  )
  await screen.findByRole('region', { name: 'Plans' })
  return h
}

describe('a ?account= naming no plan', () => {
  it('draws Plans, no sheet, and one Plan notice', async () => {
    await openPlans('/capacity/llm-providers/plans?account=nobody')
    await screen.findAllByRole('article')
    await waitFor(() => expect(notices()).toEqual(['Plan in this link not found.']))
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('a plan that is there opens its sheet with no notice', async () => {
    await openPlans('/capacity/llm-providers/plans?account=u-owner%3Afull-six')
    await screen.findByRole('dialog', { name: 'full-six' })
    expect(notices()).toEqual([])
  })

  it('no ?account= and Add plan draw no notice', async () => {
    await openPlans('/capacity/llm-providers/plans')
    await screen.findAllByRole('article')
    expect(notices()).toEqual([])
    fireEvent.click(screen.getAllByRole('button', { name: 'Add plan' })[0]!)
    await screen.findByRole('dialog')
    expect(notices()).toEqual([])
  })
})

describe('an owned plan card is a link to its sheet', () => {
  const HREF = '/capacity/llm-providers/plans?account=u-owner%3Aprimary'

  it('its title and Manage control are anchors to the plan\'s sheet', async () => {
    await openPlans('/capacity/llm-providers/plans')
    const c = await screen.findByRole('article', { name: 'primary' })
    const manage = within(c).getByRole('link', { name: 'Manage primary' })
    expect(manage.getAttribute('href')).toBe(HREF)
    expect(manage.className).toContain('c-btn')
    const hrefs = within(c).getAllByRole('link').map((a) => a.getAttribute('href'))
    expect(hrefs.filter((h) => h === HREF)).toHaveLength(2)
    // A plan lent here is its owner's to manage: no link into its sheet.
    const lent = screen.getAllByRole('article').filter((a) => !a.getAttribute('data-plan')!.startsWith('u-owner:'))
    expect(lent.length).toBeGreaterThan(0)
    for (const l of lent) expect(within(l).queryAllByRole('link').filter((a) => (a.getAttribute('href') ?? '').includes('account='))).toEqual([])
  })

  it('a plain click opens the sheet through the route, one Back step that Back undoes', async () => {
    const h = await openPlans('/capacity/llm-providers/plans')
    const c = await screen.findByRole('article', { name: 'primary' })
    const notPrevented = fireEvent.click(within(c).getByRole('link', { name: 'Manage primary' }))
    expect(notPrevented).toBe(false)
    await screen.findByRole('dialog', { name: 'primary' })
    expect(h.entries).toEqual(['/capacity/llm-providers/plans', HREF])
    expect(h.index).toBe(1)
    act(() => h.back())
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('a plain click on the title does the same', async () => {
    const h = await openPlans('/capacity/llm-providers/plans')
    const c = await screen.findByRole('article', { name: 'primary' })
    const title = within(c).getAllByRole('link').find((a) => a.getAttribute('href') === HREF && a.textContent !== 'Manage')!
    expect(fireEvent.click(title)).toBe(false)
    await screen.findByRole('dialog', { name: 'primary' })
    expect(h.entries).toEqual(['/capacity/llm-providers/plans', HREF])
  })

  it.each([
    ['meta', { metaKey: true }],
    ['ctrl', { ctrlKey: true }],
    ['shift', { shiftKey: true }],
    ['middle button', { button: 1 }],
  ])('a %s click is left to the browser: the route is not written', async (_name, init) => {
    const h = await openPlans('/capacity/llm-providers/plans')
    const c = await screen.findByRole('article', { name: 'primary' })
    const manage = within(c).getByRole('link', { name: 'Manage primary' })
    // The browser opens the href in a new tab; jsdom would try to navigate, so the default is stopped after the page had its say.
    let prevented: boolean | null = null
    const after = (e: Event) => {
      prevented = e.defaultPrevented
      e.preventDefault()
    }
    window.addEventListener('click', after)
    try {
      fireEvent.click(manage, init)
    } finally {
      window.removeEventListener('click', after)
    }
    expect(prevented).toBe(false)
    await new Promise((r) => setTimeout(r, 50))
    expect(h.entries).toEqual(['/capacity/llm-providers/plans'])
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})
