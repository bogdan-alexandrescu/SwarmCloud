// A REPOSITORY'S GRAPH ON THE ADDRESS (issue 526 rows 18-23), mounted in App
// so the real router reads and writes it.
//
// WHAT EACH CASE HOLDS:
//   * row 18: the picked module and symbol ride as ?node=&symbol=, pushed, so
//     Back returns to the one before, and a link opens on them;
//   * row 19: the symbol search rides as ?q=, written in place once its
//     debounce settles, never a write per keystroke;
//   * row 20: a view switch is ?view= through the router, pushed: Back undoes
//     it;
//   * row 21: colour, cluster, open clusters, depth, direction, hidden heat
//     bands and clusters and zoom ride as short keys, replaced in place, one
//     write per interaction (a run of wheel notches is one), and a link opens
//     with them;
//   * row 22: ?drawing= wins over the drawing this browser remembers;
//   * row 23: an unknown ?view= (or any graph key's unknown value) is said
//     once before the default.
//
// THE LAYOUT DOES NOT FOLLOW THE ADDRESS: `layoutPlan` is counted through a
// wrapping mock; a pick, a search, a colour, a depth and a zoom move the
// address and lay nothing out again; opening a cluster or switching
// clustering is what lays out anew.
//
// BREAK IT: keep any of these in useState, write the view with
// history.replaceState, write the zoom on every notch, read storage over the
// address, fall back silently, or build `open` afresh each render -- the
// matching case fails.

import { configure, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { ID, TOTAL, api, bar, barKey, mountApp, notices, type Call } from './repourlfixture'
import { DRAWING_KEY } from '../RepoGraph'

const layouts = vi.hoisted(() => ({ n: 0 }))
vi.mock('../RepoGraphLayout', async (importOriginal) => {
  const real = await importOriginal<typeof import('../RepoGraphLayout')>()
  return {
    ...real,
    layoutPlan: (...args: Parameters<typeof real.layoutPlan>) => {
      layouts.n += 1
      return real.layoutPlan(...args)
    },
  }
})

const SLOW_LOAD_WAIT = 30_000
vi.setConfig({ testTimeout: 90_000 })
beforeAll(() => {
  configure({ asyncUtilTimeout: SLOW_LOAD_WAIT })
  return () => {
    configure({ asyncUtilTimeout: 2000 })
  }
})

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  localStorage.clear()
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})

const GRAPH_PATH = `/config/repositories/${ID}/graph`
const canvas = () => screen.getByRole('img', { name: /^Module dependency graph/ })
const nodes = () => within(canvas()).queryAllByRole('button')
const node = (id: string) => within(canvas()).getByRole('button', { name: id })
const inspected = (id: string) => screen.queryByRole('heading', { level: 2, name: id }) !== null
const viewSwitch = () => screen.getByRole('radiogroup', { name: 'Graph view' })
const colourSwitch = () => screen.getByRole('radiogroup', { name: 'Colour' })
const bands = () => within(screen.getByRole('group', { name: 'Show by colour' })).getAllByRole('button')
const symbolsListed = () => screen.queryAllByRole('button', { name: /OrderService\./ })
const checked = (group: HTMLElement, name: string) => within(group).getByRole('radio', { name }).getAttribute('aria-checked')
// eslint-disable-next-line testing-library/no-node-access -- the drawing's zoom is the transform of a group with no role
const world = () => canvas().querySelector('.rg-world')?.getAttribute('transform') ?? null
const symbolReads = (calls: Call[]) => calls.filter((c) => c.url.includes('/symbols?')).map((c) => new URL(c.url, 'https://x').searchParams)

/** The graph tab on `path`; Modules draws the canvas, the other views do not. */
async function open(path: string, canvas = true): Promise<Call[]> {
  const c = api()
  await mountApp(path)
  await screen.findByRole('heading', { level: 1, name: 'example-org/example-api' })
  if (canvas) await waitFor(() => expect(nodes()).toHaveLength(4))
  else await screen.findByRole('radiogroup', { name: 'Graph view' })
  return c
}

