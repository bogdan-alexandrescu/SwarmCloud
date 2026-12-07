// THE AGENTS ROUTE CARRIES ITS QUERY (issue 522, step 1: the route half).
//
// WHAT EACH CASE HOLDS:
//   * every key the registry gives `work/running` and the agent inspector,
//     the diff viewer and the checkpoint browser survives pathToAddress ->
//     fromAddress -> the written path, on a list and on an open agent's pane;
//   * the reads key does not move with the view (no refetch on a filter);
//   * a list TAB change is a history entry Back undoes; a state or toggle
//     change, and the list following the open agent's group, add none;
//   * `/agents/recent?state=bogus` opens Recent, says 'Ignored state=bogus'
//     and writes the bar as `/agents/recent`;
//   * `theater=1&wf=<id>` on a Browser pane survives onGroup moving the list;
//   * an opened agent's address carries the list's keys, a pane change drops
//     the pane's own keys, and a link's own query wins;
//   * a staged file's viewer is `/artifacts/staged/<key>` and round-trips;
//   * notFound('Artifact') writes the pane back without the artifact, in place,
//     with one notice.
//
// The list and the inspector are replaced by probes that show the route's
// view and call App's onList, onGroup and notFound, the way the screens do.
// Stubbed fetch only; no network, no credentials.

import { act, render, screen, waitFor } from '@testing-library/react'
import { useContext } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { serve } from './repofixture'
import { withoutWorkspace } from '../workspaceAddress'

const probe = vi.hoisted(() => ({
  onList: null as null | ((list: unknown) => void),
  onGroup: null as null | ((tab: string) => void),
  notFound: null as null | ((thing: 'File' | 'Artifact') => void),
  staged: null as string | null,
  theater: null as boolean | null,
  splitView: null as string | null,
  splitRouteKey: null as string | null,
}))

vi.mock('../Agents', async () => {
  const { useContext: use } = await import('react')
  const { HostedAgent } = await import('../work/hostedAgent')
  const { RouteParamsContext } = await import('../routeParam')
  return {
    AgentsScreen: (props: { onList: (list: unknown) => void }) => {
      probe.onList = props.onList
      const ctx = use(RouteParamsContext)
      return (
        <div>
          <p data-testid="list-view">{`view=${ctx?.view ?? 'none'}`}</p>
          {use(HostedAgent)?.view ?? null}
        </div>
      )
    },
  }
})

vi.mock('../AgentSplit', async () => {
  const { useContext: use } = await import('react')
  const { RouteParamsContext } = await import('../routeParam')
  const { AgentRouteContext } = await import('../agentRoute')
  return {
    AgentSplit: (props: { theater: boolean; onGroup: (tab: string) => void }) => {
      const ctx = use(RouteParamsContext)
      const agent = use(AgentRouteContext)
      probe.onGroup = props.onGroup
      probe.theater = props.theater
      probe.splitView = ctx?.view ?? null
      probe.splitRouteKey = ctx?.routeKey ?? null
      probe.notFound = agent?.notFound ?? null
      probe.staged = agent?.staged ?? null
      return <p data-testid="split">split</p>
    },
  }
})

const { App, fromAddress, readsKey, routePathWith } = await import('../App')
const { pathToAddress } = await import('../paths')
const { ROUTE_PARAMS, SHARED_PARAMS, REGISTRY, defineRegistry, routeKeys } = await import('../routeParams')
const { LIST_KEYS, AgentRouteContext } = await import('../agentRoute')

function me(): Record<string, unknown> {
  return {
    tenant: { tenant_id: 'eng', kind: 'group', display_name: 'eng@example.com' },
    principal: { email: 'ana.b@example.com', domain: 'example.com', groups: [], is_admin: true },
    environment: 'dev',
    environment_declared: true,
  }
}

const ID = 'task_0a1b2c3d4e5f'

