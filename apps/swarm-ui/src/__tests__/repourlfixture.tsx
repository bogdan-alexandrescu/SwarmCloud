// The real App on a Config › Repositories address, for the issue 526 rows
// 13-24 tests (urlstate.config.repositories*.test.tsx): the router
// (fromAddress, canonical, popstate, the RouteParamsProvider) reads and
// writes the page's keys. Stubbed fetch only; placeholders only.

import { render, screen } from '@testing-library/react'
import { vi } from 'vitest'

import { liveIndex, repo, serve, sha, visible, type Handler } from './repofixture'
import { withoutWorkspace } from '../workspaceAddress'

const { ErrorBoundary } = await import('../ErrorBoundary')

export const ID = 'repo_0a1b2c3d4e5f6071'
const DETAIL = { repository: repo({ repo_id: ID }), index_runs: [], used_by: [] }
const FRESH = { index_sha: sha('a1b2c3d'), head_sha: sha('a1b2c3d'), behind_by: 0, stale: false, freshness: { state: 'current' } }

export const GRAPH = {
  ...FRESH,
  cluster: 'module',
  modules: [
    { id: 'src/api/orders.py', modules: 1, symbols: 30, tests: 0, hot_spot_changes: 25, test_reach: 0.5, languages: ['python'] },
    { id: 'src/core/orders.py', modules: 1, symbols: 14, tests: 0, hot_spot_changes: 23, test_reach: 0.78, languages: ['python'] },
    { id: 'src/core/money.py', modules: 1, symbols: 6, tests: 0, hot_spot_changes: 2, test_reach: 0.9, languages: ['python'] },
    { id: 'workers/invoices.py', modules: 1, symbols: 9, tests: 0, hot_spot_changes: null, test_reach: null, languages: ['python'] },
  ],
  edges: [
    { from: 'src/api/orders.py', to: 'src/core/orders.py', weight: 12, kinds: { call: 12 }, max_confidence: 0.95 },
    { from: 'workers/invoices.py', to: 'src/core/orders.py', weight: 3, kinds: { call: 3 }, max_confidence: 0.6 },
    { from: 'src/core/orders.py', to: 'src/core/money.py', weight: 5, kinds: { call: 5 }, max_confidence: 0.95 },
  ],
  counts: { files: 2014, symbols: 31240, edges: 148900 },
  truncated: [],
}

export const TOTAL = 'src/core/orders.py#OrderService.total'
export const SYMBOLS = [
  { id: TOTAL, kind: 'method', path: 'src/core/orders.py', start_line: 88, end_line: 131, language: 'python' },
  { id: 'src/core/orders.py#OrderService._apply_tax', kind: 'method', path: 'src/core/orders.py', start_line: 133, end_line: 150, language: 'python' },
]

/** Every request the page made, as `METHOD path?query`, with its body. */
export type Call = { method: string; url: string; body: unknown }

/** The tenant, the repository, its index and graph, symbol search, call graph, tests, impact and selection. */
export function api(extra: Handler = () => null): Call[] {
  return serve((m, url, body) => {
    const own = extra(m, url, body)
    if (own !== null) return own
    if (url.includes('/v1/tenants/mine')) return { status: 200, body: [] }
    if (url.includes('/v1/tenants/me')) {
      return {
        status: 200,
        body: {
          tenant: { tenant_id: 'eng', kind: 'group', display_name: 'eng@example.com' },
          principal: { email: 'ana.b@example.com', domain: 'example.com', groups: [], is_admin: false },
          environment: 'dev',
          environment_declared: true,
        },
      }
    }
    const u = new URL(url, 'https://x')
    if (m === 'GET' && u.pathname === `/v1/repositories/${ID}`) return { status: 200, body: DETAIL }
    if (m === 'GET' && u.pathname === `/v1/repositories/${ID}/index`) return { status: 200, body: liveIndex(ID) }
    if (m === 'GET' && u.pathname === `/v1/repositories/${ID}/graph`) return { status: 200, body: GRAPH }
    if (m === 'GET' && u.pathname === `/v1/repositories/${ID}/symbols`) {
      if (u.searchParams.get('q') !== null) return { status: 200, body: { ...FRESH, q: u.searchParams.get('q'), symbols: SYMBOLS, more: false } }
      return { status: 200, body: { ...FRESH, symbol: SYMBOLS[0], tests: [] } }
    }
    if (m === 'GET' && u.pathname === '/v1/repositories') return { status: 200, body: { repositories: [] } }
    return null
  })
}

/** Stub `matchMedia`, which jsdom does not have: never a phone. */
function media(): void {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  }))
}

/** The whole console on `path`. */
export async function mountApp(path: string) {
  media()
  vi.stubEnv('VITE_LIVE', '1')
  vi.resetModules()
  const mod = await import('../App')
  window.history.replaceState(null, '', path)
  return render(
    <ErrorBoundary>
      <mod.App />
    </ErrorBoundary>,
  )
}

/** The bar without `workspace=` (issue 521): these files are about the page's own keys. */
export const bar = () => window.location.pathname + withoutWorkspace(window.location.search)
/** One key of the bar's query. */
export const barKey = (k: string) => new URLSearchParams(window.location.search).get(k)
/** Every link notice drawn: 'Ignored x=y' or '<Thing> in this link not found.' */
export const notices = () =>
  screen.queryAllByRole('status').map((n) => visible(n)).filter((t) => t.startsWith('Ignored') || t.endsWith('not found.'))
/** A navigation the router hears, as a pasted link or Forward would be. */
export const navigate = (path: string) => {
  window.history.pushState(null, '', path)
  window.dispatchEvent(new PopStateEvent('popstate'))
}
