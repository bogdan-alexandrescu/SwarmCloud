// APPROVALS' KIND CHIPS WRITE IN PLACE, MOUNTED IN APP (issue 524 rows 14, 16).
//
//   * App's `go` takes `{ replace: true }` and then calls
//     `history.replaceState`, never `pushState`: pressing kind chips moves the
//     bar to each chip's address and leaves `history.length` where it was;
//   * a link with no `replace` (the board link) still pushes one entry.
//
// BREAK IT: drop the `replace` branch from App's go -- each chip press adds
// one entry and history.length grows.
//
// Stubbed fetch only; no network, no credentials. Placeholders only.

import { configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { serve } from './repofixture'
import { withoutWorkspace } from '../workspaceAddress'

const { ErrorBoundary } = await import('../ErrorBoundary')

// Approvals' read starts once its lazy screen chunk has loaded, which can
// take seconds on a busy runner.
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
  localStorage.clear()
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})

const hoursFromNow = (h: number) => new Date(Date.now() + h * 3_600_000).toISOString()

function item(id: string, kind: string) {
  return {
    approval_id: id,
    tenant_id: 'eng',
    kind,
    subject: { run_id: 'run_1' },
    digest: {},
    summary: `The ${kind} item ${id}`,
    approvers: 'members',
    state: 'pending',
    requested_at: hoursFromNow(-3),
    expires_at: hoursFromNow(40),
    may_decide: { approve: true, reject: true, why: null, deciders: ['members'] },
  }
}

const INBOX = [item('apr_run1', 'run'), item('apr_spec1', 'spec'), item('apr_spec2', 'spec')]

function me() {
  return {
    tenant: { tenant_id: 'eng', kind: 'group', display_name: 'eng@example.com' },
    principal: { email: 'ana.b@example.com', domain: 'example.com', groups: [], is_admin: false },
    environment: 'dev',
    environment_declared: true,
  }
}

function pipeline() {
  const col = { count: 0, hidden: 0, oldest_at: null }
  return { cards: [], by_stage: { found: col, planned: { ...col, count: 2 }, running: col, pr_ci: col, ended: col }, waits_on_person: 2, partial: [], window_days: 14, tenant_id: 'eng' }
}

async function mountApp(path: string) {
  serve((m, url) => {
    if (url.includes('/v1/tenants/mine')) return { status: 200, body: [] }
    if (url.includes('/v1/tenants/me')) return { status: 200, body: me() }
    if (m === 'GET' && url.split('?')[0] === '/v1/approvals') return { status: 200, body: { approvals: INBOX, tenant_id: 'eng' } }
    if (m === 'GET' && url.split('?')[0] === '/v1/pipeline') return { status: 200, body: pipeline() }
    return null
  })
  vi.stubEnv('VITE_LIVE', '1')
  vi.resetModules()
  const mod = await import('../App')
  window.history.replaceState(null, '', path)
  render(
    <ErrorBoundary>
      <mod.App />
    </ErrorBoundary>,
  )
}

// The bar without `workspace=` (issue 521); this file is about Approvals' own keys.
const bar = () => window.location.pathname + withoutWorkspace(window.location.search)

describe('App’s go with { replace: true }', () => {
  it('writes each kind chip in place: the bar follows, history.length does not grow', async () => {
    // A push first, so a push below would show as a longer history.
    window.history.pushState(null, '', '/')
    await mountApp('/automate/approvals')
    const group = await screen.findByRole('group', { name: 'Kind' })
    await waitFor(() => expect(within(group).getByRole('link', { name: /^Run/ })).toBeTruthy())
    await waitFor(() => expect(bar()).toBe('/automate/approvals'))
    const before = window.history.length
    fireEvent.click(within(group).getByRole('link', { name: /^Run/ }))
    await waitFor(() => expect(bar()).toBe('/automate/approvals?kind=run'))
    const again = await screen.findByRole('group', { name: 'Kind' })
    await waitFor(() => expect(within(again).getByRole('link', { name: /^Spec/ })).toBeTruthy())
    fireEvent.click(within(again).getByRole('link', { name: /^Spec/ }))
    await waitFor(() => expect(bar()).toBe('/automate/approvals?kind=spec'))
    const third = await screen.findByRole('group', { name: 'Kind' })
    fireEvent.click(within(third).getByRole('link', { name: /^Every kind/ }))
    await waitFor(() => expect(bar()).toBe('/automate/approvals'))
    // MUTATION: push for a chip and history.length is before + 3.
    expect(window.history).toHaveLength(before)
  })

  it('still pushes a link written without replace: the board link adds one entry', async () => {
    window.history.pushState(null, '', '/')
    await mountApp('/automate/approvals')
    const board = await screen.findByTestId('apl-board')
    await waitFor(() => expect(bar()).toBe('/automate/approvals'))
    const before = window.history.length
    fireEvent.click(board)
    await waitFor(() => expect(bar()).toBe('/automate/pipeline?waits=person'))
    expect(window.history).toHaveLength(before + 1)
  })
})