/** One value for every registered key: a page key, then each shared prefix's keys. */
function everyKey(): Array<[string, string]> {
  const pairs: Array<[string, string]> = []
  const values: Record<string, string> = {
    theater: '1',
    side: 'timeline',
    sort: 'spent',
    'diff.view': 'split',
  }
  for (const k of routeKeys('work/running')) pairs.push([k, values[k] ?? `v-${k}`])
  for (const [p, params] of Object.entries(SHARED_PARAMS)) {
    for (const k of Object.keys(params)) pairs.push([`${p}.${k}`, values[`${p}.${k}`] ?? `v-${p}-${k}`])
  }
  return pairs
}

/** A path through the router and back out: what App's pathFor writes the bar as. */
function roundTrip(path: string): string {
  const at = path.indexOf('?')
  const p = pathToAddress(at === -1 ? path : path.slice(0, at), at === -1 ? '' : path.slice(at + 1))
  expect(p).not.toBeNull()
  const r = fromAddress(p!.address)
  const list = p!.list ?? (p!.agentTab !== null ? { tab: p!.agentTab, state: null } : null)
  return routePathWith(r.taskId !== null ? { ...r, list } : r, r.taskId !== null ? list : (r.list ?? null))
}

async function mountApp(path: string) {
  serve((_m, url) => {
    if (url.includes('/v1/tenants/mine')) return { status: 200, body: [] }
    if (url.includes('/v1/tenants/me')) return { status: 200, body: me() }
    if (url.includes('/v1/')) return { status: 200, body: { tasks: [], next_page_token: null } }
    return null
  })
  window.history.replaceState(null, '', path)
  const push = vi.spyOn(window.history, 'pushState')
  const replace = vi.spyOn(window.history, 'replaceState')
  render(<App />)
  await screen.findByTestId('list-view', {}, { timeout: 10_000 })
  push.mockClear()
  replace.mockClear()
  return { push, replace }
}

/** A click on an in-app link, as a reader makes it: App's document handler routes it. */
function follow(href: string): void {
  const a = document.createElement('a')
  a.setAttribute('href', href)
  document.body.appendChild(a)
  act(() => {
    a.click()
  })
  a.remove()
}

/** The bar, without the workspace key App names once the tenant is known (issue 521). */
function bar(): string {
  return window.location.pathname + withoutWorkspace(window.location.search)
}

afterEach(() => {
  vi.restoreAllMocks()
  localStorage.clear()
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
  probe.onList = null
  probe.onGroup = null
  probe.notFound = null
})

describe('the registry', () => {
  it('registers the Agents route keys in order, and the inspector, diff and checkpoint keys', () => {
    expect(Object.keys(ROUTE_PARAMS['work/running'].params)).toEqual([
      'theater', 'wf', 'side', 'replay', 'at', 'profile', 'q', 'owner', 'sort', 'only', 'needs', 'mode', 'offset',
    ])
    expect(REGISTRY.isOpen('work/running')).toBe(true)
    expect(Object.keys(SHARED_PARAMS.agent)).toEqual(['stream', 'attempt', 'q', 'from'])
    expect(Object.keys(SHARED_PARAMS.diff)).toEqual(['view', 'filter', 'find'])
    expect(Object.keys(SHARED_PARAMS.ckpt)).toEqual(['open', 'file'])
    // `t` is the one-time link's key: never the replay position.
    expect(routeKeys('work/running')).not.toContain('t')
    for (const params of Object.values(SHARED_PARAMS)) expect(Object.keys(params)).not.toContain('t')
  })

  it('refuses nothing it registered', () => {
    expect(() => defineRegistry({ routes: ROUTE_PARAMS, shared: SHARED_PARAMS })).not.toThrow()
    const query = new URLSearchParams(everyKey()).toString()
    expect(REGISTRY.splitQuery('work/running', query)).toEqual({ kept: query, ignored: [] })
    for (const [k] of everyKey()) expect(REGISTRY.spec('work/running', k), k).not.toBeNull()
  })

  it('LIST_KEYS are the list\'s own registered keys', () => {
    expect([...LIST_KEYS]).toEqual(['profile', 'q', 'owner', 'sort', 'only', 'needs'])
    for (const k of LIST_KEYS) expect(routeKeys('work/running')).toContain(k)
  })
})

