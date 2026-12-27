/**
 * THE SELECTED WORKSPACE LIVES IN THE ADDRESS (issue 521, epic 529). Every page
 * whose reads are scoped to the workspace in hand carries `?workspace=<id>`;
 * the route tree is left alone, so every existing address keeps working, and
 * a page that is not workspace-scoped (Admin, Settings › Profile, Help, the
 * guide, the join and setup links, the callbacks) carries no `workspace=`.
 *
 * This module is the pure half: which routes are scoped, and the read and
 * write of the one key over a query string or a console path. No React and no
 * `window`, like routeParams.ts.
 *
 * Naming a workspace in the address GRANTS NOTHING. The console sends it as
 * `X-Swarm-Tenant`, which only selects among the memberships the API itself
 * verifies on every request (a 403 `tenant_not_member` otherwise); per-tenant
 * isolation (CONTRACT invariant 9) is the API's, untouched by this.
 */

/** The query key naming the workspace a page is about. */
export const WORKSPACE_KEY = 'workspace'

interface Scope {
  readonly scoped: boolean
  /** Why: what the screen reads, and whether it follows the chosen tenant. */
  readonly why: string
}

/**
 * A section's classification: `all` for a section whose tail is not a tab (a
 * help topic, a guide page) or that has no tabs, so its one answer covers
 * every tail; `tabs` for a section with tabs, each named, none defaulted.
 */
type SectionScope = { readonly all: Scope } | { readonly tabs: Readonly<Record<string, Scope>> }

const OVERVIEW: Scope = { scoped: true, why: "Overview's tiles read the workspace's stats, capacity and tasks (owner, 2026-11-29)" }
const WORK: Scope = { scoped: true, why: "Work's agents, workflows, runs and timeline are the workspace's tasks (owner, 2026-11-29)" }
const SUBMIT: Scope = { scoped: true, why: 'a submission is filed in the workspace in hand, as Submit (owner, 2026-11-29)' }
const AUTOMATE: Scope = { scoped: true, why: "schedules, the pipeline and approvals are the workspace's (owner, 2026-11-29)" }
const CAPACITY: Scope = {
  scoped: true,
  why: "every Capacity figure is the calling tenant's: its pools, its holders, its slice (owner, 2026-11-29)",
}
const CONFIG: Scope = { scoped: true, why: "repositories, secrets, GitHub access, plugins and settings are the workspace's (owner, 2026-11-29)" }
const VOICE: Scope = { scoped: true, why: "voice projects, sessions and settings are the workspace's (owner, 2026-11-29)" }
const ADMIN: Scope = {
  scoped: false,
  why: 'platform pages; /admin/workspaces/<tenant> names its workspace in its PATH (owner, 2026-11-29)',
}

/**
 * THE TABLE, every section id App routes on, with no default: an id it does
 * not hold throws (`isWorkspaceScoped`), so a new section or tab cannot be
 * added unclassified. The test binds it to App's SECTIONS.
 */
const SCOPES: Readonly<Record<string, SectionScope>> = {
  overview: { tabs: { now: OVERVIEW } },
  work: {
    tabs: {
      running: WORK,
      workflows: WORK,
      runs: WORK,
      timeline: WORK,
      new: SUBMIT,
      'new-workflow': SUBMIT,
      'new-issue': SUBMIT,
    },
  },
  automate: { tabs: { schedules: AUTOMATE, pipeline: AUTOMATE, approvals: AUTOMATE, settings: AUTOMATE } },
  capacity: {
    tabs: {
      pools: CAPACITY,
      catalogue: CAPACITY,
      profiles: CAPACITY,
      holders: CAPACITY,
      'llm-providers': CAPACITY,
      'account-health': CAPACITY,
      quota: CAPACITY,
      'jev-usage': CAPACITY,
      'api-reads': {
        scoped: true,
        why: "Capacity's tab (owner's list); its rows are the reads this tab made, each under the workspace in hand",
      },
    },
  },
  config: {
    tabs: {
      github: CONFIG,
      repositories: CONFIG,
      secrets: CONFIG,
      'mcp-servers': CONFIG,
      plugins: CONFIG,
      workspace: CONFIG,
    },
  },
  admin: {
    tabs: {
      limits: ADMIN,
      'runner-sizes': ADMIN,
      tenants: ADMIN,
      counts: ADMIN,
      'platform-secrets': ADMIN,
      plugins: ADMIN,
      setup: ADMIN,
      health: ADMIN,
      people: ADMIN,
      workspaces: ADMIN,
    },
  },
  voice: { tabs: { talk: VOICE, projects: VOICE, preferences: VOICE, settings: VOICE, telemetry: VOICE } },

  // THE STANDALONE PAGES App routes on beside SECTIONS.
  submit: { all: SUBMIT },
  home: {
    all: {
      scoped: true,
      why: "Home's work lists, tiles and 'This workspace' read /v1/tasks, /v1/stats and /v1/onboarding under the chosen tenant",
    },
  },
  settings: {
    tabs: {
      profile: { scoped: false, why: "the person's own page: their profile and every workspace they are in (owner, 2026-11-29)" },
    },
  },
  help: { all: { scoped: false, why: 'static topics; reads nothing (owner, 2026-11-29)' } },
  guide: { all: { scoped: false, why: 'the user guide: static pages, reads nothing a workspace scopes' } },
  join: { all: { scoped: false, why: 'a join link asks to enter a workspace the reader is not yet in' } },
  'setup-link': { all: { scoped: false, why: "a one-time setup link names its own workspace; the reader is rarely a member" } },
  'onboarding/github/callback': {
    all: { scoped: false, why: "GitHub's callback; the install it completes names its own workspace in its state" },
  },
  reference: {
    all: { scoped: true, why: "API reads' old address, resolved to capacity/api-reads, which is scoped" },
  },
}

