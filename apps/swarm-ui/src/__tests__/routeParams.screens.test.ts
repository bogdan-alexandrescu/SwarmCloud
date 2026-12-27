/**
 * THE SCREENS' READS OF A ROUTE'S VIEW GO THROUGH THE REGISTRY (issue 520 step
 * 4, epic 529). Each screen used to build its own `URLSearchParams` over the
 * route's `view`, each with its own fallback. These tables are the views each
 * of those readers accepted, with what the hand parser returned for a present,
 * a missing and a bad value; the registry's reader (and the screen functions
 * now built on it) must return the same.
 */
import { describe, expect, it } from 'vitest'

import { documentObjectOf, openObjectOf, pluginPageOf, workspacePageOf, type Route } from '../App'
import { boardOf, boardQuery, approvalAddress } from '../approvalPaths'
import { interviewPageOf } from '../interviewPaths'
import { filtersOf } from '../Pipeline'
import { readParam, readRaw, routeKeys } from '../routeParams'
import { runListQuery } from '../Runs'
import { proposesOf } from '../ScheduleSources'
import { changesAtOf, withChangesAt } from '../WorkflowChanges'
import { EMPTY_QUERY, parseWorkflowQuery } from '../workflowlist'
import { workspacePartOf, workspaceTabOf } from '../workspacePaths'

const route = (sectionId: string, tab: string, view: string | null): Route => ({ sectionId, tab, view, taskId: null }) as unknown as Route

describe('Workflows list: parseWorkflowQuery reads through the registry', () => {
  const cases: Array<[string | null, Partial<typeof EMPTY_QUERY>]> = [
    [null, {}],
    ['', {}],
    ['wf=wf_1', { wf: 'wf_1' }],
    ['wf=', {}],
    ['tab=timeline', { tab: 'timeline' }],
    ['tab=bogus', {}],
    ['state=finished', { state: 'done' }],
    ['state=failed', { state: 'failed' }],
    ['state=nope', {}],
    ['q=merge&owner=me&profile=p', { q: 'merge', owner: 'me', profile: 'p' }],
    ['sort=bogus', {}],
    ['stage=3&stepstate=failed', { stage: 3, stepState: 'failed' }],
    ['stage=abc&stepstate=failed', {}],
    ['stage=3&stepstate=', { stage: 3 }],
    ['stepstate=failed', {}],
  ]
  it.each(cases)('%s', (view, want) => {
    expect(parseWorkflowQuery(view)).toEqual({ ...EMPTY_QUERY, ...want })
  })
  it('registers every key it reads', () => {
    for (const k of ['wf', 'tab', 'state', 'q', 'owner', 'profile', 'sort', 'stage', 'stepstate', 'step', 'file']) {
      expect(routeKeys('work/workflows')).toContain(k)
    }
  })
})

describe('Runs: the run, its tab, the list filter and the interview pages', () => {
  it('reads the run and its tab', () => {
    expect(readParam('work/runs', 'run=r_1', 'run')).toBe('r_1')
    expect(readParam('work/runs', 'run=', 'run')).toBeNull()
    expect(readParam('work/runs', null, 'run')).toBeNull()
    expect(readParam('work/runs', 'run=r_1&tab=changes', 'tab')).toBe('changes')
    expect(readParam('work/runs', 'run=r_1', 'tab')).toBeNull()
  })
  it.each<[string | null, { which: string; text: string }]>([
    [null, { which: 'all', text: '' }],
    ['state=failed&q=merge', { which: 'failed', text: 'merge' }],
    ['state=bogus', { which: 'all', text: '' }],
    ['q=', { which: 'all', text: '' }],
  ])('runListQuery(%s)', (view, want) => {
    expect(runListQuery(view)).toEqual(want)
  })
  it.each<[string | null, unknown]>([
    [null, null],
    ['', null],
    ['interview=t_1', { kind: 'interview', taskId: 't_1' }],
    ['proposal=r_1', { kind: 'proposal', runId: 'r_1' }],
    ['interview=&proposal=r_1', { kind: 'proposal', runId: 'r_1' }],
    ['interview=t_1&proposal=r_1', { kind: 'interview', taskId: 't_1' }],
    ['run=r_1', null],
  ])('interviewPageOf(%s)', (view, want) => {
    expect(interviewPageOf(view)).toEqual(want)
  })
})

