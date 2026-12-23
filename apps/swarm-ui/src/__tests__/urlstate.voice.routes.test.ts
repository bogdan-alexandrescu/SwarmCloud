/**
 * VOICE IT'S URL STATE, THE ROUTES (issue 528, epic 529). Telemetry's picked
 * session, open turn, range and metric and Talk's project are registered with
 * their history kind; both routes are closed; each key survives path -> route
 * -> path; a key a Voice it page does not take is dropped, saying so; and the
 * not-open notice reads as one sentence.
 *
 * MUTATION: drop a key from ROUTE_PARAMS -> its registration row and its round
 * trip go red; mark a route open -> the closed case goes red; drop the
 * not-open branch of linkNoticeText -> its sentence goes red.
 *
 * Placeholders only.
 */
import { describe, expect, it } from 'vitest'

import { canonical, fromAddress } from '../App'
import { addressToPath, pathToAddress } from '../paths'
import { linkNoticeText, REGISTRY, routeKeys, VOICE_DAY_METRICS, VOICE_RANGES } from '../routeParams'

describe('the Voice it keys are registered with their history kind', () => {
  const CASES: Array<[string, string, 'push' | 'replace']> = [
    ['voice/telemetry', 's', 'push'],
    ['voice/telemetry', 'open', 'replace'],
    ['voice/telemetry', 'range', 'replace'],
    ['voice/telemetry', 'metric', 'replace'],
    ['voice/talk', 'project', 'replace'],
  ]
  it.each(CASES)('%s registers %s (%s)', (route, key, history) => {
    expect(routeKeys(route)).toContain(key)
    expect(REGISTRY.spec(route, key)?.history).toBe(history)
  })

  it('Telemetry and Talk are closed routes carrying only their own keys; the other panes carry none', () => {
    expect(REGISTRY.isOpen('voice/telemetry')).toBe(false)
    expect(REGISTRY.isOpen('voice/talk')).toBe(false)
    expect(routeKeys('voice/telemetry')).toEqual(['s', 'open', 'range', 'metric'])
    expect(routeKeys('voice/talk')).toEqual(['project'])
    for (const route of ['voice/settings', 'voice/projects', 'voice/preferences']) expect(routeKeys(route)).toEqual([])
  })

  it('the range and the metric read a bad value as their fallback', () => {
    expect(VOICE_RANGES).toEqual(['7d', '30d', '90d'])
    expect(VOICE_DAY_METRICS).toEqual(['minutes', 'cost', 'utterances', 'p90', 'stockouts'])
    const range = REGISTRY.spec('voice/telemetry', 'range')!
    expect(range.fallback).toBe('30d')
    expect(range.parse('90d')).toBe('90d')
    expect(range.parse('1y')).toBeNull()
    const metric = REGISTRY.spec('voice/telemetry', 'metric')!
    expect(metric.fallback).toBe('minutes')
    expect(metric.parse('p90')).toBe('p90')
    expect(metric.parse('bogus')).toBeNull()
  })
})

/** Path (with its search) -> route -> path, as App reads the bar and writes it back. */
function roundTrip(path: string, search: string): { path: string; route: ReturnType<typeof fromAddress> } {
  const p = pathToAddress(path, search)
  expect(p, `${path} is not a path this console serves`).not.toBeNull()
  const route = fromAddress(p!.address)
  return { path: addressToPath(canonical(route)), route: p!.notice === undefined || route.notice !== undefined ? route : { ...route, notice: p!.notice } }
}

const q = (route: { view?: string | null }) => new URLSearchParams(route.view ?? '')

describe('each Voice it key survives path -> route -> path', () => {
  it('/voice/telemetry keeps the session, the open turn, the range and the metric', () => {
    const { path, route } = roundTrip('/voice/telemetry', '?s=vs_1&open=3&range=7d&metric=cost')
    expect(route.sectionId).toBe('voice')
    expect(route.tab).toBe('telemetry')
    expect(q(route).get('s')).toBe('vs_1')
    expect(q(route).get('open')).toBe('3')
    expect(q(route).get('range')).toBe('7d')
    expect(q(route).get('metric')).toBe('cost')
    expect(route.notice).toBeUndefined()
    expect(path).toBe('/voice/telemetry?s=vs_1&open=3&range=7d&metric=cost')
    expect(roundTrip('/voice/telemetry', '').path).toBe('/voice/telemetry')
  })

  it('/voice/talk keeps the project', () => {
    const { path, route } = roundTrip('/voice/talk', '?project=vp_1')
    expect(route.tab).toBe('talk')
    expect(q(route).get('project')).toBe('vp_1')
    expect(route.notice).toBeUndefined()
    expect(path).toBe('/voice/talk?project=vp_1')
  })

  it('a key a Voice it page does not take is dropped, saying so', () => {
    const settings = roundTrip('/voice/settings', '?bogus=1')
    expect(settings.path).toBe('/voice/settings')
    expect(settings.route.notice).toEqual({ kind: 'ignored', pairs: [['bogus', '1']] })
    const telemetry = roundTrip('/voice/telemetry', '?s=vs_1&bogus=1')
    expect(telemetry.path).toBe('/voice/telemetry?s=vs_1')
    expect(telemetry.route.notice).toEqual({ kind: 'ignored', pairs: [['bogus', '1']] })
  })
})

describe('the not-open notice', () => {
  it('says the thing is not open to the reader', () => {
    expect(linkNoticeText({ kind: 'not-open', thing: 'Telemetry' })).toBe('Telemetry is not open to you.')
  })
})
