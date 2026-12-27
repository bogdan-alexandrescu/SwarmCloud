/**
 * LINKS NAME THE WORKSPACE THEY WERE DRAWN IN (issue 521, step 3; owner's
 * decisions 2026-11-29). `addressToPath` writes nearly every in-app href, so
 * a cmd-click, an "Open in new tab" (a new tab has no sessionStorage pick of
 * its own) and a copied link land in the workspace the link was drawn in:
 *
 *   * with no link workspace set it is BYTE-IDENTICAL to what it wrote
 *     before (the API's `agent_console_url` and hundreds of tests hold it);
 *   * with one set, every workspace-scoped address ends in `workspace=<id>`
 *     exactly once, before any fragment, and no admin, help, settings/profile,
 *     guide or join address gains it;
 *   * App strips the key before `pathToAddress`, which reads the same address
 *     as the bare path's.
 */
import { afterEach, describe, expect, it } from 'vitest'

import { addressToPath, addressToPathIn, linkPath, pathToAddress, withQuery } from '../paths'
import { hrefOf } from '../Spine'
import { EMPTY_QUERY, listHref, workflowHref } from '../workflowlist'
import { classifiedTabs, isWorkspaceScoped, linkWorkspace, setLinkWorkspace, withoutWorkspace } from '../workspaceAddress'

/** What `addressToPath(address)` wrote before this step, one row at least per section, captured from the code then. */
const BEFORE: readonly (readonly [string, string])[] = [
  ["overview/now", "/overview"],
  ["work/running", "/agents"],
  ["work/running/recent/failed?group=wf", "/agents/recent?state=failed&group=wf"],
  ["work/task/t_1", "/agents/live/t_1"],
  ["work/task/t_1/logs", "/agents/live/t_1/logs"],
  ["work/workflows", "/workflows"],
  ["work/workflows?wf=wf_1&owner=me&tab=timeline", "/workflows/wf_1/timeline?owner=me"],
  ["work/workflows?owner=me&state=failed", "/workflows?owner=me&state=failed"],
  ["work/timeline", "/timeline"],
  ["work/timeline/outcomes", "/timeline/outcomes"],
  ["work/runs", "/runs"],
  ["work/runs?run=r_1", "/runs/r_1"],
  ["work/runs?run=r_1&tab=changes&step=2", "/runs/r_1/changes?step=2"],
  ["work/new", "/submit/task"],
  ["work/new-workflow", "/submit/workflow"],
  ["work/new-issue", "/submit/issue"],
  ["submit", "/submit"],
  ["automate/schedules", "/automate/schedules"],
  ["automate/schedules?schedule=s_1&tab=runs", "/automate/schedules/s_1?tab=runs"],
  ["automate/pipeline?source=x", "/automate/pipeline?source=x"],
  ["automate/approvals?approval=a_1&kind=y", "/automate/approvals/a_1?kind=y"],
  ["automate/settings", "/automate/settings"],
  ["capacity/pools", "/capacity/pools"],
  ["capacity/profiles", "/capacity/pools/profiles"],
  ["capacity/catalogue", "/capacity/runtimes"],
  ["capacity/holders", "/capacity/holders"],
  ["capacity/llm-providers", "/capacity/llm-providers/plans"],
  ["capacity/llm-providers/api-keys", "/capacity/llm-providers/api-keys"],
  ["capacity/account-health", "/capacity/account-health"],
  ["capacity/quota", "/capacity/accounts/quota"],
  ["capacity/jev-usage", "/capacity/jev-usage"],
  ["capacity/api-reads", "/capacity/api-reads"],
  ["config/github", "/config/github"],
  ["config/repositories", "/config/repositories"],
  ["config/repositories?repo=rp_1&tab=impact&pr=4", "/config/repositories/rp_1/impact?pr=4"],
  ["config/repositories?qarun=q_1", "/qa-runs/q_1"],
  ["config/secrets", "/config/secrets"],
  ["config/mcp-servers", "/config/mcp-servers"],
  ["config/plugins", "/config/plugins"],
  ["config/plugins/pi_1", "/config/plugins/pi_1"],
  ["config/workspace", "/admin/workspaces?tab=settings"],
  ["config/workspace?part=setup", "/admin/workspaces?tab=setup"],
  ["voice/talk", "/voice/talk"],
  ["voice/projects", "/voice/projects"],
  ["voice/preferences", "/voice/preferences"],
  ["voice/settings", "/voice/settings"],
  ["voice/telemetry", "/voice/telemetry"],
  ["admin/limits", "/admin/limits"],
  ["admin/runner-sizes", "/admin/runner-sizes"],
  ["admin/tenants", "/admin/tenants"],
  ["admin/counts", "/admin/counts"],
  ["admin/platform-secrets", "/admin/platform-secrets"],
  ["admin/plugins", "/admin/plugins"],
  ["admin/plugins/add", "/admin/plugins/add"],
  ["admin/setup", "/admin/setup"],
  ["admin/health", "/admin/setup/health"],
  ["admin/people", "/admin/people"],
  ["admin/workspaces", "/admin/workspaces"],
  ["admin/workspaces/eng", "/admin/workspaces/eng"],
  ["admin/workspaces/eng?tab=roles", "/admin/workspaces/eng?tab=roles"],
  ["admin/workspaces?tab=setup", "/admin/workspaces?tab=setup"],
  ["settings/profile", "/settings/profile"],
  ["help", "/help"],
  ["help/agents", "/help/agents"],
  ["onboarding/github/callback", "/onboarding/github/callback"],
  ["reference", "/overview"],
  ["guide", "/overview"],
  ["guide/start", "/overview"],
  ["join", "/overview"],
  ["home", "/overview"],
  ["config/people", "/admin/workspaces?tab=people"],
  ["settings/workspace/secrets", "/config/secrets"],]

