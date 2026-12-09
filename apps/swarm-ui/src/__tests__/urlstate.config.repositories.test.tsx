// CONFIG › REPOSITORIES' VIEW STATE ON THE ADDRESS (issue 526 rows 13-17 and
// 24), mounted in App so the real router reads and writes it. The Graph's
// rows 18-23 are urlstate.config.repositories.graph.test.tsx.
//
// WHAT EACH CASE HOLDS:
//   * row 13: an unknown ?page= is said once ('Ignored page=x') over the list;
//   * row 14: a tab the repository does not have is said once over Overview,
//     and the link's pr, view and q are kept;
//   * row 15: asking about a pull request or a commit writes ?pr= or ?commit=,
//     pushed, so Back returns to the one asked before;
//   * row 16: a new ?pr= while Impact is open is the one asked;
//   * row 17: a ?pr= that is no number is said once and asks nothing;
//   * row 24: the Test map's filter and the path lookup's asked paths ride as
//     ?q= and ?path=, written in place, and a link opens with them.
//
// BREAK IT: drop the page or tab notice, drop the query with a bad tab, keep
// the asked change in useState, copy ?pr= once, fall back to commit mode
// silently, or keep the filter or the asked paths in useState -- the matching
// case fails.

import { configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { sha } from './repofixture'
import { ID, api, bar, barKey, mountApp, navigate, notices } from './repourlfixture'
import { pathToAddress } from '../paths'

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
  localStorage.clear()
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})

const heading = () => screen.findByRole('heading', { level: 1, name: 'example-org/example-api' })
const current = () =>
  within(screen.getByRole('navigation', { name: 'Repository' })).getAllByRole('link').find((a) => a.getAttribute('aria-current') === 'page')?.textContent ?? null
const impact = () => screen.getByRole('region', { name: 'Impact' })
const selects = (calls: { method: string; url: string; body: unknown }[]) => calls.filter((c) => c.method === 'POST' && c.url.endsWith('/tests:select')).map((c) => c.body)
const posts = (calls: { method: string; url: string; body: unknown }[]) => calls.filter((c) => c.method === 'POST' && c.url.endsWith('/impact')).map((c) => c.body)

function ask(kind: 'Pull request' | 'Commit', value: string) {
  fireEvent.click(within(impact()).getByRole('radio', { name: kind }))
  fireEvent.change(within(impact()).getByLabelText(kind === 'Commit' ? 'Commit sha' : 'Pull request number'), { target: { value } })
  fireEvent.click(within(impact()).getByRole('button', { name: 'Show impact' }))
}

describe('row 13: an unknown ?page= on the list is said once', () => {
  it('opens the list with one notice', async () => {
    api()
    await mountApp('/config/repositories?page=bogus')
    await screen.findByRole('heading', { level: 1, name: 'Repositories' })
    // MUTATION: fall back to the list silently -> no notice.
    await waitFor(() => expect(notices()).toEqual(['Ignored page=bogus']))
  })

  it('says nothing for a page it has', async () => {
    api()
    await mountApp('/config/repositories')
    await screen.findByRole('heading', { level: 1, name: 'Repositories' })
    expect(notices()).toEqual([])
  })
})

describe('row 14: a bad repository tab is said once, and the query is kept', () => {
  it('reads the path to Overview with the notice and pr, view and q', () => {
    const p = pathToAddress(`/config/repositories/${ID}/bogus`, '?pr=57&view=calls&q=orders')
    // MUTATION: return the bare repository -> pr, view and q are gone, and no notice.
    expect(p?.address).toBe(`config/repositories?repo=${ID}&pr=57&view=calls&q=orders`)
    expect(p?.notice).toEqual({ kind: 'ignored', pairs: [['tab', 'bogus']] })
    // Overview spelled out is the bare repository, said nothing about.
    expect(pathToAddress(`/config/repositories/${ID}/overview`)?.notice).toBeUndefined()
  })

  it('opens Overview with one notice, and the bar keeps the query', async () => {
    api()
    await mountApp(`/config/repositories/${ID}/bogus?pr=57&view=calls&q=orders`)
    await heading()
    expect(current()).toBe('Overview')
    await waitFor(() => expect(notices()).toEqual(['Ignored tab=bogus']))
    await waitFor(() => expect(bar()).toBe(`/config/repositories/${ID}?pr=57&view=calls&q=orders`))
  })

  it('says a bad tab named on the address once too', async () => {
    api()
    vi.stubEnv('VITE_LIVE', '1')
    vi.resetModules()
    const { RepositoriesScreen } = await import('../Repositories')
    render(<RepositoriesScreen view={`repo=${ID}&tab=bogus`} go={vi.fn()} />)
    await heading()
    expect(current()).toBe('Overview')
    // MUTATION: tabOf's silent fallback alone -> no notice.
    expect(notices()).toEqual(['Ignored tab=bogus'])
  })
})

