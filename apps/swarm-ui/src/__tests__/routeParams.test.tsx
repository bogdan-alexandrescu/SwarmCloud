// The shared route-param helper (issue 520, epic 529): the registry of query
// keys each route carries, the pure read / write / split over a route's
// `view`, the reserved sign-in and one-time link keys, the shared components'
// prefixes, and `useRouteParam` over a fake history.

import { describe, expect, it, vi } from 'vitest'
import { act, render, screen, fireEvent } from '@testing-library/react'

import {
  RESERVED_KEYS,
  SHARED_PREFIXES,
  decodeSegment,
  defineRegistry,
  linkNoticeText,
  oneOf,
  readParam,
  readParams,
  routeKeys,
  scoped,
  splitQuery,
  text,
  writeParam,
  writeRouteParam,
} from '../routeParams'
import { LinkNotice, useRouteParam } from '../routeParam'
import { RouteHarness, fakeHistory } from './routeharness'

describe('the registry', () => {
  it("carries today's kept keys for each route, in the order canonical writes them", () => {
    expect(routeKeys('admin/limits')).toEqual(['pool'])
    expect(routeKeys('automate/schedules')).toEqual(['schedule', 'tab', 'edit', 'scope', 'type', 'proposes'])
    expect(routeKeys('automate/approvals')).toEqual(['approval', 'kind', 'from', 'source', 'state', 'waits'])
    expect(routeKeys('automate/pipeline')).toEqual(['source', 'state', 'waits'])
    expect(routeKeys('config/github')).toEqual(['view'])
    expect(routeKeys('capacity/pools')).toEqual(['pool'])
    expect(routeKeys('capacity/holders')).toEqual(['pool', 'tenant'])
    expect(routeKeys('capacity/llm-providers')).toEqual(['account', 'view'])
    expect(routeKeys('capacity/api-reads')).toEqual(['failed'])
  })

  it('names no keys for a route it does not know', () => {
    expect(routeKeys('nowhere/at-all')).toEqual([])
  })

  it('reserves one prefix for each shared component', () => {
    expect(Object.keys(SHARED_PREFIXES)).toEqual(['agent', 'diff', 'ckpt'])
  })
})

describe('splitQuery', () => {
  it('keeps a registered key and reports the one the route does not carry', () => {
    expect(splitQuery('capacity/holders', 'pool=x&bogus=1')).toEqual({ kept: 'pool=x', ignored: [['bogus', '1']] })
  })

  it('writes the kept keys in registry order and drops empty values', () => {
    expect(splitQuery('capacity/holders', '?tenant=eng&pool=&x=')).toEqual({ kept: 'tenant=eng', ignored: [['x', '']] })
    expect(splitQuery('capacity/holders', 'tenant=eng&pool=tenant%3Aeng').kept).toBe('pool=tenant%3Aeng&tenant=eng')
  })

  it('ignores nothing on an open route', () => {
    expect(splitQuery('work/timeline', 'span=7d&made-up=2')).toEqual({ kept: 'span=7d&made-up=2', ignored: [] })
  })

  it('never echoes a one-time token into the notice, nor keeps it', () => {
    expect(splitQuery('config/secrets', 'action=add&t=abc')).toEqual({ kept: 'action=add', ignored: [] })
    expect(splitQuery('capacity/holders', 'pool=x&code=abc&t=def')).toEqual({ kept: 'pool=x', ignored: [] })
  })

  it("keeps a board's `state` filter where the route declares it", () => {
    expect(splitQuery('automate/pipeline', 'state=open').kept).toBe('state=open')
  })
})

describe('decodeSegment', () => {
  it('is null on a malformed escape and never throws', () => {
    expect(decodeSegment('%E0')).toBeNull()
    expect(decodeSegment('a%2Fb')).toBe('a/b')
  })
})

describe('linkNoticeText', () => {
  it('says what was ignored and what was not found, exactly', () => {
    expect(linkNoticeText({ kind: 'ignored', pairs: [['bogus', '1']] })).toBe('Ignored bogus=1')
    expect(linkNoticeText({ kind: 'ignored', pairs: [['a', '1'], ['b', '2']] })).toBe('Ignored a=1, b=2')
    expect(linkNoticeText({ kind: 'not-found', thing: 'Agent' })).toBe('Agent in this link not found.')
  })
})

