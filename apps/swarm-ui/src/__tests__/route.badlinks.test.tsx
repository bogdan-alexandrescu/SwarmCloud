// BAD LINKS OPEN A PAGE, NOT THE ERROR BOUNDARY (issue 520, epic 529).
//
// WHAT EACH CASE HOLDS, mounting the whole App at the address:
//   * a malformed percent escape in an id segment (`/workflows/%E0`) opens the
//     list that id would have opened, with one notice '<Thing> in this link
//     not found.' -- where a bare decodeURIComponent threw inside
//     `useState(fromLocation)` and drew "The interface crashed";
//   * a query key the route does not carry is dropped from the bar WITH one
//     notice 'Ignored x=y', not silently;
//   * a legacy `#<section>/<bogus>` opens the section's first tab with one
//     notice;
//   * the notice goes on the next navigation and on dismissing it;
//   * `onView(view, { push: true })` adds one Back step that Back undoes, and
//     `onView(view)` adds none;
//   * the sign-in and one-time link keys (the setup callback's `code` and
//     `state`, a secrets link's `t`) never reach the bar, storage or a notice.
//
// Stubbed fetch only; no network, no credentials. Holders is replaced by a
// probe screen that shows the route's view and writes it through App's
// onView, the way any screen holding `useRouteParam` does.

import { act, configure, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useContext, type Context } from 'react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import type { RouteParamsValue } from '../routeParam'
import { serve, visible } from './repofixture'
import { withWorkspace, withoutWorkspace } from '../workspaceAddress'

// The context App provides, set after each fresh import of App's module graph.
// The factory itself imports nothing: an `await import` inside it, run while
// App's graph was still loading, could wait on a module that waited on it.
const probe = vi.hoisted(() => ({ ctx: null as Context<RouteParamsValue | null> | null }))

vi.mock('../Holders', () => ({
  HoldersScreen: function HoldersScreen() {
    const ctx = useContext(probe.ctx!)
    return (
      <div>
        <p data-testid="probe-view">{`view=${ctx?.view ?? 'none'}`}</p>
        <button type="button" onClick={() => ctx?.onView('pool=pushed', { push: true })}>push view</button>
        <button type="button" onClick={() => ctx?.onView('pool=replaced', { push: false })}>replace view</button>
      </div>
    )
  },
}))

const { ErrorBoundary } = await import('../ErrorBoundary')

type Json = Record<string, unknown>

function me(): Json {
  return {
    tenant: { tenant_id: 'eng', kind: 'group', display_name: 'eng@example.com' },
    principal: { email: 'ana.b@example.com', domain: 'example.com', groups: [], is_admin: true },
    environment: 'dev',
    environment_declared: true,
  }
}

