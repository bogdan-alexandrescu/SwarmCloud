/**
 * WORK'S URL STATE, THE FOUNDATION (issue 523, epic 529). The keys the Work
 * screens are about to read are registered with their history kind; the pure
 * `refusedPairs` names the pairs a screen will not take; the Submit forms' and
 * the QA run page's keys survive path -> route -> path; and a workflow path
 * whose last segment is no pane opens that workflow's Graph saying so, rather
 * than reading the segment as part of the id.
 *
 * MUTATION: drop a key from ROUTE_PARAMS -> its registration row goes red;
 * drop `env` from qaRunAddress -> the QA run round trip loses it; join the
 * bogus segment into `wf` again -> the bad-pane case goes red.
 */
import { describe, expect, it } from 'vitest'

import { canonical, fromAddress } from '../App'
import { addressToPath, pathToAddress, qaRunAddress } from '../paths'
import { REGISTRY, refusedPairs, routeKeys } from '../routeParams'

describe('the Work keys are registered with their history kind', () => {
  const CASES: Array<[string, string, 'push' | 'replace']> = [
    ['work/workflows', 'pick', 'push'],
    ['work/workflows', 'open', 'push'],
    ['work/workflows', 'older', 'replace'],
    ['work/runs', 'older', 'replace'],
    ['work/timeline', 'rows', 'push'],
    ['work/timeline', 'at', 'push'],
    ['work/timeline', 'rows_key', 'push'],
    ['work/timeline', 'bucket', 'replace'],
    ['work/timeline', 'group', 'replace'],
    ['work/timeline', 'tenant', 'replace'],
    ['work/timeline', 'exclude_tenant', 'replace'],
    ['work/timeline', 'scope', 'replace'],
    ['work/timeline', 'submitted_by', 'replace'],
    ['work/timeline', 'table', 'replace'],
    ['config/repositories', 'env', 'push'],
    ['work/new-issue', 'issue', 'push'],
    ['work/new', 'profile', 'replace'],
    ['work/new', 'repo', 'replace'],
  ]
  it.each(CASES)('%s registers %s (%s)', (route, key, history) => {
    expect(routeKeys(route)).toContain(key)
    expect(REGISTRY.spec(route, key)?.history).toBe(history)
  })

  it('the two Submit forms are closed routes carrying only their own keys', () => {
    expect(REGISTRY.isOpen('work/new-issue')).toBe(false)
    expect(REGISTRY.isOpen('work/new')).toBe(false)
    expect(routeKeys('work/new-issue')).toEqual(['issue'])
    expect(routeKeys('work/new')).toEqual(['profile', 'repo'])
  })
})

describe('refusedPairs', () => {
  const isState = (v: string) => ['all', 'failed', 'done'].includes(v)
  const isNum = (v: string) => /^\d+$/.test(v)
  const CASES: Array<[string, string | null, Record<string, (raw: string) => boolean>, Array<[string, string]>]> = [
    ['nothing in the view', null, { tab: () => false }, []],
    ['every value taken', 'tab=graph&older=2', { older: isNum }, []],
    ['one refused', 'older=x', { older: isNum }, [['older', 'x']]],
    ['keys with no check are never refused', 'bogus=1&older=2', { older: isNum }, []],
    ['in view order, not check order', 'sort=z&older=x&q=a', { older: isNum, sort: () => false }, [['sort', 'z'], ['older', 'x']]],
    ['a repeated key: each value checked', 'older=1&older=y', { older: isNum }, [['older', 'y']]],
    ['an empty value reads as absent', 'older=', { older: isNum }, []],
    ['a leading ? is read', '?older=x', { older: isNum }, [['older', 'x']]],
    ['a screen’s own state is reported', 'state=nope', { state: isState }, [['state', 'nope']]],
    ['a taken state is not', 'state=failed', { state: isState }, []],
    ['a reserved key is never echoed', 'code=abc&t=tok&error=e&setup_token=s', { code: () => false, t: () => false, error: () => false, setup_token: () => false }, []],
  ]
  it.each(CASES)('%s', (_name, view, checks, want) => {
    expect(refusedPairs(view, checks)).toEqual(want)
  })

  it('names state only on a route that registers it as its own', () => {
    expect(refusedPairs('state=nope', { state: () => false }, 'work/runs')).toEqual([['state', 'nope']])
    expect(refusedPairs('state=nope', { state: () => false }, 'work/new')).toEqual([])
  })
})

