/**
 * Issue 521 step 1: the workspace key's pure module. The table classifies
 * every section and tab App routes on, and throws on one it does not hold; the
 * query helpers round-trip; a workspace-scoped route may not register
 * `workspace` for its own meaning, while admin/workspaces keeps its own.
 */
import { describe, expect, it } from 'vitest'
import { SECTIONS } from '../App'
import { defineRegistry, text, REGISTRY } from '../routeParams'
import {
  WORKSPACE_KEY,
  classifiedSections,
  classifiedTabs,
  isWorkspaceScoped,
  withWorkspace,
  withoutWorkspace,
  workspaceIn,
} from '../workspaceAddress'

/** The standalone section ids App routes on beside SECTIONS (App.tsx's SUBMIT, HOME, SETTINGS, HELP, ...). */
const STANDALONE = ['submit', 'home', 'settings', 'help', 'guide', 'join', 'setup-link', 'onboarding/github/callback', 'reference']

const sorted = (xs: readonly string[]): string[] => [...xs].sort((a, b) => a.localeCompare(b))

describe('the scoped table', () => {
  it('names the key', () => {
    expect(WORKSPACE_KEY).toBe('workspace')
  })

  it('classifies every section and tab in App’s SECTIONS', () => {
    const missing: string[] = []
    for (const s of SECTIONS) {
      for (const t of s.tabs) {
        try {
          isWorkspaceScoped(s.id, t.id)
        } catch {
          missing.push(`${s.id}/${t.id}`)
        }
      }
    }
    expect(missing, 'a section or tab the table does not classify').toEqual([])
    // And nothing stale: every tab the table names is one SECTIONS has.
    for (const s of SECTIONS) {
      expect(sorted(classifiedTabs(s.id) ?? []), s.id).toEqual(sorted(s.tabs.map((t) => t.id)))
    }
  })

  it('classifies the standalone pages, and holds no section App does not route on', () => {
    for (const id of STANDALONE) expect(() => isWorkspaceScoped(id, id === 'settings' ? 'profile' : ''), id).not.toThrow()
    expect(sorted(classifiedSections())).toEqual(sorted([...SECTIONS.map((s) => s.id), ...STANDALONE]))
  })

  it('says the owner’s scoped sections are scoped', () => {
    expect(isWorkspaceScoped('overview', 'now')).toBe(true)
    expect(isWorkspaceScoped('work', 'runs')).toBe(true)
    expect(isWorkspaceScoped('work', 'new')).toBe(true)
    expect(isWorkspaceScoped('submit', '')).toBe(true)
    expect(isWorkspaceScoped('automate', 'schedules')).toBe(true)
    expect(isWorkspaceScoped('capacity', 'pools')).toBe(true)
    expect(isWorkspaceScoped('config', 'secrets')).toBe(true)
    expect(isWorkspaceScoped('voice', 'talk')).toBe(true)
  })

  it('says admin, help, settings/profile and the link pages are not scoped', () => {
    const admin = SECTIONS.find((s) => s.id === 'admin')!
    for (const t of admin.tabs) expect(isWorkspaceScoped('admin', t.id), `admin/${t.id}`).toBe(false)
    expect(isWorkspaceScoped('help', '')).toBe(false)
    expect(isWorkspaceScoped('help', 'absent-vs-zero')).toBe(false)
    expect(isWorkspaceScoped('settings', 'profile')).toBe(false)
    expect(isWorkspaceScoped('guide', 'start')).toBe(false)
    expect(isWorkspaceScoped('join', '')).toBe(false)
    expect(isWorkspaceScoped('setup-link', '')).toBe(false)
    expect(isWorkspaceScoped('onboarding/github/callback', '')).toBe(false)
  })

  it('throws on a section or tab it does not hold', () => {
    expect(() => isWorkspaceScoped('nope', '')).toThrow(/not classified/)
    expect(() => isWorkspaceScoped('work', 'nope')).toThrow(/not classified/)
    expect(() => isWorkspaceScoped('settings', 'keys')).toThrow(/not classified/)
    expect(() => isWorkspaceScoped('toString', '')).toThrow(/not classified/)
  })
})