describe('every registered key round-trips', () => {
  const query = () => new URLSearchParams(everyKey()).toString()

  it('on a list: /agents/<tab>', () => {
    for (const path of [`/agents/live?${query()}`, `/agents/recent?state=failed&group=wf&${query()}`]) {
      expect(roundTrip(path)).toBe(path)
    }
  })

  it('on an open agent\'s pane: /agents/<tab>/<id>/<pane>', () => {
    for (const pane of ['logs', 'changes', 'artifacts', 'checkpoints', 'browser']) {
      const path = `/agents/live/${ID}/${pane}?${query()}`
      expect(roundTrip(path)).toBe(path)
    }
    const recent = `/agents/recent/${ID}/logs?state=failed&${query()}`
    expect(roundTrip(recent)).toBe(recent)
  })

  it('a filter changes no reads key', () => {
    const list = fromAddress('work/running/live')
    expect(readsKey({ ...list, view: 'q=abc&sort=spent' })).toBe(readsKey({ ...list, view: null }))
    const agent = fromAddress(`work/task/${ID}/logs`)
    expect(readsKey({ ...agent, view: 'agent.stream=stderr&agent.q=x' })).toBe(readsKey(agent))
  })
})

describe('a staged file\'s viewer', () => {
  it('/agents/<tab>/<id>/artifacts/staged/<key> parses to a route written back as the same path', () => {
    const key = 'out/report one.md'
    const path = `/agents/live/${ID}/artifacts/staged/${encodeURIComponent(key)}`
    const p = pathToAddress(path)
    const r = fromAddress(p!.address)
    expect(r.taskPane).toBe('artifacts')
    expect(r.staged).toBe(key)
    expect(r.artifact ?? null).toBeNull()
    expect(roundTrip(path)).toBe(path)
    expect(readsKey(r)).toBe(readsKey({ ...r, staged: null }))
  })
})