describe('Changes: step and file', () => {
  it.each<[string | null | undefined, { step: string | null; file: string | null }]>([
    [undefined, { step: null, file: null }],
    ['step=s1&file=a.ts', { step: 's1', file: 'a.ts' }],
    ['step=&file=', { step: null, file: null }],
    ['tab=changes', { step: null, file: null }],
  ])('changesAtOf(%s)', (view, want) => {
    expect(changesAtOf(view)).toEqual(want)
  })
  it('writes step and file last, in that order, as the hand writer did', () => {
    expect(withChangesAt('step=a&tab=changes', { step: 'b', file: 'f' })).toBe('tab=changes&step=b&file=f')
    expect(withChangesAt('file=x&wf=w', { step: null, file: null })).toBe('wf=w')
    expect(withChangesAt('', { step: 's', file: null })).toBe('step=s')
  })
})

describe('Schedules', () => {
  it('reads the schedule, its tab, the editor and the type', () => {
    expect(readParam('automate/schedules', 'schedule=sch_1', 'schedule')).toBe('sch_1')
    expect(readParam('automate/schedules', null, 'schedule')).toBeNull()
    expect(readParam('automate/schedules', 'schedule=sch_1&edit=1', 'edit')).toBe(true)
    expect(readParam('automate/schedules', 'schedule=sch_1&edit=yes', 'edit')).toBe(false)
    expect(readParam('automate/schedules', 'schedule=sch_1', 'edit')).toBe(false)
    expect(readParam('automate/schedules', 'type=cron', 'type')).toBe('cron')
    expect(readParam('automate/schedules', null, 'type')).toBeNull()
  })
  it('reads the scope: all, else mine', () => {
    expect(readParam('automate/schedules', 'scope=all', 'scope')).toBe('all')
    expect(readParam('automate/schedules', 'scope=other', 'scope')).toBe('mine')
    expect(readParam('automate/schedules', null, 'scope')).toBe('mine')
  })
  it.each<[string | null, boolean]>([
    [null, false],
    ['proposes=1', true],
    ['proposes=0', false],
    ['scope=all', false],
  ])('proposesOf(%s)', (view, want) => {
    expect(proposesOf(view)).toBe(want)
  })
})

describe('Approvals and the Pipeline board', () => {
  it('reads the item and the kind', () => {
    expect(readParam('automate/approvals', 'approval=apr_1&kind=spec', 'approval')).toBe('apr_1')
    expect(readParam('automate/approvals', 'approval=apr_1&kind=spec', 'kind')).toBe('spec')
    expect(readParam('automate/approvals', null, 'kind')).toBeNull()
  })
  it.each<[string | null, unknown]>([
    [null, { source: null, state: null, waits: false }],
    ['source=schedule&state=waiting&waits=person', { source: 'schedule', state: 'waiting', waits: true }],
    // A state the board does not know reads as absent (issue 524 row 11); the source is the server's to refuse.
    ['source=schedule&state=held&waits=person', { source: 'schedule', state: null, waits: true }],
    ['source=&state=&waits=bot', { source: null, state: null, waits: false }],
  ])('filtersOf(%s)', (view, want) => {
    expect(filtersOf(view)).toEqual(want)
  })
  it('keeps the board query and the board an item came from', () => {
    expect(boardQuery('waits=person&x=1&source=s&state=')).toBe('source=s&waits=person')
    expect(boardQuery(null)).toBe('')
    expect(boardOf('approval=a&from=pipeline&state=held')).toBe('state=held')
    expect(boardOf('approval=a&from=elsewhere&state=held')).toBeNull()
    expect(boardOf(null)).toBeNull()
    expect(approvalAddress('a', 'spec', 'waits=person&source=s&x=1')).toBe('automate/approvals?approval=a&kind=spec&from=pipeline&source=s&waits=person')
  })
})

