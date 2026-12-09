/**
 * ADMIN'S URL STATE, THE ROUTES (issue 527, epic 529). Every Admin key the
 * issue names is registered with its history kind; each survives path ->
 * route -> path; a workspace page's bad tab is said once and left off the
 * bar; a key a closed Admin route does not carry is still said; a list view
 * that names neither a workspace nor a tab is the list, not a page; and the
 * Setup callback still drops GitHub's query.
 *
 * MUTATION: drop a key from ROUTE_PARAMS -> its registration row goes red;
 * drop the scope or order branch from fromAddress/canonical -> its round trip
 * loses the key; let workspacePageOf take any view -> the order-only case goes
 * red; drop the tab notice -> the bogus-tab cases go red.
 *
 * Placeholders only.
 */
import { describe, expect, it } from 'vitest'

import { canonical, fromAddress, workspacePageOf } from '../App'
import { addressToPath, pathToAddress } from '../paths'
import { ADMIN_PLUGIN_SCOPES, REGISTRY, routeKeys } from '../routeParams'
import { workspaceTabRefused } from '../workspacePaths'

describe('the Admin keys are registered with their history kind', () => {
  const CASES: Array<[string, string, 'push' | 'replace']> = [
    ['admin/limits', 'pool', 'push'],
    ['admin/limits', 'q', 'replace'],
    ['admin/people', 'workspace', 'replace'],
    ['admin/people', 'person', 'push'],
    ['admin/people', 'q', 'replace'],
    ['admin/setup', 'step', 'push'],
    ['admin/plugins', 'scope', 'replace'],
    ['admin/workspaces', 'order', 'replace'],
  ]
  it.each(CASES)('%s registers %s (%s)', (route, key, history) => {
    expect(routeKeys(route)).toContain(key)
    expect(REGISTRY.spec(route, key)?.history).toBe(history)
  })

  it('Pool limits, Platform people and Setup are closed routes carrying only their own keys', () => {
    expect(REGISTRY.isOpen('admin/limits')).toBe(false)
    expect(REGISTRY.isOpen('admin/people')).toBe(false)
    expect(REGISTRY.isOpen('admin/setup')).toBe(false)
    expect(routeKeys('admin/limits')).toEqual(['pool', 'q'])
    expect(routeKeys('admin/people')).toEqual(['workspace', 'person', 'q'])
    expect(routeKeys('admin/setup')).toEqual(['step'])
  })

  it('the enumerated keys read a bad value as their fallback', () => {
    expect(ADMIN_PLUGIN_SCOPES).toEqual(['all', 'builtin', 'platform', 'workspace'])
    const scope = REGISTRY.spec('admin/plugins', 'scope')!
    expect(scope.fallback).toBe('all')
    expect(scope.parse('platform')).toBe('platform')
    expect(scope.parse('bogus')).toBeNull()
    const order = REGISTRY.spec('admin/workspaces', 'order')!
    expect(order.fallback).toBe('behind')
    expect(order.parse('name')).toBe('name')
    expect(order.parse('bogus')).toBeNull()
  })
})

/** Path (with its search) -> route -> path, as App reads the bar and writes it back. */
function roundTrip(path: string, search: string): { path: string; route: ReturnType<typeof fromAddress> } {
  const p = pathToAddress(path, search)
  expect(p, `${path} is not a path this console serves`).not.toBeNull()
  const route = fromAddress(p!.address)
  return { path: addressToPath(canonical(route)), route: p!.notice === undefined || route.notice !== undefined ? route : { ...route, notice: p!.notice } }
}

function q(route: { view?: string | null }): URLSearchParams {
  return new URLSearchParams(route.view ?? '')
}