describe('read and write without React', () => {
  it('reads a typed value, and the fallback for a bad one', () => {
    expect(readParam('capacity/api-reads', 'failed=1', 'failed')).toBe(true)
    expect(readParam('capacity/api-reads', 'failed=yes', 'failed')).toBe(false)
    expect(readParams('capacity/holders', 'pool=x')).toEqual({ pool: 'x', tenant: null })
  })

  it('removes a key written as null, empty or its fallback', () => {
    expect(writeParam('pool=x&tenant=y', 'tenant', null)).toBe('pool=x')
    expect(writeParam('pool=x&tenant=y', 'tenant', '')).toBe('pool=x')
    expect(writeParam('pool=x&tenant=y', 'tenant', 'mine', 'mine')).toBe('pool=x')
    expect(writeParam('pool=x', 'tenant', 'z')).toBe('pool=x&tenant=z')
  })

  it("keeps a prefixed key apart from the page's key of the same name", () => {
    const agent = scoped('agent')
    const view = agent.write('tab=runs', 'tab', 'logs')
    expect(view).toBe('tab=runs&agent.tab=logs')
    expect(agent.read(view, 'tab')).toBe('logs')
    expect(new URLSearchParams(view).get('tab')).toBe('runs')
  })

  it('refuses a prefix no shared component holds', () => {
    expect(() => scoped('nope')).toThrow()
  })
})

describe('reserved keys', () => {
  it('names the sign-in, OAuth and one-time link keys', () => {
    for (const k of ['code', 'state', 't', 'error']) expect(RESERVED_KEYS).toContain(k)
  })

  it('throws when a route registers one', () => {
    for (const k of ['code', 'state', 't']) {
      expect(() => defineRegistry({ routes: { 'x/y': { params: { [k]: text('replace') } } } })).toThrow(/reserved/)
    }
  })

  it('throws when one is written or read', () => {
    for (const k of ['code', 'state', 't']) {
      expect(() => writeParam('', k, 'abc')).toThrow(/reserved/)
      expect(() => writeRouteParam('capacity/holders', '', k, 'abc')).toThrow(/reserved/)
      expect(() => readParam('capacity/holders', `${k}=abc`, k)).toThrow()
    }
  })

  it('throws when a page key starts with a shared prefix', () => {
    expect(() => defineRegistry({ routes: { 'x/y': { params: { diffMode: text('replace') } } } })).toThrow(/prefix/)
  })

  it('accepts a registered shared key on every route', () => {
    const reg = defineRegistry({
      routes: { 'x/y': { params: { tab: oneOf(['a', 'b'], 'a', 'push') } } },
      shared: { diff: { mode: oneOf(['split', 'unified'], 'split', 'replace') } },
    })
    expect(reg.splitQuery('x/y', 'tab=b&diff.mode=unified&diff.other=1')).toEqual({
      kept: 'tab=b&diff.mode=unified',
      ignored: [['diff.other', '1']],
    })
  })
})

function Tab() {
  const [tab, setTab] = useRouteParam('tab', { fallback: 'runs' })
  return (
    <div>
      <span data-testid="tab">{String(tab)}</span>
      <button type="button" onClick={() => setTab('settings')}>settings</button>
    </div>
  )
}

function Scope() {
  const [scope, setScope] = useRouteParam('scope', { fallback: 'mine' })
  return (
    <div>
      <span data-testid="scope">{String(scope)}</span>
      <button type="button" onClick={() => setScope('all')}>all</button>
    </div>
  )
}