/** Addresses whose pages are not workspace-scoped (or that fall through to the unknown-address landing): never the key. */
const UNSCOPED = new Set([
  'admin/limits', 'admin/runner-sizes', 'admin/tenants', 'admin/counts', 'admin/platform-secrets', 'admin/plugins', 'admin/plugins/add',
  'admin/setup', 'admin/health', 'admin/people', 'admin/workspaces', 'admin/workspaces/eng', 'admin/workspaces/eng?tab=roles',
  'admin/workspaces?tab=setup', 'config/workspace', 'config/workspace?part=setup', 'config/people',
  'settings/profile', 'help', 'help/agents', 'onboarding/github/callback', 'reference', 'guide', 'guide/start', 'join', 'home',
])

const WS = 'eng-team'

function split(path: string): { pathname: string; search: string; hash: string } {
  const u = new URL(path, 'https://console.example.test')
  return { pathname: u.pathname, search: u.search, hash: u.hash }
}

function count(path: string, needle: string): number {
  return path.split(needle).length - 1
}

afterEach(() => setLinkWorkspace(null))

describe('with no link workspace set', () => {
  it('is null by default', () => {
    expect(linkWorkspace()).toBeNull()
  })

  it('addressToPath is byte-identical to before for every row', () => {
    for (const [address, path] of BEFORE) expect(addressToPath(address), address).toBe(path)
    // MUTATION: append the key unconditionally -> every row above fails.
    expect(addressToPath('work/task/t_1', 'recent')).toBe('/agents/recent/t_1')
  })

  it('covers every section and standalone page', () => {
    const heads = new Set(BEFORE.map(([a]) => a.split(/[/?]/)[0]))
    for (const h of ['overview', 'work', 'submit', 'automate', 'capacity', 'config', 'voice', 'admin', 'settings', 'help', 'guide', 'join', 'home', 'reference', 'onboarding']) {
      expect(heads.has(h), h).toBe(true)
    }
  })
})

describe('with a link workspace set', () => {
  it('every scoped address ends in workspace=<id> exactly once; no unscoped one gains it', () => {
    setLinkWorkspace(WS)
    for (const [address, bare] of BEFORE) {
      const path = addressToPath(address)
      if (UNSCOPED.has(address)) {
        expect(path, address).toBe(bare)
        continue
      }
      expect(count(path, 'workspace='), address).toBe(1)
      expect(path.endsWith(`workspace=${WS}`), `${address} -> ${path}`).toBe(true)
      // Everything else is what it was: the key is the last pair, added to the bare path.
      expect(path, address).toBe(`${bare}${bare.includes('?') ? '&' : '?'}workspace=${WS}`)
    }
  })

  it('an agent path, a workflow with filters and a path with a fragment', () => {
    setLinkWorkspace(WS)
    expect(addressToPath('work/task/t_1/logs', 'recent')).toBe(`/agents/recent/t_1/logs?workspace=${WS}`)
    expect(addressToPath('work/workflows?wf=wf_1&owner=me&tab=timeline')).toBe(`/workflows/wf_1/timeline?owner=me&workspace=${WS}`)
    expect(addressToPath('work/workflows?owner=me&state=failed')).toBe(`/workflows?owner=me&state=failed&workspace=${WS}`)
    // The key is the query's last pair, before the fragment.
    expect(addressToPath('automate/pipeline?source=x#later')).toBe(`/automate/pipeline?source=x&workspace=${WS}#later`)
  })

  it('an id is encoded', () => {
    setLinkWorkspace('a b&c')
    expect(addressToPath('work/runs')).toBe('/runs?workspace=a%20b%26c')
  })

  it('clearing it restores the bare hrefs', () => {
    setLinkWorkspace(WS)
    setLinkWorkspace(null)
    for (const [address, path] of BEFORE) expect(addressToPath(address), address).toBe(path)
  })

  it('the App-stripped path reads back as the bare path does', () => {
    setLinkWorkspace(WS)
    for (const [address, bare] of BEFORE) {
      const named = split(addressToPath(address))
      const plain = split(bare)
      expect(withoutWorkspace(named.search), address).toBe(plain.search)
      expect(pathToAddress(named.pathname, withoutWorkspace(named.search), named.hash), address).toEqual(pathToAddress(plain.pathname, plain.search, plain.hash))
    }
  })
})