/** Every section id the table holds, for the test that binds it to App. */
export function classifiedSections(): readonly string[] {
  return Object.keys(SCOPES)
}

/** The tabs a section's entry names, or null for a section classified whole (`all`). Throws on an unknown id. */
export function classifiedTabs(sectionId: string): readonly string[] | null {
  const s = sectionOf(sectionId)
  return 'all' in s ? null : Object.keys(s.tabs)
}

function sectionOf(sectionId: string): SectionScope {
  if (!Object.prototype.hasOwnProperty.call(SCOPES, sectionId)) {
    throw new Error(`workspace address: section '${sectionId}' is not classified as workspace-scoped or not`)
  }
  return SCOPES[sectionId]!
}

/**
 * Whether a route's reads are scoped to the workspace in hand, so its address
 * carries `?workspace=<id>`. Throws for a section, or a tab of a tabbed
 * section, the table does not hold.
 */
export function isWorkspaceScoped(sectionId: string, tab: string): boolean {
  const s = sectionOf(sectionId)
  if ('all' in s) return s.all.scoped
  if (!Object.prototype.hasOwnProperty.call(s.tabs, tab)) {
    throw new Error(`workspace address: tab '${sectionId}/${tab}' is not classified as workspace-scoped or not`)
  }
  return s.tabs[tab]!.scoped
}

/** Whether a raw `k=v` pair's key is the workspace key (its key decoded as a query decodes it). */
function isWorkspacePair(pair: string): boolean {
  const eq = pair.indexOf('=')
  const raw = eq === -1 ? pair : pair.slice(0, eq)
  let key = raw
  try {
    key = decodeURIComponent(raw.replace(/\+/g, ' '))
  } catch {
    /* a malformed escape is not the workspace key */
  }
  return key === WORKSPACE_KEY
}

/** The pairs of a query (no leading `?`) other than the workspace key, each byte-for-byte. */
function otherPairs(query: string): string[] {
  return query.split('&').filter((p) => p !== '' && !isWorkspacePair(p))
}

/** The `workspace` value of a query string (with or without `?`), or null when absent or empty. */
export function workspaceIn(search: string): string | null {
  const v = new URLSearchParams(search.replace(/^\?/, '')).get(WORKSPACE_KEY)
  return v === null || v === '' ? null : v
}

/**
 * The query with the workspace key removed and every other pair kept, in
 * order and byte-for-byte. A leading `?` is kept when anything is left.
 */
export function withoutWorkspace(search: string): string {
  const q = search.startsWith('?') ? search.slice(1) : search
  const rest = otherPairs(q).join('&')
  if (rest === '') return ''
  return search.startsWith('?') ? `?${rest}` : rest
}

/**
 * A console path (`/runs`, `/workflows/wf_1?owner=me`, with or without a
 * fragment) with `workspace=<id>` as the LAST query pair, encoded, replacing
 * any already there. `id` null (or empty) returns the path without the key.
 */
export function withWorkspace(path: string, id: string | null): string {
  const hashAt = path.indexOf('#')
  const fragment = hashAt === -1 ? '' : path.slice(hashAt)
  const beforeHash = hashAt === -1 ? path : path.slice(0, hashAt)
  const qAt = beforeHash.indexOf('?')
  const pathname = qAt === -1 ? beforeHash : beforeHash.slice(0, qAt)
  const pairs = otherPairs(qAt === -1 ? '' : beforeHash.slice(qAt + 1))
  if (id !== null && id !== '') pairs.push(`${WORKSPACE_KEY}=${encodeURIComponent(id)}`)
  const query = pairs.length === 0 ? '' : `?${pairs.join('&')}`
  return `${pathname}${query}${fragment}`
}

/**
 * THE LINK WORKSPACE (issue 521, step 3): the workspace every in-app link to
 * a scoped page names, so a cmd-click, an "Open in new tab" (a new tab has no
 * sessionStorage pick of its own) or a copied link lands in the workspace the
 * link was drawn in. paths.ts `addressToPath` appends it; App sets it to the
 * workspace in hand (workspaceRoute.ts). Null, the default, writes every href
 * as before -- which `swarm_api.codec.agent_console_url` and the tests of a
 * screen mounted alone rely on. Module state, as fetch.ts's tenant is: the
 * hrefs are computed at render, and App sets it before its children render.
 */
let linkTo: string | null = null

/** Set (or, with null, clear) the workspace in-app links name. */
export function setLinkWorkspace(id: string | null): void {
  linkTo = id === null || id === '' ? null : id
}

/** The workspace in-app links name, or null when none is set. */
export function linkWorkspace(): string | null {
  return linkTo
}