describe('row 18: the picked module and symbol ride as ?node=&symbol=', () => {
  it('pushes a picked module, and Back returns to the one before', async () => {
    window.history.pushState(null, '', '/')
    await open(GRAPH_PATH)
    const before = window.history.length
    fireEvent.click(node('src/core/money.py'))
    // MUTATION: keep the pick in useState -> the bar stays bare.
    await waitFor(() => expect(barKey('node')).toBe('src/core/money.py'))
    expect(window.history).toHaveLength(before + 1)
    expect(inspected('src/core/money.py')).toBe(true)
    fireEvent.click(node('workers/invoices.py'))
    await waitFor(() => expect(barKey('node')).toBe('workers/invoices.py'))
    window.history.back()
    await waitFor(() => expect(barKey('node')).toBe('src/core/money.py'))
    await waitFor(() => expect(inspected('src/core/money.py')).toBe(true))
  })

  it('opens a link on its module and symbol, and a picked symbol is pushed', async () => {
    window.history.pushState(null, '', '/')
    const calls = await open(`${GRAPH_PATH}?node=src%2Fcore%2Fmoney.py&symbol=${encodeURIComponent(TOTAL)}`)
    expect(inspected('src/core/money.py')).toBe(true)
    // MUTATION: drop `symbol` from the repository tab's query -> no call graph is read.
    await waitFor(() => expect(symbolReads(calls).some((q) => q.get('id') === TOTAL)).toBe(true))
    fireEvent.click(screen.getByRole('button', { name: 'Another symbol' }))
    await waitFor(() => expect(barKey('symbol')).toBeNull())
    await waitFor(() => expect(symbolsListed()).toHaveLength(2))
    const before = window.history.length
    fireEvent.click(symbolsListed()[0]!)
    await waitFor(() => expect(barKey('symbol')).toBe(TOTAL))
    expect(window.history).toHaveLength(before + 1)
  })
})

describe('row 19: the symbol search rides as ?q=', () => {
  it('writes the search in place once the debounce settles', async () => {
    const calls = await open(`${GRAPH_PATH}?node=src%2Fcore%2Forders.py`)
    const replace = vi.spyOn(window.history, 'replaceState')
    const before = window.history.length
    const box = screen.getByRole('searchbox', { name: 'Find a symbol' })
    for (const typed of ['O', 'Or', 'Ord', 'Orde', 'Order']) fireEvent.change(box, { target: { value: typed } })
    // MUTATION: keep the search in useState -> the bar never carries it.
    await waitFor(() => expect(barKey('q')).toBe('Order'))
    expect(window.history).toHaveLength(before)
    // One write for five keystrokes: no partial search reached the bar.
    expect(replace.mock.calls.map((c) => String(c[2])).filter((u) => /[?&]q=/.test(u) && !u.includes('q=Order'))).toEqual([])
    await waitFor(() => expect(symbolReads(calls).some((q) => q.get('q') === 'Order')).toBe(true))
  })

  it('opens a link with its search in the box', async () => {
    const calls = await open(`${GRAPH_PATH}?view=tests&q=src%2Fcore`, false)
    expect(screen.getByRole<HTMLInputElement>('searchbox', { name: 'Find a symbol' }).value).toBe('src/core')
    await waitFor(() => expect(symbolReads(calls).some((q) => q.get('q') === 'src/core')).toBe(true))
  })
})

describe('row 20: a view switch goes through the router and is a Back step', () => {
  it('pushes ?view=calls, and Back returns to Modules', async () => {
    window.history.pushState(null, '', '/')
    await open(GRAPH_PATH)
    const before = window.history.length
    fireEvent.click(within(viewSwitch()).getByRole('radio', { name: 'Call graph' }))
    await waitFor(() => expect(bar()).toBe(`${GRAPH_PATH}?view=calls`))
    // MUTATION: write the view with history.replaceState -> the length stays.
    expect(window.history).toHaveLength(before + 1)
    window.history.back()
    await waitFor(() => expect(bar()).toBe(GRAPH_PATH))
    await waitFor(() => expect(checked(viewSwitch(), 'Modules')).toBe('true'))
  })
})