describe('useRouteParam over a fake history', () => {
  it('a push adds one Back step and Back restores the previous value', () => {
    const history = fakeHistory('/automate/schedules?tab=runs')
    render(<RouteHarness path="/automate/schedules?tab=runs" history={history}><Tab /></RouteHarness>)
    expect(screen.getByTestId('tab').textContent).toBe('runs')
    fireEvent.click(screen.getByText('settings'))
    expect(screen.getByTestId('tab').textContent).toBe('settings')
    expect(history.entries).toHaveLength(2)
    act(() => history.back())
    expect(screen.getByTestId('tab').textContent).toBe('runs')
  })

  it('a replace adds no Back step', () => {
    const history = fakeHistory('/automate/schedules')
    render(<RouteHarness path="/automate/schedules" history={history}><Scope /></RouteHarness>)
    fireEvent.click(screen.getByText('all'))
    expect(screen.getByTestId('scope').textContent).toBe('all')
    expect(history.entries).toHaveLength(1)
    expect(history.entries[0]).toBe('/automate/schedules?scope=all')
  })

  it("the call's own history wins over the registry's", () => {
    function PushScope() {
      const [, set] = useRouteParam('scope', { fallback: 'mine', history: 'push' })
      return <button type="button" onClick={() => set('all')}>go</button>
    }
    const history = fakeHistory('/automate/schedules')
    render(<RouteHarness path="/automate/schedules" history={history}><PushScope /></RouteHarness>)
    fireEvent.click(screen.getByText('go'))
    expect(history.entries).toHaveLength(2)
  })

  it('a value the parser rejects reads as the fallback', () => {
    function Failed() {
      const [failed] = useRouteParam('failed', { fallback: false })
      const [kind] = useRouteParam('kind', { fallback: 'any', parse: (s) => (s === 'plan' ? s : null) })
      return <span data-testid="v">{`${String(failed)} ${kind}`}</span>
    }
    render(<RouteHarness path="/capacity/api-reads?failed=yes&kind=bogus"><Failed /></RouteHarness>)
    expect(screen.getByTestId('v').textContent).toBe('false any')
  })

  it("a prefixed key and the page's key of the same name hold different values", () => {
    function Both() {
      const [page, setPage] = useRouteParam('tab', { fallback: 'runs' })
      const [ckpt, setCkpt] = useRouteParam('tab', { fallback: 'files', prefix: 'ckpt' })
      return (
        <div>
          <span data-testid="both">{`${page}|${ckpt}`}</span>
          <button type="button" onClick={() => setCkpt('diff')}>ckpt</button>
          <button type="button" onClick={() => setPage('settings')}>page</button>
        </div>
      )
    }
    const history = fakeHistory('/automate/schedules')
    render(<RouteHarness path="/automate/schedules" history={history}><Both /></RouteHarness>)
    fireEvent.click(screen.getByText('ckpt'))
    fireEvent.click(screen.getByText('page'))
    expect(screen.getByTestId('both').textContent).toBe('settings|diff')
    expect(history.entries[history.index]).toBe('/automate/schedules?ckpt.tab=diff&tab=settings')
  })

  it('without a provider reads the fallback and its setter does nothing', () => {
    render(<Tab />)
    fireEvent.click(screen.getByText('settings'))
    expect(screen.getByTestId('tab').textContent).toBe('runs')
  })

  it('throws when a component asks for a reserved key', () => {
    function Code() {
      useRouteParam('code', { fallback: null })
      return null
    }
    // React logs the render error it rethrows; that log is expected here.
    vi.spyOn(console, 'error').mockImplementation(() => {})
    expect(() => render(<RouteHarness path="/automate/schedules"><Code /></RouteHarness>)).toThrow(/reserved/)
  })
})

describe('LinkNotice', () => {
  it('draws the exact notice text with a status role, and dismisses', () => {
    render(<LinkNotice notice={{ kind: 'ignored', pairs: [['bogus', '1']] }} />)
    expect(screen.getByRole('status').textContent).toBe('Ignored bogus=1')
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByRole('status')).toBeNull()
  })

  it("draws the provider's notice when given none", () => {
    render(
      <RouteHarness path="/agents" notice={{ kind: 'not-found', thing: 'Agent' }}>
        <LinkNotice />
      </RouteHarness>,
    )
    expect(screen.getByRole('status').textContent).toBe('Agent in this link not found.')
  })
})
