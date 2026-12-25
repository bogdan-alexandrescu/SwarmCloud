/**
 * AUTOMATE › SCHEDULES' URL STATE, THE ADDRESS (issue 524 rows 1, 3, 4 and 7,
 * epic 529). The list's state word, the Firings view and page and the
 * history timeline's page are registered on the closed route, and one
 * schedule's path keeps them beside its id, so a reload or a link lands on the
 * same view; the editor's path keeps its tab and the list's filter. A `?type=`
 * that cannot be a type's name is dropped with the 'Schedule type' notice.
 *
 * MUTATION: drop a key from SCHEDULE_PATH_KEYS -> the round trip loses it;
 * drop a registration -> splitQuery reports it ignored; drop the notFound in
 * pathToAddress -> the malformed type case goes red.
 */
import { describe, expect, it } from 'vitest'

import { addressToPath, pathToAddress } from '../paths'
import { REGISTRY, linkNoticeText, routeKeys, splitQuery } from '../routeParams'

describe('the Schedules keys are registered on the closed route', () => {
  const CASES: Array<[string, 'push' | 'replace']> = [
    ['state', 'replace'],
    ['firings', 'replace'],
    ['page', 'replace'],
    ['hpage', 'replace'],
  ]
  it.each(CASES)('automate/schedules registers %s (%s)', (key, history) => {
    expect(routeKeys('automate/schedules')).toContain(key)
    expect(REGISTRY.spec('automate/schedules', key)?.history).toBe(history)
  })

  it('state is registered as the route filter sharing the reserved name', () => {
    expect(REGISTRY.spec('automate/schedules', 'state')?.sharesReservedName).toBe(true)
  })

  it('splitQuery keeps the four new keys and still drops a stranger', () => {
    const { kept, ignored } = splitQuery('automate/schedules', 'schedule=sch_a&state=paused&firings=timeline&page=2&hpage=3&bogus=1')
    const q = new URLSearchParams(kept)
    expect(q.get('state')).toBe('paused')
    expect(q.get('firings')).toBe('timeline')
    expect(q.get('page')).toBe('2')
    expect(q.get('hpage')).toBe('3')
    expect(ignored).toEqual([['bogus', '1']])
  })
})

describe("one schedule's path keeps the view beside its id", () => {
  it('writes and reads back state, firings and hpage', () => {
    const path = addressToPath('automate/schedules?schedule=sch_a&state=paused&firings=timeline&hpage=2')
    expect(path).toBe('/automate/schedules/sch_a?state=paused&firings=timeline&hpage=2')
    const back = pathToAddress('/automate/schedules/sch_a', '?state=paused&firings=timeline&hpage=2')
    expect(back?.notice).toBeUndefined()
    const q = new URLSearchParams(back!.address.split('?')[1])
    expect(q.get('schedule')).toBe('sch_a')
    expect(q.get('state')).toBe('paused')
    expect(q.get('firings')).toBe('timeline')
    expect(q.get('hpage')).toBe('2')
    expect(addressToPath(back!.address)).toBe(path)
  })

  it('keeps the tab and the table page in order', () => {
    const path = addressToPath('automate/schedules?schedule=sch_a&page=2&tab=gate')
    expect(path).toBe('/automate/schedules/sch_a?tab=gate&page=2')
    expect(addressToPath(pathToAddress('/automate/schedules/sch_a', '?tab=gate&page=2')!.address)).toBe(path)
  })

  it("the editor's path keeps the list's state", () => {
    const back = pathToAddress('/automate/schedules/sch_a/edit', '?state=paused')
    const q = new URLSearchParams(back!.address.split('?')[1])
    expect(q.get('edit')).toBe('1')
    expect(q.get('state')).toBe('paused')
    expect(addressToPath(back!.address)).toBe('/automate/schedules/sch_a/edit?state=paused')
  })

  it('a malformed ?type= on New schedule answers the Schedule type notice', () => {
    const r = pathToAddress('/automate/schedules/new', '?type=BAD!')
    expect(r?.notice).toEqual({ kind: 'not-found', thing: 'Schedule type' })
    expect(linkNoticeText(r!.notice!)).toBe('Schedule type in this link not found.')
    expect(new URLSearchParams(r!.address.split('?')[1]).get('type')).toBeNull()
    // A well-formed one is kept, with no notice.
    const ok = pathToAddress('/automate/schedules/new', '?type=issue-sweep')
    expect(ok?.notice).toBeUndefined()
    expect(addressToPath(ok!.address)).toBe('/automate/schedules/new?type=issue-sweep')
  })
})
