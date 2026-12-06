// A MALFORMED PERCENT ESCAPE IN AN ID SEGMENT (issue 520, epic 529).
//
// `decodeURIComponent('%E0')` throws URIError. pathToAddress runs inside App's
// `useState(fromLocation)`, so a bare decode there took the whole console to
// the error boundary for a mistyped or truncated link. Each id segment now
// goes through routeParams.decodeSegment: a malformed one resolves to the
// LIST page that id would have opened, carrying a not-found notice naming
// what the link pointed at. Well-formed ids, an encoded slash included, still
// round-trip exactly as before.
//
// MUTATION: put back a bare decodeURIComponent at any of these sites -> the
// "never throws" case goes red for that path.

import { describe, expect, it } from 'vitest'

import { addressToPath, pathToAddress } from '../paths'

const BAD: Array<[string, string, string]> = [
  ['/workflows/%E0', 'work/workflows', 'Workflow'],
  ['/workflows/%E0/table', 'work/workflows', 'Workflow'],
  ['/runs/%E0', 'work/runs', 'Run'],
  ['/runs/%E0/changes', 'work/runs', 'Run'],
  ['/automate/schedules/%E0', 'automate/schedules', 'Schedule'],
  ['/automate/schedules/%E0/edit', 'automate/schedules', 'Schedule'],
  ['/automate/approvals/%E0', 'automate/approvals', 'Approval'],
  ['/approvals/%E0', 'automate/approvals', 'Approval'],
  ['/qa-runs/%E0', 'config/repositories?page=qa-targets', 'QA run'],
  ['/config/repositories/%E0', 'config/repositories', 'Repository'],
  ['/config/repositories/%E0/settings', 'config/repositories', 'Repository'],
  ['/repositories/%E0', 'config/repositories', 'Repository'],
]

describe('pathToAddress, a malformed escape in an id segment', () => {
  it.each(BAD)('%s never throws and opens the list with a not-found notice', (path, address, thing) => {
    expect(() => pathToAddress(path)).not.toThrow()
    const p = pathToAddress(path)
    expect(p).not.toBeNull()
    expect(p!.address).toBe(address)
    expect(p!.notice).toEqual({ kind: 'not-found', thing })
  })

  it('an agent path with a malformed id does not throw (App names the Agent)', () => {
    expect(() => pathToAddress('/agents/live/%E0')).not.toThrow()
    expect(pathToAddress('/agents/live/%E0')?.address).toBe('work/task/%E0')
  })

  it('a well-formed id carries no notice', () => {
    expect(pathToAddress('/workflows/wf_1')?.notice ?? null).toBeNull()
    expect(pathToAddress('/runs/run_1')?.notice ?? null).toBeNull()
  })
})

describe('well-formed ids, an encoded slash included, round-trip unchanged', () => {
  const CASES: Array<[string, string]> = [
    ['/agents/live/a%2Fb', 'work/task/a%2Fb'],
    ['/workflows/a%2Fb', 'work/workflows?wf=a%2Fb'],
    ['/runs/a%2Fb', 'work/runs?run=a%2Fb'],
    ['/automate/schedules/a%2Fb', 'automate/schedules?schedule=a%2Fb'],
    ['/automate/approvals/a%2Fb', 'automate/approvals?approval=a%2Fb'],
    ['/qa-runs/a%2Fb', 'config/repositories?qarun=a%2Fb'],
    ['/config/repositories/a%2Fb', 'config/repositories?repo=a%2Fb'],
  ]
  it.each(CASES)('%s', (path, address) => {
    const p = pathToAddress(path)
    expect(p?.address).toBe(address)
    expect(addressToPath(p!.address)).toBe(path)
  })

  it('the old /approvals and /repositories paths land on the new ones', () => {
    expect(addressToPath(pathToAddress('/approvals/a%2Fb')!.address)).toBe('/automate/approvals/a%2Fb')
    expect(addressToPath(pathToAddress('/repositories/a%2Fb')!.address)).toBe('/config/repositories/a%2Fb')
  })
})