describe('Repositories and the QA run page', () => {
  it('reads its keys as given, empty kept', () => {
    expect(readRaw('config/repositories', 'repo=r&tab=graph&pr=7&view=tests&q=x', 'pr')).toBe('7')
    expect(readRaw('config/repositories', 'repo=r&tab=', 'tab')).toBe('')
    expect(readRaw('config/repositories', null, 'tab')).toBeNull()
    expect(readParam('config/repositories', 'qarun=g_1', 'qarun')).toBe('g_1')
    expect(readParam('config/repositories', 'qarun=', 'qarun')).toBeNull()
    expect(readParam('config/repositories', 'page=register', 'page')).toBe('register')
  })
  it('refuses a key the route does not register', () => {
    expect(() => readRaw('config/repositories', 'bogus=1', 'bogus')).toThrow()
  })
})

describe('Workspaces and plugins', () => {
  it.each<[string | null, string]>([
    [null, 'settings'],
    ['part=setup', 'setup'],
    ['part=new', 'new'],
    ['part=bogus', 'settings'],
  ])('workspacePartOf(%s)', (view, want) => {
    expect(workspacePartOf(view)).toBe(want)
  })
  it.each<[string | null, string]>([
    [null, 'people'],
    ['tab=roles', 'roles'],
    ['tab=', 'people'],
    ['tab=bogus', 'people'],
  ])('workspaceTabOf(%s)', (view, want) => {
    expect(workspaceTabOf(view)).toBe(want)
  })
  it('reads a workspace page', () => {
    expect(workspacePageOf(route('admin', 'workspaces', 'workspace=t_1&tab=roles'))).toEqual({ tenant: 't_1', tab: 'roles' })
    expect(workspacePageOf(route('admin', 'workspaces', 'tab=setup'))).toEqual({ tenant: null, tab: 'setup' })
    expect(workspacePageOf(route('admin', 'workspaces', 'workspace=&tab=bogus'))).toEqual({ tenant: null, tab: 'people' })
    expect(workspacePageOf(route('admin', 'workspaces', null))).toBeNull()
  })
  it('reads a plugin page', () => {
    expect(pluginPageOf(route('admin', 'plugins', 'part=add'))).toEqual({ kind: 'add' })
    expect(pluginPageOf(route('config', 'plugins', 'part=add'))).toEqual({ kind: 'add' })
    expect(pluginPageOf(route('config', 'plugins', 'plugin=i_1'))).toEqual({ kind: 'plugin', installId: 'i_1' })
    expect(pluginPageOf(route('admin', 'plugins', 'plugin='))).toBeNull()
  })
})

describe("App's own reads", () => {
  it('names the open object and the document object', () => {
    expect(openObjectOf(route('work', 'workflows', 'wf=wf_1'))).toBe('wf_1')
    expect(openObjectOf(route('work', 'runs', 'run=r_1'))).toBe('r_1')
    expect(openObjectOf(route('work', 'runs', 'run='))).toBeNull()
    expect(documentObjectOf(route('config', 'repositories', 'repo=o/r'))).toBe('o/r')
    expect(documentObjectOf(route('automate', 'schedules', 'schedule=new'))).toBe('New schedule')
    expect(documentObjectOf(route('automate', 'schedules', 'schedule=sch_1'))).toBe('sch_1')
    expect(documentObjectOf(route('automate', 'approvals', 'approval=apr_1'))).toBe('apr_1')
    expect(documentObjectOf(route('automate', 'approvals', 'kind=spec'))).toBeNull()
  })
})