/** Path (with its search) -> route -> path, as App reads the bar and writes it back. */
function roundTrip(path: string, search: string): { path: string; route: ReturnType<typeof fromAddress> } {
  const p = pathToAddress(path, search)
  expect(p, `${path} is not a path this console serves`).not.toBeNull()
  const route = fromAddress(p!.address)
  return { path: addressToPath(canonical(route)), route }
}

describe('the Submit forms and the QA run page keep their keys', () => {
  it('/submit/issue keeps the issue, owner/repo#N percent-encoded', () => {
    const { path, route } = roundTrip('/submit/issue', '?issue=o/r%23N')
    expect(route.sectionId).toBe('work')
    expect(route.tab).toBe('new-issue')
    expect(new URLSearchParams(route.view ?? '').get('issue')).toBe('o/r#N')
    expect(path).toBe('/submit/issue?issue=o%2Fr%23N')
    // And the written path reads back to the same value.
    expect(roundTrip('/submit/issue', path.slice(path.indexOf('?'))).path).toBe(path)
  })

  it('/submit/task keeps the profile and the repository', () => {
    const { path, route } = roundTrip('/submit/task', '?profile=p&repo=u')
    expect(route.tab).toBe('new')
    const q = new URLSearchParams(route.view ?? '')
    expect(q.get('profile')).toBe('p')
    expect(q.get('repo')).toBe('u')
    expect(path).toBe('/submit/task?profile=p&repo=u')
    const url = 'https://github.com/o/r'
    const back = roundTrip('/submit/task', `?repo=${encodeURIComponent(url)}`)
    expect(new URLSearchParams(back.route.view ?? '').get('repo')).toBe(url)
  })

  it('any other key on a Submit form is dropped, saying so', () => {
    const issue = roundTrip('/submit/issue', '?issue=o/r%231&bogus=1')
    expect(issue.path).toBe('/submit/issue?issue=o%2Fr%231')
    expect(issue.route.notice).toEqual({ kind: 'ignored', pairs: [['bogus', '1']] })
    const task = roundTrip('/submit/task', '?prompt=hello&profile=p')
    expect(task.path).toBe('/submit/task?profile=p')
    expect(task.route.notice).toEqual({ kind: 'ignored', pairs: [['prompt', 'hello']] })
  })

  it('/qa-runs/<id> keeps env beside qarun', () => {
    expect(qaRunAddress('g', 'e')).toBe('config/repositories?qarun=g&env=e')
    expect(qaRunAddress('g')).toBe('config/repositories?qarun=g')
    const { path, route } = roundTrip('/qa-runs/g', '?env=e')
    const q = new URLSearchParams(route.view ?? '')
    expect(q.get('qarun')).toBe('g')
    expect(q.get('env')).toBe('e')
    expect(path).toBe('/qa-runs/g?env=e')
    expect(roundTrip('/qa-runs/g', '').path).toBe('/qa-runs/g')
  })
})

describe('a workflow path whose last segment is no pane', () => {
  it('/workflows/wf_1/bogus opens wf_1 with no tab and a notice naming bogus', () => {
    const p = pathToAddress('/workflows/wf_1/bogus')
    expect(p?.address).toBe('work/workflows?wf=wf_1')
    expect(p?.notice).toEqual({ kind: 'ignored', pairs: [['tab', 'bogus']] })
    const q = new URLSearchParams(p!.address.split('?')[1])
    expect(q.get('wf')).toBe('wf_1')
    expect(q.get('tab')).toBeNull()
  })

  it('keeps the query a bad-pane link carried', () => {
    expect(pathToAddress('/workflows/wf_1/bogus', '?owner=me')?.address).toBe('work/workflows?wf=wf_1&owner=me')
  })

  it('/workflows/wf_1/table is unchanged', () => {
    const p = pathToAddress('/workflows/wf_1/table')
    expect(p?.address).toBe('work/workflows?wf=wf_1&tab=table')
    expect(p?.notice).toBeUndefined()
    expect(addressToPath(p!.address)).toBe('/workflows/wf_1/table')
  })

  it('a one-segment id, an encoded slash included, is unchanged', () => {
    expect(pathToAddress('/workflows/wf_1')?.notice).toBeUndefined()
    expect(pathToAddress('/workflows/a%2Fb')?.address).toBe('work/workflows?wf=a%2Fb')
  })
})