describe('rows 15-17: the change Impact asks about is the address’s', () => {
  it('pushes ?pr= and ?commit= when asked, and Back returns to the pull request', async () => {
    const calls = api((m, url) => (m === 'POST' && url.endsWith('/impact') ? { status: 404, body: { detail: 'Not Found' } } : null))
    window.history.pushState(null, '', '/')
    await mountApp(`/config/repositories/${ID}/impact`)
    await heading()
    const before = window.history.length
    ask('Pull request', '57')
    // MUTATION: keep the asked change in useState -> the bar stays bare.
    await waitFor(() => expect(bar()).toBe(`/config/repositories/${ID}/impact?pr=57`))
    expect(window.history).toHaveLength(before + 1)
    const commit = sha('9d8c7b6')
    ask('Commit', commit)
    await waitFor(() => expect(barKey('commit')).toBe(commit))
    expect(barKey('pr')).toBeNull()
    expect(window.history).toHaveLength(before + 2)
    await waitFor(() => expect(posts(calls)).toEqual([{ pull_request: 57 }, { commit }]))
    window.history.back()
    await waitFor(() => expect(bar()).toBe(`/config/repositories/${ID}/impact?pr=57`))
    await waitFor(() => expect(within(impact()).getByLabelText<HTMLInputElement>('Pull request number').value).toBe('57'))
  })

  it('opens a pasted ?commit= link on that commit', async () => {
    const commit = sha('9d8c7b6')
    const calls = api()
    await mountApp(`/config/repositories/${ID}/impact?commit=${commit}`)
    await heading()
    // MUTATION: drop `commit` from the repository tab's query -> nothing is asked.
    await waitFor(() => expect(posts(calls)).toEqual([{ commit }]))
  })

  it('follows a new ?pr= while Impact is open', async () => {
    const calls = api()
    await mountApp(`/config/repositories/${ID}/impact?pr=57`)
    await heading()
    await waitFor(() => expect(posts(calls)).toEqual([{ pull_request: 57 }]))
    navigate(`/config/repositories/${ID}/impact?pr=58`)
    // MUTATION: copy `pr` into useState once -> 57 stays asked.
    await waitFor(() => expect(posts(calls)).toEqual([{ pull_request: 57 }, { pull_request: 58 }]))
    await waitFor(() => expect(within(impact()).getByLabelText<HTMLInputElement>('Pull request number').value).toBe('58'))
  })

  it('says a ?pr= that is no number once, and asks nothing', async () => {
    const calls = api()
    await mountApp(`/config/repositories/${ID}/impact?pr=abc`)
    await heading()
    // MUTATION: switch to commit mode silently -> no notice.
    await waitFor(() => expect(notices()).toEqual(['Ignored pr=abc']))
    expect(posts(calls)).toEqual([])
  })
})

describe('row 24: the Test map’s filter and asked paths ride as ?q= and ?path=', () => {
  const filter = () => screen.findByRole<HTMLInputElement>('searchbox', { name: 'Filter by path' })

  it('opens with both from a link', async () => {
    const calls = api()
    await mountApp(`/config/repositories/${ID}/test-map?q=common&path=${encodeURIComponent('src/a.py,src/b.py')}`)
    await heading()
    // MUTATION: keep the filter in useState('') -> the box is empty.
    expect((await filter()).value).toBe('common')
    // MUTATION: keep the asked paths in useState -> nothing is posted.
    await waitFor(() => expect(selects(calls)).toEqual([{ paths: ['src/a.py', 'src/b.py'] }]))
    expect(screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Paths to look up' }).value).toBe('src/a.py,src/b.py')
  })

  it('writes the filter and the asked paths in place', async () => {
    api()
    await mountApp(`/config/repositories/${ID}/test-map`)
    await heading()
    const before = window.history.length
    fireEvent.change(await filter(), { target: { value: 'common' } })
    await waitFor(() => expect(barKey('q')).toBe('common'))
    fireEvent.change(screen.getByRole('textbox', { name: 'Paths to look up' }), { target: { value: 'src/a.py src/b.py' } })
    fireEvent.click(screen.getByRole('button', { name: 'Find tests' }))
    await waitFor(() => expect(barKey('path')).toBe('src/a.py,src/b.py'))
    // MUTATION: push either -> the length grows.
    expect(window.history).toHaveLength(before)
    expect(bar()).toBe(`/config/repositories/${ID}/test-map?q=common&path=${encodeURIComponent('src/a.py,src/b.py')}`)
  })
})