describe('workspaceIn', () => {
  it('reads the value, with or without ?', () => {
    expect(workspaceIn('?workspace=research')).toBe('research')
    expect(workspaceIn('owner=me&workspace=research')).toBe('research')
    expect(workspaceIn('?workspace=a%20b%2Fc')).toBe('a b/c')
  })

  it('is null when absent or empty', () => {
    expect(workspaceIn('')).toBeNull()
    expect(workspaceIn('?owner=me')).toBeNull()
    expect(workspaceIn('?workspace=')).toBeNull()
    expect(workspaceIn('?workspace')).toBeNull()
  })
})

describe('withoutWorkspace', () => {
  it('removes the key and keeps every other pair in order, byte-for-byte', () => {
    expect(withoutWorkspace('?a=1&workspace=x&b=%2F+c&state=open')).toBe('?a=1&b=%2F+c&state=open')
    expect(withoutWorkspace('a=1&workspace=x')).toBe('a=1')
    expect(withoutWorkspace('?workspace=x')).toBe('')
    expect(withoutWorkspace('?workspace=')).toBe('')
    expect(withoutWorkspace('?work%73pace=x&q=1')).toBe('?q=1')
    expect(withoutWorkspace('?workspaces=1')).toBe('?workspaces=1')
    expect(withoutWorkspace('')).toBe('')
  })
})

/** A path's query, `?` included, without its fragment; '' for none. */
const queryOf = (path: string): string => {
  const beforeHash = path.split('#')[0]!
  const at = beforeHash.indexOf('?')
  return at === -1 ? '' : beforeHash.slice(at)
}

describe('withWorkspace', () => {
  it('sets workspace= as the last pair, encoded', () => {
    expect(withWorkspace('/runs', 'research')).toBe('/runs?workspace=research')
    expect(withWorkspace('/workflows/wf_1?owner=me', 'research')).toBe('/workflows/wf_1?owner=me&workspace=research')
    expect(withWorkspace('/runs', 'a b/c&d')).toBe('/runs?workspace=a%20b%2Fc%26d')
  })

  it('keeps a fragment after the query', () => {
    expect(withWorkspace('/help#top', 'x')).toBe('/help?workspace=x#top')
    expect(withWorkspace('/runs?q=1#row-3', 'x')).toBe('/runs?q=1&workspace=x#row-3')
  })

  it('replaces one already there, wherever it was', () => {
    expect(withWorkspace('/runs?workspace=old&q=1', 'new')).toBe('/runs?q=1&workspace=new')
    expect(withWorkspace('/runs?workspace=', 'new')).toBe('/runs?workspace=new')
  })

  it('removes the key for a null id', () => {
    expect(withWorkspace('/runs?workspace=old&q=1#f', null)).toBe('/runs?q=1#f')
    expect(withWorkspace('/runs?workspace=old', null)).toBe('/runs')
    expect(withWorkspace('/runs', null)).toBe('/runs')
  })

  it('round-trips with workspaceIn and withoutWorkspace', () => {
    for (const [path, id] of [
      ['/runs', 'research'],
      ['/workflows/wf_1?owner=me&state=open', 'a b/c'],
      ['/capacity/holders?pool=p%201&workspace=old#x', 'team-é'],
    ] as const) {
      const out = withWorkspace(path, id)
      expect(workspaceIn(queryOf(out))).toBe(id)
      expect(withoutWorkspace(queryOf(out))).toBe(withoutWorkspace(queryOf(path)))
    }
  })
})

describe('no workspace-scoped route registers workspace for its own meaning', () => {
  it('throws for a scoped route', () => {
    expect(() => defineRegistry({ routes: { 'work/runs': { params: { workspace: text('push') } } } })).toThrow(
      /work\/runs.*'workspace'.*workspace-scoped/,
    )
    expect(() => defineRegistry({ routes: { 'config/secrets': { open: true, params: { workspace: text('replace') } } } })).toThrow(
      /workspace-scoped/,
    )
  })

  it('lets admin/workspaces keep its own view key', () => {
    expect(() => defineRegistry({ routes: { 'admin/workspaces': { params: { workspace: text('push') } } } })).not.toThrow()
    expect(REGISTRY.spec('admin/workspaces', 'workspace')).not.toBeNull()
  })
})