describe('mounted in App', () => {
  it('a list tab change pushes once, and Back restores Live', async () => {
    const { push } = await mountApp('/agents/live')
    act(() => probe.onList!({ tab: 'waiting', state: null }))
    await waitFor(() => expect(bar()).toBe('/agents/waiting'))
    expect(push).toHaveBeenCalledTimes(1)
    act(() => {
      window.history.back()
    })
    await waitFor(() => expect(bar()).toBe('/agents/live'))
  })

  it('a state or toggle change only replaces', async () => {
    const { push, replace } = await mountApp('/agents/recent')
    act(() => probe.onList!({ tab: 'recent', state: 'failed' }))
    await waitFor(() => expect(bar()).toBe('/agents/recent?state=failed'))
    act(() => probe.onList!({ tab: 'recent', state: 'failed', grouped: true }))
    await waitFor(() => expect(bar()).toBe('/agents/recent?state=failed&group=wf'))
    expect(push).not.toHaveBeenCalled()
    expect(replace).toHaveBeenCalled()
  })

  it('/agents/recent?state=bogus opens Recent with one notice and the bar /agents/recent', async () => {
    const r = fromAddress(pathToAddress('/agents/recent', 'state=bogus')!.address)
    expect(r.list).toEqual({ tab: 'recent', state: null })
    expect(r.notice).toEqual({ kind: 'ignored', pairs: [['state', 'bogus']] })
    await mountApp('/agents/recent?state=bogus')
    await waitFor(() => expect(bar()).toBe('/agents/recent'))
    expect(screen.getByText('Ignored state=bogus')).toBeTruthy()
  })

  it('the list keys ride in the list\'s view', async () => {
    await mountApp('/agents/live?q=abc&sort=spent')
    expect(screen.getByTestId('list-view').textContent).toBe('view=q=abc&sort=spent')
    expect(bar()).toBe('/agents/live?q=abc&sort=spent')
  })

  it('theater=1&wf=<id> on the Browser pane survive onGroup moving the list, and the split reads theater from the view', async () => {
    window.history.replaceState(null, '', `/agents/live/${ID}/browser?theater=1&wf=w`)
    serve((_m, url) => {
      if (url.includes('/v1/tenants/mine')) return { status: 200, body: [] }
      if (url.includes('/v1/tenants/me')) return { status: 200, body: me() }
      return null
    })
    const push = vi.spyOn(window.history, 'pushState')
    render(<App />)
    await waitFor(() => expect(probe.onGroup).not.toBeNull())
    expect(probe.theater).toBe(true)
    expect(probe.splitRouteKey).toBe('work/running')
    expect(probe.splitView).toBe('theater=1&wf=w')
    act(() => probe.onGroup!('waiting'))
    await waitFor(() => expect(bar()).toBe(`/agents/waiting/${ID}/browser?theater=1&wf=w`))
    expect(push).not.toHaveBeenCalled()
    expect(probe.theater).toBe(true)
  })

  it('an opened agent carries the list keys; a pane change drops the pane keys; a link\'s own query wins', async () => {
    await mountApp('/agents/live?q=abc&owner=me')
    follow(`/agents/live/${ID}/logs`)
    await waitFor(() => expect(bar()).toBe(`/agents/live/${ID}/logs?q=abc&owner=me`))
    follow(`/agents/live/${ID}/logs?q=abc&owner=me&agent.stream=stderr`)
    await waitFor(() => expect(bar()).toBe(`/agents/live/${ID}/logs?q=abc&owner=me&agent.stream=stderr`))
    // The same pane, a link naming nothing: the pane's keys stay.
    follow(`/agents/live/${ID}/logs`)
    await waitFor(() => expect(bar()).toBe(`/agents/live/${ID}/logs?q=abc&owner=me&agent.stream=stderr`))
    follow(`/agents/live/${ID}/changes`)
    await waitFor(() => expect(bar()).toBe(`/agents/live/${ID}/changes?q=abc&owner=me`))
    follow(`/agents/live/${ID}/changes?q=zzz`)
    await waitFor(() => expect(bar()).toBe(`/agents/live/${ID}/changes?q=zzz`))
    // Closing to the list keeps the list's keys.
    follow('/agents/live')
    await waitFor(() => expect(bar()).toBe('/agents/live?q=zzz'))
  })

  it('the split hears its staged key, and notFound writes the pane back in place with one notice', async () => {
    window.history.replaceState(null, '', `/agents/live/${ID}/artifacts/staged/${encodeURIComponent('a/b.txt')}`)
    serve((_m, url) => {
      if (url.includes('/v1/tenants/mine')) return { status: 200, body: [] }
      if (url.includes('/v1/tenants/me')) return { status: 200, body: me() }
      return null
    })
    render(<App />)
    await waitFor(() => expect(probe.notFound).not.toBeNull())
    expect(probe.staged).toBe('a/b.txt')
    expect(bar()).toBe(`/agents/live/${ID}/artifacts/staged/${encodeURIComponent('a/b.txt')}`)
    const push = vi.spyOn(window.history, 'pushState')
    act(() => probe.notFound!('Artifact'))
    await waitFor(() => expect(bar()).toBe(`/agents/live/${ID}/artifacts`))
    expect(push).not.toHaveBeenCalled()
    expect(screen.getByText('Artifact in this link not found.')).toBeTruthy()
    expect(probe.staged).toBeNull()
  })
})

// The context is exported for the inspector's panes; its default is no route.
describe('AgentRouteContext', () => {
  it('reads null outside App', () => {
    let seen: unknown = 'unset'
    function Peek() {
      seen = useContext(AgentRouteContext)
      return null
    }
    render(<Peek />)
    expect(seen).toBeNull()
  })
})