describe('each Admin key survives path -> route -> path', () => {
  it('/admin/plugins?scope=platform keeps the scope; All and a refused one are bare', () => {
    const { path, route } = roundTrip('/admin/plugins', '?scope=platform')
    expect(route.sectionId).toBe('admin')
    expect(route.tab).toBe('plugins')
    expect(q(route).get('scope')).toBe('platform')
    expect(path).toBe('/admin/plugins?scope=platform')
    expect(roundTrip('/admin/plugins', '?scope=all').path).toBe('/admin/plugins')
    const bad = roundTrip('/admin/plugins', '?scope=bogus')
    // The page says it (refusedPairs over the view); the bar drops it.
    expect(q(bad.route).get('scope')).toBe('bogus')
    expect(bad.path).toBe('/admin/plugins')
    expect(roundTrip('/admin/plugins', '').path).toBe('/admin/plugins')
  })

  it('a plugin page under Admin is unchanged', () => {
    expect(roundTrip('/admin/plugins/p-1', '?tab=usage').path).toBe('/admin/plugins/p-1?tab=usage')
    expect(roundTrip('/admin/plugins/add', '').path).toBe('/admin/plugins/add')
  })

  it('/admin/limits?pool=x&q=gpu keeps both', () => {
    const { path, route } = roundTrip('/admin/limits', '?pool=x&q=gpu')
    expect(route.tab).toBe('limits')
    expect(q(route).get('pool')).toBe('x')
    expect(q(route).get('q')).toBe('gpu')
    expect(route.notice).toBeUndefined()
    expect(path).toBe('/admin/limits?pool=x&q=gpu')
    expect(roundTrip('/admin/limits', '?q=gpu').path).toBe('/admin/limits?q=gpu')
  })

  it('/admin/workspaces?order=name is the list with that order; Furthest behind is bare', () => {
    const { path, route } = roundTrip('/admin/workspaces', '?order=name')
    expect(route.tab).toBe('workspaces')
    expect(route.view).toBe('order=name')
    expect(workspacePageOf(route)).toBeNull()
    expect(path).toBe('/admin/workspaces?order=name')
    expect(roundTrip('/admin/workspaces', '?order=behind').path).toBe('/admin/workspaces')
    const bad = roundTrip('/admin/workspaces', '?order=bogus')
    expect(workspacePageOf(bad.route)).toBeNull()
    expect(bad.path).toBe('/admin/workspaces')
  })

  it('/admin/people keeps the workspace, the person and the search', () => {
    const { path, route } = roundTrip('/admin/people', '?workspace=ws_a&person=ann%40example.com&q=ann')
    expect(route.tab).toBe('people')
    expect(q(route).get('workspace')).toBe('ws_a')
    expect(q(route).get('person')).toBe('ann@example.com')
    expect(q(route).get('q')).toBe('ann')
    expect(route.notice).toBeUndefined()
    expect(path).toBe('/admin/people?workspace=ws_a&person=ann%40example.com&q=ann')
  })

  it('/admin/setup?step=github keeps the step', () => {
    const { path, route } = roundTrip('/admin/setup', '?step=github')
    expect(route.tab).toBe('setup')
    expect(q(route).get('step')).toBe('github')
    expect(path).toBe('/admin/setup?step=github')
  })

  it('a key a closed Admin route does not carry is still said', () => {
    const people = roundTrip('/admin/people', '?q=ann&bogus=1')
    expect(people.path).toBe('/admin/people?q=ann')
    expect(people.route.notice).toEqual({ kind: 'ignored', pairs: [['bogus', '1']] })
    const setup = roundTrip('/admin/setup', '?bogus=1')
    expect(setup.path).toBe('/admin/setup')
    expect(setup.route.notice).toEqual({ kind: 'ignored', pairs: [['bogus', '1']] })
  })

  it('the Setup callback still canonicalises to its bare address', () => {
    const p = pathToAddress('/admin/setup/github-app/callback', '?code=c0de&state=s1&installation_id=7')
    const route = fromAddress(p!.address)
    expect(route.tab).toBe('setup')
    expect(canonical(route)).toBe('admin/setup/github-app/callback')
    expect(addressToPath(canonical(route))).toBe('/admin/setup/github-app/callback')
  })
})

describe('a workspace page tab the page does not have', () => {
  it('workspaceTabRefused names a bad tab and nothing else', () => {
    expect(workspaceTabRefused('tab=bogus')).toEqual(['tab', 'bogus'])
    expect(workspaceTabRefused('?tab=bogus&workspace=ws_a')).toEqual(['tab', 'bogus'])
    expect(workspaceTabRefused('tab=roles')).toBeNull()
    expect(workspaceTabRefused('tab=')).toBeNull()
    expect(workspaceTabRefused('')).toBeNull()
    expect(workspaceTabRefused(null)).toBeNull()
  })

  it('/admin/workspaces/<tenant>?tab=bogus opens People saying so, and the bar drops it', () => {
    const route = fromAddress('admin/workspaces/ws_a?tab=bogus')
    expect(workspacePageOf(route)).toEqual({ tenant: 'ws_a', tab: 'people' })
    expect(route.notice).toEqual({ kind: 'ignored', pairs: [['tab', 'bogus']] })
    expect(canonical(route)).toBe('admin/workspaces/ws_a')
    // From the real path the same.
    const { path, route: viaPath } = roundTrip('/admin/workspaces/ws_a', '?tab=bogus')
    expect(workspacePageOf(viaPath)).toEqual({ tenant: 'ws_a', tab: 'people' })
    expect(viaPath.notice).toEqual({ kind: 'ignored', pairs: [['tab', 'bogus']] })
    expect(path).toBe('/admin/workspaces/ws_a')
  })

  it('/admin/workspaces?tab=bogus opens the list saying so', () => {
    const route = fromAddress('admin/workspaces?tab=bogus')
    expect(route.tab).toBe('workspaces')
    expect(workspacePageOf(route)).toBeNull()
    expect(route.notice).toEqual({ kind: 'ignored', pairs: [['tab', 'bogus']] })
    expect(canonical(route)).toBe('admin/workspaces')
    const viaPath = roundTrip('/admin/workspaces', '?tab=bogus')
    expect(viaPath.route.notice).toEqual({ kind: 'ignored', pairs: [['tab', 'bogus']] })
    expect(viaPath.path).toBe('/admin/workspaces')
  })

  it('a good tab is unchanged', () => {
    const route = fromAddress('admin/workspaces/ws_a?tab=roles')
    expect(workspacePageOf(route)).toEqual({ tenant: 'ws_a', tab: 'roles' })
    expect(route.notice).toBeUndefined()
    expect(addressToPath(canonical(route))).toBe('/admin/workspaces/ws_a?tab=roles')
    expect(workspacePageOf(fromAddress('admin/workspaces?tab=setup'))).toEqual({ tenant: null, tab: 'setup' })
  })
})

describe('workspacePageOf', () => {
  it('is null for a view that names neither workspace nor tab', () => {
    expect(workspacePageOf({ sectionId: 'admin', tab: 'workspaces', view: 'order=name' })).toBeNull()
    expect(workspacePageOf({ sectionId: 'admin', tab: 'workspaces', view: '' })).toBeNull()
    expect(workspacePageOf({ sectionId: 'admin', tab: 'workspaces', view: 'workspace=ws_a' })).toEqual({ tenant: 'ws_a', tab: 'people' })
    expect(workspacePageOf({ sectionId: 'admin', tab: 'workspaces', view: 'tab=roles' })).toEqual({ tenant: null, tab: 'roles' })
  })
})
