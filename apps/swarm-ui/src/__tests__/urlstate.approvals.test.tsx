// AUTOMATE › APPROVALS' VIEW STATE ON THE ADDRESS (issue 524 rows 14-18), at the screen.
//
// WHAT EACH CASE HOLDS:
//   * row 14: each kind chip is a link, href /automate/approvals?kind=<k>,
//     whose plain click calls go with { replace: true };
//   * row 15: ?kind=bogus draws one 'Ignored kind=bogus' notice over every
//     kind; ?kind=merge on the list goes to the board in place; an item
//     address naming a board kind stays on its item;
//   * row 16: Approve goes to the list (or the board it was opened from)
//     with { replace: true }, so Back does not reopen the decided item;
//   * row 17: the 'was read again' line is drawn on the address the decision
//     went to and gone once the view changes to another kind or item;
//   * row 18: the board control is a link to /automate/pipeline?waits=person.
//
// BREAK IT: give a chip `go(to)` (no replace), drop the notice, the redirect,
// the replace in `decided` or the view effect that clears the said line --
// the matching case fails.
//
// Stubbed fetch only; no network, no credentials. Placeholders only.

import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { serve, visible } from './repofixture'

const WAIT = { timeout: 4000 }

type Json = Record<string, unknown>
type Reply = { status: number; body: unknown } | null
type Handler = (method: string, url: string, body: unknown) => Reply

const hoursFromNow = (h: number) => new Date(Date.now() + h * 3_600_000).toISOString()
const MAY = { approve: true, reject: true, why: null, deciders: ['members'] }

function item(id: string, kind: string, over: Json = {}): Json {
  return {
    approval_id: id,
    tenant_id: 'eng',
    kind,
    subject: { run_id: 'run_8f2a', issue: 'example-org/example-api#12', schedule_id: 'sch_a', firing_id: 'sch_a:1' },
    digest: 'plan-digest-1',
    summary: `The ${kind} item ${id}`,
    approvers: 'members',
    state: 'pending',
    requested_at: hoursFromNow(-3),
    expires_at: hoursFromNow(40),
    may_decide: MAY,
    ...over,
  }
}

const INBOX = [item('apr_run1', 'run'), item('apr_spec1', 'spec'), item('run:run_8f2a', 'plan')]
const PLAN = { summary: 'Tighten the retry loop and add a test.', files: ['app/retry.py'] }

function pipeline(waits: number): Json {
  const col = { count: 0, hidden: 0, oldest_at: null }
  return { cards: [], by_stage: { found: col, planned: { ...col, count: waits }, running: col, pr_ci: col, ended: col }, waits_on_person: waits, partial: [], window_days: 14, tenant_id: 'eng' }
}

const handler: Handler = (m, url) => {
  const path = url.split('?')[0]!
  if (m === 'GET' && path === '/v1/approvals') return { status: 200, body: { approvals: INBOX, tenant_id: 'eng' } }
  if (m === 'GET' && path === '/v1/pipeline') return { status: 200, body: pipeline(3) }
  if (m === 'GET' && path === '/v1/approvals/run%3Arun_8f2a')
    return { status: 200, body: { approval: { ...item('run:run_8f2a', 'plan'), projected: true }, run: { id: 'run_8f2a', state: 'PLANNED', plan: PLAN } } }
  if (m === 'POST' && path === '/v1/approvals/run%3Arun_8f2a:approve') return { status: 200, body: { approval: { approval_id: 'run:run_8f2a', state: 'approved' } } }
  return null
}

async function mount(view: string) {
  const calls = serve(handler)
  vi.stubEnv('VITE_LIVE', '1')
  vi.resetModules()
  const { ApprovalsScreen } = await import('../Approvals')
  const go = vi.fn()
  const utils = render(<ApprovalsScreen view={view} go={go} />)
  const rerender = (next: string) => utils.rerender(<ApprovalsScreen view={next} go={go} />)
  return { ...utils, calls, go, rerender }
}

const notices = () =>
  screen.queryAllByRole('status').map((el) => visible(el)).filter((t) => /^Ignored |in this link not found\.$/.test(t))

const SAID = /Approved\. The inbox was read again\./

/** Approve the plan item the page has open, once its read has answered. */
async function approve() {
  const detail = await waitFor(() => {
    const d = screen.getByTestId('ap-detail')
    expect(d.tagName).toBe('SECTION')
    expect(visible(d)).toContain('app/retry.py')
    return d
  }, WAIT)
  fireEvent.click(within(detail).getByRole('button', { name: 'Approve' }))
}

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