describe("paths.ts's one tab per head", () => {
  it('every tab of a tabbed section is classified alike, so one answers for the path head', () => {
    for (const section of ['overview', 'work', 'automate', 'capacity', 'config', 'voice', 'admin', 'settings']) {
      const tabs = classifiedTabs(section) ?? []
      // MUTATION: classify one Config tab unscoped -> /config/... links would name a workspace it does not scope.
      expect(new Set(tabs.map((t) => isWorkspaceScoped(section, t))).size, section).toBe(1)
    }
  })
})

describe('addressToPathIn: a link that names its own workspace', () => {
  it('names the given one on a scoped page, whatever the link workspace', () => {
    setLinkWorkspace(WS)
    expect(addressToPathIn('config/github', 'ops')).toBe('/config/github?workspace=ops')
    expect(addressToPathIn('config/repositories?repo=rp_1&tab=impact&pr=4', 'ops')).toBe('/config/repositories/rp_1/impact?pr=4&workspace=ops')
    setLinkWorkspace(null)
    expect(addressToPathIn('config/secrets', 'ops')).toBe('/config/secrets?workspace=ops')
  })

  it('adds nothing to a page that is not scoped', () => {
    expect(addressToPathIn('admin/workspaces/ops', 'ops')).toBe('/admin/workspaces/ops')
    expect(addressToPathIn('help', 'ops')).toBe('/help')
  })
})

describe('withQuery: a caller adding its own pairs to a written path', () => {
  it('keeps the workspace last and the path byte for byte without one', () => {
    expect(withQuery('/capacity/holders', 'pool=x')).toBe('/capacity/holders?pool=x')
    expect(withQuery('/capacity/holders?a=1', 'pool=x')).toBe('/capacity/holders?a=1&pool=x')
    expect(withQuery('/capacity/holders', '')).toBe('/capacity/holders')
    // MUTATION: `${path}?${query}` -> '/capacity/holders?workspace=eng?pool=x' and this fails.
    expect(withQuery('/capacity/holders?workspace=eng', 'pool=x')).toBe('/capacity/holders?pool=x&workspace=eng')
    expect(withQuery('/agents/live/t_1/browser?workspace=eng', 'theater=1&wf=w')).toBe('/agents/live/t_1/browser?theater=1&wf=w&workspace=eng')
    expect(withQuery('/automate/pipeline?workspace=eng#later', 'source=x')).toBe('/automate/pipeline?source=x&workspace=eng#later')
  })
})

describe('linkPath: a path a screen writes itself', () => {
  // The review of issue 521 found run and workflow rows, Overview's tiles,
  // Timeline's tabs and Home written as literal hrefs that named no workspace.
  const SCOPED = ['/', '/runs/r_1', '/workflows/wf_1', '/agents/waiting', '/agents/recent/t_1/attempts', '/timeline', '/timeline/outcomes?range=7d', '/capacity/pools', '/config/secrets', '/overview']
  const UNSCOPED = ['/admin/limits', '/help', '/settings/profile']

  it('is unchanged with no link workspace set', () => {
    for (const p of [...SCOPED, ...UNSCOPED]) expect(linkPath(p)).toBe(p)
  })

  it('names the link workspace once on a scoped page, last, and never on an unscoped one', () => {
    setLinkWorkspace(WS)
    expect(linkPath('/runs/r_1')).toBe(`/runs/r_1?workspace=${WS}`)
    expect(linkPath('/timeline/outcomes?range=7d')).toBe(`/timeline/outcomes?range=7d&workspace=${WS}`)
    expect(linkPath('/')).toBe(`/?workspace=${WS}`)
    for (const p of SCOPED) expect(linkPath(p).split('workspace=').length - 1).toBe(1)
    for (const p of UNSCOPED) expect(linkPath(p)).toBe(p)
  })

  it("Home's spine link and the Workflows list's hrefs name it", () => {
    expect(hrefOf('home')).toBe('/')
    expect(listHref(EMPTY_QUERY)).toBe('/workflows')
    setLinkWorkspace(WS)
    expect(hrefOf('home')).toBe(`/?workspace=${WS}`)
    expect(listHref(EMPTY_QUERY)).toBe(`/workflows?workspace=${WS}`)
    expect(workflowHref('wf_1', EMPTY_QUERY, 'table')).toBe(`/workflows/wf_1/table?workspace=${WS}`)
  })
})