/** A fake one-time value, built at runtime: never a literal. */
function fake(prefix: string): string {
  const bytes = new Uint8Array(12)
  crypto.getRandomValues(bytes)
  return prefix + Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

/**
 * The modules the test worker is still evaluating: what vitest's own
 * `vi.dynamicImportSettled()` waits on (a cache entry with a promise and not
 * yet evaluated). Read off the worker's module cache, as that call does.
 */
function importsInFlight(): string[] {
  const worker = (globalThis as { __vitest_worker__?: { moduleCache?: Map<string, { promise?: unknown; evaluated?: boolean }> } }).__vitest_worker__
  if (worker?.moduleCache === undefined) throw new Error('importsInFlight: no vitest worker module cache to read')
  return [...worker.moduleCache.entries()].filter(([, m]) => m.promise !== undefined && m.evaluated !== true).map(([id]) => id)
}

// THE PREVIOUS CASE'S SCREEN CHUNK SETTLES BEFORE THE GRAPH IS RESET. Each case
// ends once its notice shows, which sits ABOVE the screen's Suspense, so the
// screen's lazy chunk (`lazy(() => import('./Runs'))` and the rest) is usually
// still importing when the next case starts. `vi.resetModules()` does not drop
// that import: it clears every cache entry IN PLACE (promise, exports, imports,
// importers), and the old import goes on writing fresh promises into the same
// entries while the next case's `import('../App')` does too. Both graphs walk
// the same import cycles (api.ts > stepviews > dag > wfreview > workflowlist
// and back; AgentDetail with ArtifactViewer and the rest) in from different
// modules, and vite-node's cycle check sees only ITS OWN chain's callstack, so
// each chain awaited a module the other was evaluating and the App import
// never resolved: 'Test timed out in 30000ms' with no render at all. Which
// case it hit was timing: the train hit /runs/%E0 (after the Workflows chunk)
// and /qa-runs/%E0 (after the Approvals chunk); locally it hit
// /automate/schedules/%E0, /config/repositories/%E0 and the dismiss case
// (after the Runs chunk). Waiting for the old graph to finish, then asserting
// nothing is in flight, removes the race; no wait or limit is raised for it.
async function freshAppGraph(): Promise<void> {
  await vi.dynamicImportSettled()
  expect(importsInFlight(), 'a module import from the previous case is still in flight at vi.resetModules()').toEqual([])
  vi.resetModules()
}

async function mountApp(
  path: string,
  extra: (m: string, url: string) => { status: number; body: unknown } | null = () => null,
  holdMe?: Promise<void>,
) {
  const calls = serve((m, url) => {
    if (url.includes('/v1/tenants/mine')) return { status: 200, body: [] }
    if (url.includes('/v1/tenants/me')) return { status: 200, body: me() }
    return extra(m, url)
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
  await freshAppGraph()
  const mod = await import('../App')
  probe.ctx = (await import('../routeParam')).RouteParamsContext
  window.history.replaceState(null, '', path)
  const { unmount } = render(
    <ErrorBoundary>
      <mod.App />
    </ErrorBoundary>,
  )
  mounted.unmount = unmount
  return calls
}

/** The last mount's unmount, for a case that mounts twice. */
const mounted: { unmount: () => void } = { unmount: () => {} }

const bar = () => window.location.pathname + window.location.search

// THE ADDRESS ONCE IT HAS SETTLED (as capacity.urlstate.llm.test.tsx). App names
// the workspace in hand on a scoped page (`&workspace=eng`, issue 521) once
// /v1/tenants/me answers, some tens of milliseconds after the route's own
// rewrite. Comparing the bar to the value without it right after the notice
// shows passed only while the check sampled inside that window; on the
// 2026-12-26 merge train it sampled after, and read
// '/capacity/holders?pool=x&workspace=eng'. So a case on a scoped page waits
// for the whole settled bar: the route's keys exactly, then the workspace, as
// the last pair.
const settled = (landed: string) => withWorkspace(landed, (me().tenant as { tenant_id: string }).tenant_id)

const crashed = () => /The interface crashed/.test(visible(document.body))

function notices(): string[] {
  return Array.from(document.querySelectorAll('[role="status"]'))
    .map((el) => visible(el))
    .filter((t) => /^Ignored |in this link not found\.$/.test(t))
}

// EVERY CASE LOADS THE WHOLE APP AFRESH (`freshAppGraph` then `import('../App')`,
// which api.ts and fetch.ts need): about 0.4-0.9s on an idle machine, more on a
// merge train's busy runner, so waits here are 10s, as config.nav.test.tsx's
// Admin refusal cases' are. The /runs/%E0 and /qa-runs/%E0 timeouts of
// 2026-12-06 were NOT this: the App import deadlocked (see `freshAppGraph`).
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

describe('a malformed escape in an id segment opens the list with one notice', () => {
  const CASES: Array<[string, string, string]> = [
    ['/agents/live/%E0', 'Agent in this link not found.', '/agents'],
    ['/workflows/%E0', 'Workflow in this link not found.', '/workflows'],
    ['/runs/%E0', 'Run in this link not found.', '/runs'],
    ['/automate/schedules/%E0', 'Schedule in this link not found.', '/automate/schedules'],
    ['/automate/approvals/%E0', 'Approval in this link not found.', '/automate/approvals'],
    ['/qa-runs/%E0', 'QA run in this link not found.', '/config/repositories'],
    ['/config/repositories/%E0', 'Repository in this link not found.', '/config/repositories'],
    ['/#work/%E0', 'Agent in this link not found.', '/agents'],
  ]
  it.each(CASES)('%s', async (path, words, landed) => {
    await mountApp(path)
    await waitFor(() => expect(notices()).toEqual([words]))
    expect(crashed()).toBe(false)
    expect(window.location.pathname.startsWith(landed)).toBe(true)
    expect(window.location.href).not.toContain('%E0')
  })
})

describe('a case resets the App graph only once the previous graph has settled', () => {
  // The 2026-12-06 train's pair, back to back in one case: the Runs screen's
  // lazy chunk is still importing when /runs/%E0's notice shows, and the next
  // App import, raced against it, deadlocked. Settled first, it resolves.
  it('/runs/%E0 then /qa-runs/%E0: nothing in flight at the reset, and each shows its one notice', async () => {
    await mountApp('/runs/%E0')
    await waitFor(() => expect(notices()).toEqual(['Run in this link not found.']))
    mounted.unmount()
    await mountApp('/qa-runs/%E0')
    await waitFor(() => expect(notices()).toEqual(['QA run in this link not found.']))
    expect(window.location.pathname).toBe('/config/repositories')
    await freshAppGraph()
    expect(importsInFlight()).toEqual([])
  })
})

describe('the settled bar is reached in two steps', () => {
  // The cause, shown rather than argued: with /v1/tenants/me held back, the
  // route's rewrite drops bogus=1 and lands the bar WITHOUT the workspace;
  // releasing the answer adds `workspace=eng` as the last pair. A bare
  // `expect(bar()).toBe('/capacity/holders?pool=x')` can therefore only pass
  // while it samples between the two, and never once the answer is in.
  it('/capacity/holders?pool=x&bogus=1 rewrites first, names the workspace when /v1/tenants/me answers', async () => {
    let release: () => void = () => {}
    const held = new Promise<void>((resolve) => {
      release = resolve
    })
    const landed = '/capacity/holders?pool=x'
    await mountApp('/capacity/holders?pool=x&bogus=1', undefined, held)
    await waitFor(() => expect(notices()).toEqual(['Ignored bogus=1']))
    await waitFor(() => expect(bar()).toBe(landed))
    expect(bar()).not.toBe(settled(landed))
    release()
    await waitFor(() => expect(bar()).toBe(settled(landed)))
    // A short timeout only keeps the demonstration quick: the bare bar is gone for good.
    await expect(waitFor(() => expect(bar()).toBe(landed), { timeout: 300 })).rejects.toThrow()
    expect(crashed()).toBe(false)
  })
})

describe('a key the route does not carry', () => {
  it('/capacity/holders?pool=%E0, a malformed escape in a registered key, opens the page with no crash and no second notice', async () => {
    await mountApp('/capacity/holders?pool=%E0')
    await waitFor(() => expect(window.location.pathname).toBe('/capacity/holders'))
    expect(crashed()).toBe(false)
    expect(notices()).toEqual([])
    expect(window.location.href).not.toContain('%E0')
  })

  it('/capacity/holders?pool=x&bogus=1 keeps pool=x in the bar and says Ignored bogus=1', async () => {
    await mountApp('/capacity/holders?pool=x&bogus=1')
    await waitFor(() => expect(notices()).toEqual(['Ignored bogus=1']))
    await waitFor(() => expect(bar()).toBe(settled('/capacity/holders?pool=x')))
    expect(crashed()).toBe(false)
    expect(await screen.findByText('view=pool=x')).toBeTruthy()
  })

  it('/capacity/runtimes?bogus=1, a tab that registers no key, says Ignored bogus=1 too', async () => {
    await mountApp('/capacity/runtimes?bogus=1')
    await waitFor(() => expect(notices()).toEqual(['Ignored bogus=1']))
    await waitFor(() => expect(bar()).toBe(settled('/capacity/runtimes')))
    expect(crashed()).toBe(false)
  })

  it('a route carrying every key it was given shows no notice', async () => {
    await mountApp('/capacity/holders?pool=x&tenant=eng')
    await screen.findByText('view=pool=x&tenant=eng')
    expect(notices()).toEqual([])
  })
})

describe('a legacy #<section>/<bogus>', () => {
  it('#capacity/nonsense opens Capacity\'s first tab with one notice', async () => {
    await mountApp('/#capacity/nonsense')
    await waitFor(() => expect(notices()).toEqual(['Page in this link not found.']))
    expect(window.location.pathname).toBe('/capacity/pools')
    expect(crashed()).toBe(false)
  })
})

describe('the notice\'s life', () => {
  it('goes on the next navigation (a link click, then Back)', async () => {
    await mountApp('/workflows/%E0')
    await waitFor(() => expect(notices()).toEqual(['Workflow in this link not found.']))
    const a = document.createElement('a')
    a.setAttribute('href', '/runs')
    a.textContent = 'to runs'
    document.body.appendChild(a)
    fireEvent.click(a)
    a.remove()
    await waitFor(() => expect(window.location.pathname).toBe('/runs'))
    expect(notices()).toEqual([])
    // Back to the bar the bad link was rewritten to: popstate reads it afresh, with no notice.
    await act(async () => {
      window.history.back()
      await new Promise((r) => setTimeout(r, 50))
    })
    await waitFor(() => expect(window.location.pathname).toBe('/workflows'))
    expect(notices()).toEqual([])
  })

  it('goes when it is dismissed', async () => {
    await mountApp('/runs/%E0')
    await waitFor(() => expect(notices()).toEqual(['Run in this link not found.']))
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    await waitFor(() => expect(notices()).toEqual([]))
  })
})

// The bar also names the workspace in hand once it is known (issue 521): these hold the view's own keys.
describe('onView', () => {
  it('with push adds one history entry, and Back restores the previous view', async () => {
    // An earlier case's Back left a forward entry, which a push would drop
    // rather than add to: one push first puts the bar at the end of history.
    window.history.pushState(null, '', '/')
    await mountApp('/capacity/holders?pool=x')
    await screen.findByText('view=pool=x')
    const before = window.history.length
    fireEvent.click(screen.getByRole('button', { name: 'push view' }))
    await screen.findByText('view=pool=pushed')
    expect(window.history).toHaveLength(before + 1)
    expect(withoutWorkspace(window.location.search)).toBe('?pool=pushed')
    await act(async () => {
      window.history.back()
      await new Promise((r) => setTimeout(r, 50))
    })
    await screen.findByText('view=pool=x')
    expect(withoutWorkspace(window.location.search)).toBe('?pool=x')
  })

  it('without push adds none', async () => {
    await mountApp('/capacity/holders?pool=x')
    await screen.findByText('view=pool=x')
    const before = window.history.length
    fireEvent.click(screen.getByRole('button', { name: 'replace view' }))
    await screen.findByText('view=pool=replaced')
    await waitFor(() => expect(withoutWorkspace(window.location.search)).toBe('?pool=replaced'))
    expect(window.history).toHaveLength(before)
  })
})

describe('sign-in and one-time link keys stay outside the helper', () => {
  const stored = () => JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage })

  it('the setup callback\'s code and state leave the bar, reach the page, and are never in storage or a notice', async () => {
    const code = fake('c')
    const state = fake('s')
    const calls = await mountApp(`/admin/setup/github-app/callback?code=${code}&state=${state}`, (m, url) =>
      m === 'POST' && url === '/v1/admin/setup/github-app/conversion' ? { status: 200, body: { id: 4242, slug: 'swarmcloud-example' } } : null,
    )
    expect(await screen.findByText('GitHub App created')).toBeTruthy()
    expect(calls.filter((c) => c.url === '/v1/admin/setup/github-app/conversion')[0]?.body).toEqual({ code, state })
    expect(window.location.pathname).toBe('/admin/setup/github-app/callback')
    expect(window.location.search).toBe('')
    expect(notices()).toEqual([])
    expect(visible(document.body)).not.toContain(code)
    expect(visible(document.body)).not.toContain(state)
    expect(stored()).not.toContain(code)
    expect(stored()).not.toContain(state)
  })

  it('a one-time secrets link\'s t is in neither the bar, storage nor a notice', async () => {
    const t = fake('t')
    await mountApp(`/config/secrets?scope=workspace&runner_key=anthropic&t=${t}`)
    await waitFor(() => expect(window.location.pathname).toBe('/config/secrets'))
    // t leaves the bar on App's first commit; the default workspace (`me` names eng) is written in later,
    // once /v1/tenants/me answers, so wait for that end state: every ordering of the two writes reaches it.
    await waitFor(() => expect(window.location.search).toBe('?scope=workspace&runner_key=anthropic&workspace=eng'))
    expect(window.location.href).not.toContain(t)
    expect(notices()).toEqual([])
    expect(stored()).not.toContain(t)
    expect(document.documentElement.outerHTML).not.toContain(t)
  })
})