describe('row 21: the view options ride as short keys, replaced in place', () => {
  it('opens a link with colour, depth, direction, cluster and zoom', async () => {
    const calls = await open(`${GRAPH_PATH}?view=calls&symbol=${encodeURIComponent(TOTAL)}&depth=4&dir=callers`, false)
    // MUTATION: keep depth or direction in useState -> the call graph is read at 2, both.
    await waitFor(() => expect(symbolReads(calls).some((q) => q.get('id') === TOTAL && q.get('depth') === '4' && q.get('direction') === 'callers')).toBe(true))
    expect(notices()).toEqual([])
  })

  it('draws the address’s colour, clustering and zoom', async () => {
    await open(`${GRAPH_PATH}?colour=test-reach&cluster=off&zoom=2,10,-20&heat=hot`)
    expect(checked(colourSwitch(), 'test reach')).toBe('true')
    expect(screen.getByRole('button', { name: 'Cluster: directory' }).getAttribute('aria-pressed')).toBe('false')
    expect(world()).toMatch(/^translate\(10 -20\) scale\(2\)/)
    expect(bands().map((b) => b.getAttribute('aria-pressed'))).toContain('false')
  })

  it('writes each option in place, one write per interaction, and lays nothing out again', async () => {
    // Drop any Forward entry an earlier case's Back left, so a push grows the length.
    window.history.pushState(null, '', '/')
    await open(GRAPH_PATH)
    await waitFor(() => expect(layouts.n).toBeGreaterThan(0))
    const laid = layouts.n
    const before = window.history.length
    const replace = vi.spyOn(window.history, 'replaceState')

    fireEvent.click(within(colourSwitch()).getByRole('radio', { name: 'test reach' }))
    await waitFor(() => expect(barKey('colour')).toBe('test-reach'))

    // Three wheel notches are one zoom write, once the wheel rests.
    const svg = canvas()
    for (let i = 0; i < 3; i++) fireEvent.wheel(svg, { deltaY: -100, clientX: 0, clientY: 0, ctrlKey: true })
    await waitFor(() => expect(barKey('zoom')).toMatch(/^1\.331,/))
    // MUTATION: write the zoom on every notch -> three zoom values reach the bar.
    expect(new Set(replace.mock.calls.map((c) => new URL(String(c[2]), 'https://x').searchParams.get('zoom')).filter((z) => z !== null)).size).toBe(1)

    fireEvent.click(bands()[0]!)
    await waitFor(() => expect(barKey('heat')).not.toBeNull())
    fireEvent.click(node('src/core/orders.py'))
    await waitFor(() => expect(barKey('node')).toBe('src/core/orders.py'))
    await waitFor(() => expect(symbolsListed()).toHaveLength(2))
    fireEvent.click(symbolsListed()[0]!)
    await waitFor(() => expect(barKey('symbol')).toBe(TOTAL))
    fireEvent.click(await screen.findByRole('button', { name: 'More depth' }))
    await waitFor(() => expect(barKey('depth')).toBe('3'))
    fireEvent.click(within(screen.getByRole('group', { name: 'Zoom' })).getByRole('button', { name: 'Fit' }))
    await waitFor(() => expect(barKey('zoom')).toBeNull())

    // Only the node and symbol picks pushed; every option replaced.
    expect(window.history).toHaveLength(before + 2)
    // MUTATION: build `open` afresh from the address each render -> every write lays the graph out again.
    expect(layouts.n).toBe(laid)

    fireEvent.click(screen.getByRole('button', { name: 'Cluster: directory' }))
    await waitFor(() => expect(barKey('cluster')).toBe('off'))
    await waitFor(() => expect(layouts.n).toBe(laid + 1))
    expect(window.history).toHaveLength(before + 2)
  })
})

describe('row 22: ?drawing= wins over the remembered drawing', () => {
  it('draws Structure from the address over a remembered Network', async () => {
    localStorage.setItem(DRAWING_KEY, 'network')
    await open(`${GRAPH_PATH}?drawing=structure`)
    const sw = screen.getByRole('radiogroup', { name: 'Graph view: Structure / Network' })
    // MUTATION: read storage over the address -> Network is checked.
    expect(checked(sw, 'Structure')).toBe('true')
    expect(screen.queryByText('Loading the network view…')).toBeNull()
  })

  it('writes a chosen drawing in place', async () => {
    localStorage.setItem(DRAWING_KEY, 'network')
    await open(`${GRAPH_PATH}?drawing=structure`)
    const sw = screen.getByRole('radiogroup', { name: 'Graph view: Structure / Network' })
    const before = window.history.length
    fireEvent.click(within(sw).getByRole('radio', { name: /^Network/ }))
    await waitFor(() => expect(barKey('drawing')).toBe('network'))
    expect(window.history).toHaveLength(before)
  })
})

describe('row 23: an unknown ?view= is said once', () => {
  it('opens Modules with one notice', async () => {
    await open(`${GRAPH_PATH}?view=bogus`)
    expect(checked(viewSwitch(), 'Modules')).toBe('true')
    // MUTATION: fall back to Modules silently -> no notice.
    expect(notices()).toEqual(['Ignored view=bogus'])
  })

  it('says every graph key’s unknown value in the same one notice', async () => {
    await open(`${GRAPH_PATH}?view=bogus&colour=pink&depth=9`)
    expect(notices()).toEqual(['Ignored view=bogus, colour=pink, depth=9'])
    expect(checked(colourSwitch(), 'hot-spots')).toBe('true')
  })
})
