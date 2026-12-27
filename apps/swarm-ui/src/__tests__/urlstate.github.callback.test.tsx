// THE GITHUB CALLBACK'S QUERY IS CAPTURED BY APP (issue 526 row 30).
//
// WHAT EACH CASE HOLDS:
//   * a callback page that mounts AFTER App's normalise effect took the query
//     out of the bar (behind a takeover, after a suspension) still finishes
//     the sign-in: App read `code` and `state` as it first rendered and hands
//     them over, and the exchange is posted once with them;
//   * the bar never shows them again, and neither value is drawn;
//   * what App holds is handed over once: a second mount on the same page
//     load posts nothing more and shows the one answer;
//   * App holds nothing for any other path (`githubCallbackFrom` is null), so
//     a `code` on another page's address is never taken.
//
// BREAK IT: read the query in the screen's effect again, or let App keep the
// values after handing them over -- the matching case fails.
//
// The fake code and state are built at runtime: nothing added to this
// repository may look like a credential (CLAUDE.md, "Lanes").

import { useEffect, useState, type ComponentProps } from 'react'
import { configure, render, screen } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { serve } from './repofixture'

vi.setConfig({ testTimeout: 90_000 })
beforeAll(() => {
  configure({ asyncUtilTimeout: 30_000 })
  return () => {
    configure({ asyncUtilTimeout: 2000 })
  }
})

afterEach(() => {
  vi.unstubAllEnvs()
  vi.doUnmock('../GitHubConnect')
  window.history.replaceState(null, '', '/')
})

const CALLBACK = '/onboarding/github/callback'
const rand = () => globalThis.crypto.randomUUID().slice(0, 8)
const fakeCode = () => ['cb', 'code', rand()].join('-')
const fakeState = () => ['cb', 'state', rand(), rand()].join('-')

const CONNECTION = {
  connection_id: 'github:eng:abc',
  forge: 'github',
  method: 'app_user',
  forge_login: 'octo-dev',
  forge_user_id: 42,
  token_id: 'tok_u',
  secret_name: `swarm-tenant-eng-git-u-${'0'.repeat(16)}`,
  state: 'active',
  failure: null,
  access_expires_at: new Date(Date.now() + 8 * 3600_000).toISOString(),
  refresh_expires_at: null,
  refreshed_at: null,
  refreshing: false,
  created_at: new Date().toISOString(),
  connected_at: new Date().toISOString(),
  revoked_at: null,
}

const exchanges = (calls: { method: string; url: string }[]) =>
  calls.filter((c) => c.method === 'POST' && c.url === '/v1/onboarding/github/exchange')

/** The whole page as markup: every text node and every attribute, so a value cannot hide in a title or a data-*. */
const everything = (): string => document.documentElement.outerHTML

/**
 * App with the callback page mounted LATE: the stand-in draws nothing on its
 * first render and mounts the real page on a timer, after App's effects (the
 * normalise among them) have run -- what a fault takeover or a suspension
 * does. `mounts` counts how many times the real page was mounted; `remount`
 * draws it a second time.
 */
async function mountLate(path: string) {
  vi.stubEnv('VITE_LIVE', '1')
  vi.resetModules()
  window.history.replaceState(null, '', path)
  const seen: { atMount: string[] } = { atMount: [] }
  let again: () => void = () => {}
  vi.doMock('../GitHubConnect', async (importOriginal) => {
    const real = await importOriginal<typeof import('../GitHubConnect')>()
    function Late(props: ComponentProps<typeof real.GitHubCallbackScreen>) {
      const [n, setN] = useState(0)
      again = () => setN((x) => x + 1)
      useEffect(() => {
        const t = setTimeout(() => {
          seen.atMount.push(window.location.search)
          setN(1)
        }, 20)
        return () => clearTimeout(t)
      }, [])
      return n === 0 ? null : <real.GitHubCallbackScreen key={n} {...props} />
    }
    return { ...real, GitHubCallbackScreen: Late }
  })
  const { App } = await import('../App')
  render(<App />)
  return { seen, remount: () => again() }
}

describe('row 30: the callback finishes when its page mounts late', () => {
  it('posts the code and state App captured, though the bar was already scrubbed', async () => {
    const code = fakeCode()
    const state = fakeState()
    const calls = serve((m, url) => {
      if (m === 'POST' && url === '/v1/onboarding/github/exchange') return { status: 200, body: { connection: CONNECTION } }
      return null
    })
    const { seen, remount } = await mountLate(`${CALLBACK}?code=${code}&state=${state}`)
    // MUTATION: read the query off location.search in the screen's effect -> "Nothing to finish here".
    expect(await screen.findByText('Connected as @octo-dev')).toBeTruthy()
    expect(screen.queryByText('Nothing to finish here')).toBeNull()
    // The page mounted after the bar lost its query: it was handed, not read.
    expect(seen.atMount).toEqual([''])
    expect(exchanges(calls)).toHaveLength(1)
    expect(exchanges(calls)[0]).toMatchObject({ body: { state, code } })
    expect(window.location.pathname).toBe(CALLBACK)
    expect(window.location.search).toBe('')
    expect(everything()).not.toContain(code)
    expect(everything()).not.toContain(state)

    // A second mount on this page load posts nothing more and shows the one answer.
    remount()
    expect(await screen.findByText('Connected as @octo-dev')).toBeTruthy()
    expect(exchanges(calls)).toHaveLength(1)
  })

  it("posts GitHub's error with the state when the page mounts late", async () => {
    const state = fakeState()
    const calls = serve((m, url) => {
      if (m === 'POST' && url === '/v1/onboarding/github/exchange') {
        return { status: 400, body: { code: 'authorisation_refused', message: 'GitHub says the authorisation was cancelled', detail: { failure_code: 'AUTHORISATION_DENIED' } } }
      }
      return null
    })
    await mountLate(`${CALLBACK}?error=access_denied&state=${state}`)
    expect(await screen.findByText(/authorisation was cancelled/)).toBeTruthy()
    expect(screen.queryByText('Nothing to finish here')).toBeNull()
    expect(exchanges(calls)).toHaveLength(1)
    expect(exchanges(calls)[0]).toMatchObject({ body: { state, error: 'access_denied' } })
    expect(everything()).not.toContain(state)
  })
})

describe('row 30: what App holds', () => {
  it('captures the callback path only, and hands the values over once', async () => {
    vi.resetModules()
    const { takeGitHubCallback } = await import('../GitHubConnect')
    const { githubCallbackFrom } = await import('../paths')
    const code = fakeCode()
    const state = fakeState()
    expect(githubCallbackFrom('/config/github', `?code=${code}&state=${state}`)).toBeNull()
    expect(githubCallbackFrom(`${CALLBACK}/`, `?code=${code}&state=${state}`)).toEqual({ code, state, error: null })
    let held: { code: string | null; state: string | null; error: string | null } | null = { code, state, error: null }
    const take = vi.fn(() => {
      const h = held
      held = null
      return h
    })
    serve(() => ({ status: 200, body: { connection: CONNECTION } }))
    const first = takeGitHubCallback(take)
    expect(first.kind).toBe('exchange')
    // The page load's one exchange: asked again, nothing more is taken.
    expect(takeGitHubCallback(take)).toBe(first)
    expect(take).toHaveBeenCalledTimes(1)
    expect(held).toBeNull()
  })
})