describe('the kind chips (row 14)', () => {
  it('are links to their kind, written in place on a plain click', async () => {
    const { go } = await mount('')
    const group = await screen.findByRole('group', { name: 'Kind' }, WAIT)
    await waitFor(() => expect(within(group).getByRole('link', { name: /^Spec/ })).toBeTruthy(), WAIT)
    // MUTATION: draw the chips as buttons and there is no link to find.
    const spec = within(group).getByRole('link', { name: /^Spec/ })
    expect(spec.getAttribute('href')).toBe('/automate/approvals?kind=spec')
    expect(within(group).getByRole('link', { name: /^Run/ }).getAttribute('href')).toBe('/automate/approvals?kind=run')
    expect(within(group).getByRole('link', { name: /^Every kind/ }).getAttribute('href')).toBe('/automate/approvals')
    fireEvent.click(spec)
    // MUTATION: go(to) alone pushes one Back step per press.
    expect(go).toHaveBeenLastCalledWith('automate/approvals?kind=spec', { replace: true })
  })
})

describe('a ?kind= the list cannot take (row 15)', () => {
  it('draws one Ignored kind=bogus notice over every kind, read without the kind', async () => {
    const { calls, go } = await mount('kind=bogus')
    const group = await screen.findByRole('group', { name: 'Kind' }, WAIT)
    // The two kept items are listed, each opening its own page.
    await waitFor(() => expect(screen.getAllByRole('link', { name: 'Review' })).toHaveLength(2), WAIT)
    // MUTATION: fall back silently and there is no notice.
    expect(notices()).toEqual(['Ignored kind=bogus'])
    expect(within(group).getByRole('link', { name: /^Every kind/ }).getAttribute('aria-current')).toBe('true')
    expect(calls.some((c) => c.url.startsWith('/v1/approvals?kind'))).toBe(false)
    expect(go).not.toHaveBeenCalled()
  })

  it('sends a board kind on the list to the Pipeline board, in place', async () => {
    const { go } = await mount('kind=merge')
    // MUTATION: list every kind for ?kind=merge and go is never called.
    await waitFor(() => expect(go).toHaveBeenCalledWith('automate/pipeline', { replace: true }), WAIT)
    expect(notices()).toEqual([])
  })

  it('keeps an item address naming a board kind on its item', async () => {
    const { go } = await mount('approval=run%3Arun_8f2a&kind=merge')
    await waitFor(() => expect(screen.getByTestId('ap-detail').tagName).toBe('SECTION'), WAIT)
    expect(go).not.toHaveBeenCalled()
    expect(notices()).toEqual([])
  })
})

describe('a decision replaces its item (row 16) and says so for one view (row 17)', () => {
  it('goes to the list in place, keeps the line there, and clears it on the next kind', async () => {
    const { go, rerender } = await mount('approval=run%3Arun_8f2a')
    await approve()
    // MUTATION: push the list and Back reopens the decided item.
    await waitFor(() => expect(go).toHaveBeenCalledWith('automate/approvals', { replace: true }), WAIT)
    await screen.findByText(SAID, undefined, WAIT)
    // The address the decision went to: the line stays.
    rerender('')
    await screen.findByRole('group', { name: 'Kind' }, WAIT)
    expect(screen.getByText(SAID)).toBeTruthy()
    // MUTATION: never clear it and it stays on a later kind.
    rerender('kind=spec')
    await waitFor(() => expect(screen.queryByText(SAID)).toBeNull(), WAIT)
  })

  it('clears the line when another item opens', async () => {
    const { rerender } = await mount('approval=run%3Arun_8f2a')
    await approve()
    await screen.findByText(SAID, undefined, WAIT)
    rerender('')
    expect(screen.getByText(SAID)).toBeTruthy()
    rerender('approval=apr_spec1')
    await waitFor(() => expect(screen.queryByText(SAID)).toBeNull(), WAIT)
  })

  it('goes back to the board it was opened from, in place', async () => {
    const { go } = await mount('approval=run%3Arun_8f2a&from=pipeline&waits=person')
    await approve()
    await waitFor(() => expect(go).toHaveBeenCalledWith('automate/pipeline?waits=person', { replace: true }), WAIT)
  })
})

describe('the board control (row 18)', () => {
  it('is a link to the board filtered to what waits on a person', async () => {
    const { go } = await mount('')
    const board = await screen.findByTestId('apl-board', undefined, WAIT)
    // MUTATION: a Button has no href to open in a new tab.
    expect(board.tagName).toBe('A')
    expect(board.getAttribute('href')).toBe('/automate/pipeline?waits=person')
    expect(visible(board)).toBe('3 waiting on the Pipeline board')
    fireEvent.click(board)
    expect(go).toHaveBeenCalledWith('automate/pipeline?waits=person')
  })
})
