/**
 * WHAT YOU ARE LOOKING AT LIVES IN THE URL (issue 520, epic 529). The one
 * registry of the query keys each route carries, and the pure read, write and
 * split over a route's `view` (the query App keeps on its route). No React and
 * no `window` here: `useRouteParam` (routeParam.tsx) is the hook over this, and
 * modules that are not components read through `readParam` / `readParams`.
 *
 * A route is keyed `<sectionId>/<tab>`, as App's sections and tabs name it.
 * Each key it carries has a parser (the address's string to a value, or null
 * for a value it will not take, which reads as the fallback), a fallback, and
 * its history kind: `push` for a tab, a sub-tab or an opened item, so Back
 * undoes it; `replace` for typing, a filter, a sort or paging, so Back leaves
 * the page instead of stepping through every keystroke.
 *
 * A CLOSED route carries its registered keys and no other: `splitQuery` keeps
 * them, in registry order (the order the address is written in), and reports
 * every other pair so the page can say 'Ignored x=y' rather than drop it
 * silently. An OPEN route is one whose whole query rides in `view` today: its
 * unknown keys pass through untouched, and the keys it declares are the ones
 * its screens can be seen to read.
 */

import { WORKSPACE_KEY, isWorkspaceScoped } from './workspaceAddress'

export type HistoryKind = 'push' | 'replace'

/** One query key's reading: string to value (null: not a value it takes), its fallback and its history kind. */
export interface ParamSpec<T = unknown> {
  readonly parse: (raw: string) => T | null
  readonly fallback: T
  readonly history: HistoryKind
  /**
   * A page key spelled like a reserved key (only `state`, a board's state
   * filter): set to say so on purpose. Without it, registering a reserved key
   * throws.
   */
  readonly sharesReservedName?: true
}

export interface RouteSpec {
  /** Unknown keys pass through untouched (the route's whole query rides in `view`). */
  readonly open?: true
  /** The keys, in the order the address writes them. */
  readonly params: Readonly<Record<string, ParamSpec<unknown>>>
}

/**
 * THE SIGN-IN, OAUTH AND ONE-TIME LINK KEYS, which stay outside this helper:
 * an OAuth callback's `code`, `state` and `error`, a key or secrets link's
 * one-time `t`, and the setup link's token (`setup_token`; the link itself
 * carries it as a path segment). App reads them off the bar once, before its
 * normalise effect, and they never reach a route, storage or a log. So the
 * helper refuses to register, read or write one (it throws), and `splitQuery`
 * drops one without echoing it into a notice, where a token would be shown.
 * The join link's code rides in the fragment, which no query key reaches.
 */
export const RESERVED_KEYS: readonly string[] = ['code', 'state', 't', 'error', 'setup_token']

/** The one reserved key a page may also use, on purpose, for its own meaning (a board's state filter). */
const SHAREABLE_RESERVED = 'state'

/**
 * THE SHARED COMPONENTS' PREFIXES. A component drawn on several pages keeps
 * its keys under its own prefix, written `<prefix>.<name>` (the separator is
 * `.`), so it cannot clash with the page's own keys: `tab=runs&agent.tab=logs`.
 * No page key may start with one of these (registering one throws). What of
 * each component's state moves under its prefix is the area issues' work; the
 * namespace is reserved from the start.
 */
export const SHARED_PREFIXES = {
  /** The agent inspector: an agent's panes, opened from more than one list. */
  agent: 'agent inspector',
  /** The diff viewer: a change's files, drawn wherever a diff is shown. */
  diff: 'diff viewer',
  /** The checkpoint browser: a checkpoint's files, drawn wherever checkpoints are listed. */
  ckpt: 'checkpoint browser',
} as const

export type SharedPrefix = keyof typeof SHARED_PREFIXES

/** The separator between a shared component's prefix and its key. */
export const PREFIX_SEPARATOR = '.'

// ---------------------------------------------------------------- parsers

/** Any non-empty string; fallback null. */
export function text(history: HistoryKind, opts: { sharesReservedName?: true } = {}): ParamSpec<string | null> {
  return { parse: (raw) => (raw === '' ? null : raw), fallback: null, history, ...opts }
}

/** One of `values`; anything else reads as `fallback`. */
export function oneOf<T extends string>(values: readonly T[], fallback: T, history: HistoryKind): ParamSpec<T> {
  return { parse: (raw) => ((values as readonly string[]).includes(raw) ? (raw as T) : null), fallback, history }
}

/** One of `values`; anything else, or absent, reads as null (none named). */
export function oneOfOrNone<T extends string>(values: readonly T[], history: HistoryKind): ParamSpec<T | null> {
  return { parse: (raw) => ((values as readonly string[]).includes(raw) ? (raw as T) : null), fallback: null, history }
}

/** `1` is on; anything else, or absent, off. */
export function flag(history: HistoryKind): ParamSpec<boolean> {
  return { parse: (raw) => (raw === '1' ? true : null), fallback: false, history }
}

// ---------------------------------------------------------------- the registry

/** A plugin page's tabs (PluginDetail.tsx, ConfigPlugins.tsx), its `?tab=` values. */
export const PLUGIN_PAGE_TABS = ['overview', 'settings', 'versions', 'usage'] as const
export type PluginPageTab = (typeof PLUGIN_PAGE_TABS)[number]
/** Config › Plugins' catalogue filter, its `?filter=` values (`all`: absent). */
export const PLUGIN_FILTERS = ['all', 'built_in', 'platform', 'workspace'] as const
export type PluginFilter = (typeof PLUGIN_FILTERS)[number]
/** Admin › Plugins' catalogue filter (AdminPlugins.tsx's card scopes), its `?scope=` values (`all`: absent). */
export const ADMIN_PLUGIN_SCOPES = ['all', 'builtin', 'platform', 'workspace'] as const
export type AdminPluginScope = (typeof ADMIN_PLUGIN_SCOPES)[number]
/** Admin › Workspaces' list order, its `?order=` values (`behind`, Furthest behind first: absent). */
export const WORKSPACES_ORDERS = ['behind', 'name'] as const
export type WorkspacesOrderKey = (typeof WORKSPACES_ORDERS)[number]
/** GitHub access' tabs as `?view=` names them: Choose repositories; Connection is the bare path. */
export const GITHUB_ACCESS_VIEWS = ['choose'] as const
export type GitHubAccessView = (typeof GITHUB_ACCESS_VIEWS)[number]
/** The repository chooser's Show filter, its `?only=` values (`all`: absent). */
export const GITHUB_CHOOSER_ONLY = ['all', 'chosen'] as const
export type GitHubChooserOnly = (typeof GITHUB_CHOOSER_ONLY)[number]
/**
 * Voice it › Telemetry's day-chart range, its `?range=` values (`30d`: absent).
 * Thirty days is the default because it is the range the page opened on before
 * it was on the address, so a bare /voice/telemetry draws what it always drew.
 */
export const VOICE_RANGES = ['7d', '30d', '90d'] as const
export type VoiceRange = (typeof VOICE_RANGES)[number]
/**
 * Voice it › Telemetry's day-chart metric, its `?metric=` values (`minutes`:
 * absent). Minutes talked is the default because it is the chart's first
 * metric and the one the page drew before it was on the address.
 */
export const VOICE_DAY_METRICS = ['minutes', 'cost', 'utterances', 'p90', 'stockouts'] as const
export type VoiceDayMetric = (typeof VOICE_DAY_METRICS)[number]
/** Voice it › Telemetry's open trace turn, its `?open=` value: a turn's number, from 1; null for anything else. */
export const traceTurn = (raw: string): number | null => (/^[1-9]\d*$/.test(raw) ? Number(raw) : null)

/** A repository Graph's views, its `?view=` values (`modules`: absent). */
export const REPO_GRAPH_VIEWS = ['modules', 'calls', 'tests'] as const
export type RepoGraphView = (typeof REPO_GRAPH_VIEWS)[number]
/** The Graph's colouring, its `?colour=` values (`hot-spots`: absent). */
export const REPO_GRAPH_COLOURS = ['hot-spots', 'test-reach'] as const
export type RepoGraphColour = (typeof REPO_GRAPH_COLOURS)[number]
/** The call graph's direction, its `?dir=` values (`both`: absent). */
export const REPO_GRAPH_DIRECTIONS = ['both', 'callers', 'callees'] as const
export type RepoGraphDirection = (typeof REPO_GRAPH_DIRECTIONS)[number]
/** The legend's heat bands, `?heat=` a comma list of the hidden ones. */
export const REPO_GRAPH_HEATS = ['hot', 'warm', 'cool', 'unmeasured'] as const
export type RepoGraphHeat = (typeof REPO_GRAPH_HEATS)[number]
/** The canvas card's drawing, its `?drawing=` values (absent: the one this browser remembers). */
export const REPO_GRAPH_DRAWINGS = ['structure', 'network'] as const
export type RepoGraphDrawing = (typeof REPO_GRAPH_DRAWINGS)[number]

/** `?heat=`: hidden bands, each one of REPO_GRAPH_HEATS; null for any other word. */
export function repoGraphHeats(raw: string): RepoGraphHeat[] | null {
  const parts = raw.split(',')
  return parts.length > 0 && parts.every((h) => (REPO_GRAPH_HEATS as readonly string[]).includes(h)) ? (parts as RepoGraphHeat[]) : null
}

/** `?zoom=k,tx,ty`: the canvas's scale (0.4..4, zoomAbout's bound) and pan; null for anything else. */
export function repoGraphZoom(raw: string): { k: number; tx: number; ty: number } | null {
  const m = /^(\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)$/.exec(raw)
  if (m === null) return null
  const k = Number(m[1])
  return k >= 0.4 && k <= 4 ? { k, tx: Number(m[2]), ty: Number(m[3]) } : null
}


/** THE REGISTRY, keyed `<sectionId>/<tab>`: each route's keys, in the order canonical writes them. */
export const ROUTE_PARAMS = {
  // THE ROW A LINK NAMED on Pool limits (the Tenants roster's Enforced figure).
  // Its 'filter pools' text (issue 527), typed in place.
  'admin/limits': { params: { pool: text('push'), q: text('replace') } },
  // Platform people (issue 527): the grid's workspace filter (the address
  // wins over the device's stored choice), the person whose Manage drawer is
  // open (an opened item Back closes), and 'Find a person', typed in place.
  // Admin is not workspace-scoped, so `workspace` is this page's own key.
  'admin/people': { params: { workspace: text('replace'), person: text('push'), q: text('replace') } },
  // Admin › Setup's checklist step picked (issue 527), a step Back undoes.
  'admin/setup': { params: { step: text('push') } },
  // VOICE IT (issue 528). Telemetry's picked session is an opened item, so
  // Back closes it (push); the trace's open turn, the day chart's range and
  // its metric are written in place (replace). Talk keeps the project it was
  // opened on (replace: the conversation is the page, not a step). Settings,
  // Projects and Preferences carry nothing, so a key on them is said and dropped.
  'voice/telemetry': {
    params: {
      s: text('push'),
      open: text('replace'),
      range: oneOf<VoiceRange>(VOICE_RANGES, '30d', 'replace'),
      metric: oneOf<VoiceDayMetric>(VOICE_DAY_METRICS, 'minutes', 'replace'),
    },
  },
  'voice/talk': { params: { project: text('replace') } },
  // One schedule, its tab and its editor; the All tenants scope; New
  // schedule's preselected type; the proposes-only filter.
  'automate/schedules': {
    params: {
      schedule: text('push'),
      tab: text('push'),
      edit: flag('push'),
      scope: oneOf<'mine' | 'all'>(['mine', 'all'], 'mine', 'replace'),
      type: text('push'),
      proposes: flag('replace'),
      // The list's state-word filter, the Firings view and page, and the
      // history timeline's page (issue 524): written in place.
      state: text('replace', { sharesReservedName: true }),
      firings: oneOf<'table' | 'timeline'>(['table', 'timeline'], 'table', 'replace'),
      page: text('replace'),
      hpage: text('replace'),
    },
  },
  // One inbox item, the kind filter, and the Pipeline board it was opened from with that board's filters.
  'automate/approvals': {
    params: {
      approval: text('push'),
      kind: text('replace'),
      from: text('push'),
      source: text('replace'),
      state: text('replace', { sharesReservedName: true }),
      waits: text('replace'),
    },
  },
  // The Pipeline board's filters, and the stage a phone shows (one at a time).
  'automate/pipeline': {
    params: { source: text('replace'), state: text('replace', { sharesReservedName: true }), waits: text('replace'), stage: text('replace') },
  },
  // GitHub access' Choose repositories tab (any other view opens Connection,
  // said once), the owner picked there, and its repository list's search,
  // page and All | Chosen filter (issue 526).
  'config/github': {
    params: {
      view: oneOfOrNone<GitHubAccessView>(GITHUB_ACCESS_VIEWS, 'push'),
      owner: text('replace'),
      q: text('replace'),
      page: { parse: (raw: string) => (/^[1-9]\d{0,4}$/.test(raw) ? Number(raw) : null), fallback: 1, history: 'replace' as const },
      only: oneOf<GitHubChooserOnly>(GITHUB_CHOOSER_ONLY, 'all', 'replace'),
    },
  },
  // A Pools row a link named; Holders filtered by pool and tenant.
  'capacity/pools': { params: { pool: text('push') } },
  'capacity/holders': { params: { pool: text('replace'), tenant: text('replace') } },
  // LLM providers' chosen plan (its Manage sheet). Plans draws no Table /
  // Timeline view, so a `view` is not carried: 'Ignored view=timeline'.
  'capacity/llm-providers': { params: { account: text('push') } },
  // Account health's phone sub-tab (Incidents or Accounts) and its picked swimlane event.
  'capacity/account-health': {
    params: { view: oneOf<'incidents' | 'accounts'>(['incidents', 'accounts'], 'incidents', 'push'), event: text('push') },
  },
  // API reads' failures-only filter.
  'capacity/api-reads': { params: { failed: flag('replace') } },

  // WORK › SUBMIT's forms (issue 523), closed: the issue a link hands Submit
  // from a GitHub issue (`owner/repo#N`, read on mount: the preview loads,
  // nothing is submitted), and the runner profile and repository handed to
  // Start an agent. The prompt never rides in the address.
  'work/new-issue': { params: { issue: text('push') } },
  'work/new': { params: { profile: text('replace'), repo: text('replace') } },

  // OPEN ROUTES: the whole query rides in `view` today. Declared are the keys
  // their screens read (lanes.ts, outcomes.ts, workflowlist.ts, Runs.tsx,
  // Repositories.tsx, paths.ts' secretsLinkView, workspacePaths.ts, App's
  // pluginPageOf); anything else passes through.
  'work/timeline': {
    open: true,
    params: {
      lane: text('push'),
      wf: text('push'),
      span: text('replace'),
      since: text('replace'),
      until: text('replace'),
      back: text('replace'),
      by: text('replace'),
      kind: text('replace'),
      profile: text('replace'),
      state: text('replace', { sharesReservedName: true }),
      // TIMELINE › OUTCOMES (outcomes.ts parseView, issue 523): a figure's or a
      // Reliability cell's rows are an opened list, so Back closes it; the
      // rest are the ledger's filters, replaced in place.
      rows: text('push'),
      at: text('push'),
      rows_key: text('push'),
      bucket: text('replace'),
      group: text('replace'),
      scope: text('replace'),
      tenant: text('replace'),
      exclude_tenant: text('replace'),
      submitted_by: text('replace'),
      table: text('replace'),
    },
  },
  'work/workflows': {
    open: true,
    params: {
      wf: text('push'),
      tab: text('push'),
      q: text('replace'),
      owner: text('replace'),
      profile: text('replace'),
      stage: text('replace'),
      state: text('replace', { sharesReservedName: true }),
      stepstate: text('replace'),
      sort: text('replace'),
      // The Changes tab's step filter and opened file (WorkflowChanges.tsx).
      step: text('replace'),
      file: text('push'),
      // The step picked on a workflow's grid or table, and the workflow a list
      // row opened in the inspector: opened items (issue 523).
      pick: text('push'),
      open: text('push'),
      // 'Load 100 older' pages read again on a reload: paging replaces.
      older: text('replace'),
    },
  },
  'work/runs': {
    open: true,
    params: {
      run: text('push'),
      tab: text('push'),
      q: text('replace'),
      state: text('replace', { sharesReservedName: true }),
      // A run's Changes tab: its step filter and opened file.
      step: text('replace'),
      file: text('push'),
      // The plugin interview's two full pages (interviewPaths.ts).
      interview: text('push'),
      proposal: text('push'),
      // 'Show older runs' pages read again on a reload: paging replaces.
      older: text('replace'),
    },
  },
  'config/repositories': {
    open: true,
    params: {
      repo: text('push'),
      repository: text('push'),
      tab: text('push'),
      view: text('push'),
      pr: text('push'),
      // Impact's asked commit, the Graph's picked module and symbol (issue
      // 526 rows 15 and 18): opened items, so Back undoes them.
      commit: text('push'),
      node: text('push'),
      symbol: text('push'),
      q: text('replace'),
      page: text('replace'),
      // The Graph's view options (row 21), the drawing (row 22) and the Test
      // map's path lookup (row 24): written in place, one replace per change.
      colour: oneOf<RepoGraphColour>(REPO_GRAPH_COLOURS, 'hot-spots', 'replace'),
      cluster: oneOf<'on' | 'off'>(['on', 'off'], 'on', 'replace'),
      open: { parse: (raw: string) => (raw === '' ? null : raw.split(',').filter((c) => c !== '')), fallback: [] as string[], history: 'replace' as const },
      depth: { parse: (raw: string) => (/^[1-6]$/.test(raw) ? Number(raw) : null), fallback: 2, history: 'replace' as const },
      dir: oneOf<RepoGraphDirection>(REPO_GRAPH_DIRECTIONS, 'both', 'replace'),
      heat: { parse: (raw: string) => repoGraphHeats(raw), fallback: [] as RepoGraphHeat[], history: 'replace' as const },
      hide: { parse: (raw: string) => (raw === '' ? null : raw.split(',').filter((c) => c !== '')), fallback: [] as string[], history: 'replace' as const },
      zoom: { parse: (raw: string) => repoGraphZoom(raw), fallback: null, history: 'replace' as const },
      drawing: oneOfOrNone<RepoGraphDrawing>(REPO_GRAPH_DRAWINGS, 'replace'),
      path: text('replace'),
      // One QA dispatch's run page (`/qa-runs/<group_id>`).
      qarun: text('push'),
      // The environment picked on that run page (issue 523).
      env: text('push'),
    },
  },
  'config/secrets': {
    open: true,
    params: {
      scope: text('replace'),
      repo: text('replace'),
      dest: text('replace'),
      action: text('push'),
      name: text('push'),
      env: text('push'),
      runner_key: text('push'),
      key: text('push'),
      add: text('push'),
      consumer: text('replace'),
      view: text('push'),
      // Add a secret's wizard step, beside `add=secret`, written in place (issue 526).
      step: text('replace'),
    },
  },
  // Help's search across every topic, and the user guide's title search (issue 526), typed in place.
  help: { params: { q: text('replace') } },
  guide: { params: { q: text('replace') } },
  // One registered MCP server, its row picked (issue 526).
  'config/mcp-servers': { params: { server: text('push') } },
  'config/workspace': { open: true, params: { part: text('push'), tab: text('push') } },
  // One workspace's page and its tab, pushed; and the list's order (issue
  // 527), written in place, Furthest behind first the bare address.
  'admin/workspaces': {
    open: true,
    params: { workspace: text('push'), tab: text('push'), order: oneOf<WorkspacesOrderKey>(WORKSPACES_ORDERS, 'behind', 'replace') },
  },
  // A plugin catalogue's pages (issue 526): Add plugin (`part=add`, both
  // catalogues), one plugin and its page's tab, opened items Back undoes; and
  // Config's catalogue filter, written in place; Admin's catalogue filter
  // (`scope`, issue 527) the same way.
  'admin/plugins': {
    open: true,
    params: {
      part: text('push'),
      plugin: text('push'),
      tab: oneOfOrNone<PluginPageTab>(PLUGIN_PAGE_TABS, 'push'),
      scope: oneOf<AdminPluginScope>(ADMIN_PLUGIN_SCOPES, 'all', 'replace'),
    },
  },
  'config/plugins': {
    open: true,
    params: {
      part: text('push'),
      plugin: text('push'),
      tab: oneOfOrNone<PluginPageTab>(PLUGIN_PAGE_TABS, 'push'),
      filter: oneOf<PluginFilter>(PLUGIN_FILTERS, 'all', 'replace'),
    },
  },
  // WORK › AGENTS (issue 522): the list's and an open agent's query, one view
  // on both. The Browser pane's theater and the workflow it follows; the
  // theater's side tab, replay segment and position (`at`, in seconds: `t` is
  // the one-time link's key); the list's filters and sort (agentRoute.tsx
  // LIST_KEYS, carried into an opened agent); the artifact viewer's mode and
  // a pane's window offset. The list's tab, Recent state and toggles are the
  // path and `list` (agentlist.ts), not these.
  'work/running': {
    open: true,
    params: {
      theater: flag('push'),
      wf: text('push'),
      // Absent: the theater's own default (Hand-off while one is asked for, else Timeline).
      side: oneOfOrNone<'handoff' | 'timeline' | 'logs'>(['handoff', 'timeline', 'logs'], 'push'),
      replay: text('replace'),
      at: text('replace'),
      profile: text('replace'),
      q: text('replace'),
      owner: text('replace'),
      sort: oneOfOrNone<'started-desc' | 'started-asc' | 'spent'>(['started-desc', 'started-asc', 'spent'], 'replace'),
      only: text('replace'),
      needs: text('replace'),
      mode: text('replace'),
      offset: text('replace'),
    },
  },
} as const satisfies Record<string, RouteSpec>

/** The shared components' keys, by prefix; registered as each area issue moves its state here. */
export const SHARED_PARAMS: { readonly [P in SharedPrefix]: Readonly<Record<string, ParamSpec<unknown>>> } = {
  // The inspector's Logs pane (issue 522): the stream and attempt shown (a
  // link opens one attempt's logs), its search text and from-start window.
  agent: { stream: text('push'), attempt: text('push'), q: text('replace'), from: text('replace') },
  // The diff viewer: unified or split (absent: the reader's stored choice), its file filter and Find.
  diff: {
    view: oneOfOrNone<'unified' | 'split'>(['unified', 'split'], 'replace'),
    filter: text('replace'),
    find: text('replace'),
  },
  // The checkpoint browser: the checkpoint open, and the file open in it (Back closes the file).
  ckpt: { open: text('push'), file: text('push') },
}

type Routes = typeof ROUTE_PARAMS
export type RouteKey = keyof Routes
type ValueOf<S> = S extends ParamSpec<infer T> ? T : never
/** The typed values of a registered route's keys. */
export type RouteValues<K extends RouteKey> = { -readonly [N in keyof Routes[K]['params']]: ValueOf<Routes[K]['params'][N]> }

function isReserved(name: string): boolean {
  return RESERVED_KEYS.includes(name)
}

function refuseReserved(name: string): void {
  if (isReserved(name)) throw new Error(`route params: '${name}' is a reserved sign-in or one-time link key`)
}

/** A reserved key throws, except `state` on a route that registers it as its own filter. */
export function refuseOnRoute(routeKey: string, name: string): void {
  if (name === SHAREABLE_RESERVED && REGISTRY.spec(routeKey, name)?.sharesReservedName === true) return
  refuseReserved(name)
}

function prefixOf(name: string): string | null {
  const at = name.indexOf(PREFIX_SEPARATOR)
  return at === -1 ? null : name.slice(0, at)
}

function isSharedPrefix(p: string): p is SharedPrefix {
  return Object.prototype.hasOwnProperty.call(SHARED_PREFIXES, p)
}

export interface Registry {
  /** The keys a route carries, in the order canonical writes them; [] for a route it does not know. */
  routeKeys(routeKey: string): readonly string[]
  /** Whether a route's unknown keys pass through. */
  isOpen(routeKey: string): boolean
  /** A key's spec on a route (a page key, or a registered `<prefix>.<name>`), or null. */
  spec(routeKey: string, name: string): ParamSpec<unknown> | null
  /** `query` cut to what the route carries, and every other pair (reserved keys are dropped from both). */
  splitQuery(routeKey: string, query: string): { kept: string; ignored: Array<[string, string]> }
}

type SharedDef = Readonly<Partial<Record<string, Readonly<Record<string, ParamSpec<unknown>>>>>>

/**
 * `workspace` on a workspace-scoped route (issue 521): the console's own key
 * there, naming the workspace the page is about (workspaceAddress.ts), so no
 * such route may register it for a meaning of its own. Admin is not
 * workspace-scoped, so `admin/workspaces` keeps its own `workspace` view key.
 * Not a RESERVED_KEY: those are secrets that are never echoed; this one is.
 */
function refuseWorkspaceKey(route: string, name: string): void {
  if (name !== WORKSPACE_KEY) return
  const at = route.indexOf('/')
  const sectionId = at === -1 ? route : route.slice(0, at)
  const tab = at === -1 ? '' : route.slice(at + 1)
  if (isWorkspaceScoped(sectionId, tab)) {
    throw new Error(
      `route params: ${route} registers '${name}', the key naming the workspace on every workspace-scoped route`,
    )
  }
}

/** One page key's checks: not reserved (bar `state` marked so), not `workspace` on a scoped route, no shared prefix, no separator. */
function checkPageKey(route: string, name: string, s: ParamSpec<unknown>): void {
  if (isReserved(name) && !(name === SHAREABLE_RESERVED && s.sharesReservedName === true)) {
    throw new Error(`route params: ${route} registers '${name}', a reserved sign-in or one-time link key`)
  }
  refuseWorkspaceKey(route, name)
  const p = Object.keys(SHARED_PREFIXES).find((prefix) => name.startsWith(prefix))
  if (p !== undefined) throw new Error(`route params: ${route}'s key '${name}' starts with the shared prefix '${p}'`)
  if (name.includes(PREFIX_SEPARATOR)) throw new Error(`route params: ${route}'s key '${name}' holds the prefix separator`)
}

/** One shared component's keys: a prefix it holds, and keys neither reserved nor holding the separator. */
function checkShared(p: string, params: Readonly<Record<string, ParamSpec<unknown>>> | undefined): void {
  if (!isSharedPrefix(p)) throw new Error(`route params: '${p}' is not a shared component's prefix`)
  for (const name of Object.keys(params ?? {})) {
    refuseReserved(name)
    if (name === '' || name.includes(PREFIX_SEPARATOR)) throw new Error(`route params: bad shared key '${p}' '${name}'`)
  }
}

/** A key the route may carry at all: not reserved, bar `state` the route registers as its own. */
function allowedOn(route: RouteSpec | undefined, k: string): boolean {
  return !isReserved(k) || (k === SHAREABLE_RESERVED && route?.params[k]?.sharesReservedName === true)
}

/** A closed route's query: its keys in registry order, then registered shared keys; every other pair reported. */
function splitClosed(
  route: RouteSpec | undefined,
  sharedSpec: (name: string) => ParamSpec<unknown> | null,
  from: URLSearchParams,
): { kept: string; ignored: Array<[string, string]> } {
  const kept = new URLSearchParams()
  const keys = route === undefined ? [] : Object.keys(route.params)
  for (const k of keys) {
    const v = from.get(k)
    if (v) kept.set(k, v)
  }
  const ignored: Array<[string, string]> = []
  const sharedKept = new URLSearchParams()
  for (const [k, v] of from) {
    if (keys.includes(k) || !allowedOn(route, k)) continue
    if (sharedSpec(k) === null) ignored.push([k, v])
    else if (v && !sharedKept.has(k)) sharedKept.set(k, v)
  }
  for (const [k, v] of sharedKept) kept.set(k, v)
  return { kept: kept.toString(), ignored }
}

function split(
  route: RouteSpec | undefined,
  sharedSpec: (name: string) => ParamSpec<unknown> | null,
  query: string,
): { kept: string; ignored: Array<[string, string]> } {
  const from = new URLSearchParams(query.replace(/^\?/, ''))
  if (route?.open !== true) return splitClosed(route, sharedSpec, from)
  const kept = new URLSearchParams()
  for (const [k, v] of from) if (allowedOn(route, k)) kept.append(k, v)
  return { kept: kept.toString(), ignored: [] }
}

/**
 * Build and check a registry. Throws on a reserved key (unless it is `state`
 * marked `sharesReservedName`), `workspace` on a workspace-scoped route, a
 * page key that starts with a shared prefix, a prefix no shared component
 * holds, or a shared key with a separator in it.
 * The console's own registry is built at module load, so a bad entry fails
 * the first import.
 */
export function defineRegistry(def: { routes: Readonly<Record<string, RouteSpec>>; shared?: SharedDef }): Registry {
  for (const [route, r] of Object.entries(def.routes)) {
    for (const [name, s] of Object.entries(r.params)) checkPageKey(route, name, s)
  }
  const shared = def.shared ?? {}
  for (const [p, params] of Object.entries(shared)) checkShared(p, params)

  const sharedSpec = (name: string): ParamSpec<unknown> | null => {
    const p = prefixOf(name)
    if (p === null) return null
    return shared[p]?.[name.slice(p.length + 1)] ?? null
  }
  const routeKeysOf = (routeKey: string): readonly string[] => {
    const r = def.routes[routeKey]
    return r === undefined ? [] : Object.keys(r.params)
  }

  return {
    routeKeys: routeKeysOf,
    isOpen: (routeKey) => def.routes[routeKey]?.open === true,
    spec: (routeKey, name) => def.routes[routeKey]?.params[name] ?? sharedSpec(name),
    splitQuery: (routeKey, query) => split(def.routes[routeKey], sharedSpec, query),
  }
}

/** THE CONSOLE'S REGISTRY, checked at module load. */
export const REGISTRY: Registry = defineRegistry({ routes: ROUTE_PARAMS, shared: SHARED_PARAMS })

/** The keys a route carries, in order: what App's kept keys derive from. */
export function routeKeys(routeKey: string): readonly string[] {
  return REGISTRY.routeKeys(routeKey)
}

/** `query` cut to the route's keys in registry order (empty values dropped), and every other pair; an open route ignores nothing. */
export function splitQuery(routeKey: string, query: string): { kept: string; ignored: Array<[string, string]> } {
  return REGISTRY.splitQuery(routeKey, query)
}

// ---------------------------------------------------------------- read and write

/** A raw string through a spec: the parsed value, or the fallback for absent, empty or refused. */
export function parseWith<T>(raw: string | null, parse: (raw: string) => T | null, fallback: T): T {
  if (raw === null || raw === '') return fallback
  const v = parse(raw)
  return v === null ? fallback : v
}

/** One registered key's value off a view, for modules that are not components. Throws for a key the route does not register. */
export function readParam<K extends RouteKey, N extends keyof Routes[K]['params'] & string>(
  routeKey: K,
  view: string | null | undefined,
  name: N,
): RouteValues<K>[N]
export function readParam(routeKey: string, view: string | null | undefined, name: string): unknown
export function readParam(routeKey: string, view: string | null | undefined, name: string): unknown {
  refuseOnRoute(routeKey, name)
  const s = REGISTRY.spec(routeKey, name)
  if (s === null) throw new Error(`route params: ${routeKey} registers no '${name}'`)
  return parseWith(new URLSearchParams((view ?? '').replace(/^\?/, '')).get(name), s.parse, s.fallback)
}

/** Every registered key's value off a view, typed. */
export function readParams<K extends RouteKey>(routeKey: K, view: string | null | undefined): RouteValues<K> {
  const out: Record<string, unknown> = {}
  for (const name of routeKeys(routeKey)) out[name] = readParam(routeKey, view, name)
  return out as RouteValues<K>
}

/**
 * One registered key's raw string off a view: '' kept as given, null for
 * absent. For a screen that hands the value on as written (Repositories'
 * pass-through keys). Throws for a key the route does not register.
 */
export function readRaw(routeKey: string, view: string | null | undefined, name: string): string | null {
  refuseOnRoute(routeKey, name)
  if (REGISTRY.spec(routeKey, name) === null) throw new Error(`route params: ${routeKey} registers no '${name}'`)
  return rawOf(view, name)
}

export function writeRaw(view: string | null | undefined, name: string, value: string | null, fallback?: string | null): string {
  const q = new URLSearchParams((view ?? '').replace(/^\?/, ''))
  if (value === null || value === '' || (fallback !== undefined && fallback !== null && value === fallback)) q.delete(name)
  else q.set(name, value)
  return q.toString()
}

/** The view with `name` set to `value`; null, '' or the fallback removes the key. Throws on a reserved key. */
export function writeParam(view: string | null | undefined, name: string, value: string | null, fallback?: string | null): string {
  refuseReserved(name)
  return writeRaw(view, name, value, fallback)
}

/**
 * `writeParam` for a route: a reserved key still throws, except `state` on a
 * route that registers it as its own filter (`sharesReservedName`).
 */
export function writeRouteParam(
  routeKey: string,
  view: string | null | undefined,
  name: string,
  value: string | null,
  fallback?: string | null,
): string {
  refuseOnRoute(routeKey, name)
  return writeRaw(view, name, value, fallback)
}

/** The full key a shared component's `name` is written as: `agent.tab`. */
export function prefixedKey(prefix: string, name: string): string {
  if (!isSharedPrefix(prefix)) throw new Error(`route params: '${prefix}' is not a shared component's prefix`)
  if (name === '' || name.includes(PREFIX_SEPARATOR)) throw new Error(`route params: bad shared key '${name}'`)
  return `${prefix}${PREFIX_SEPARATOR}${name}`
}

/**
 * The same read and write for a component drawn on several pages, over its
 * `<prefix>.<name>` keys, so its `tab` is never the page's `tab`. Throws for a
 * prefix that is not one of SHARED_PREFIXES.
 */
function rawOf(view: string | null | undefined, key: string): string | null {
  return new URLSearchParams((view ?? '').replace(/^\?/, '')).get(key)
}

export function scoped(prefix: string): {
  key(name: string): string
  /** The raw value, null for absent or empty. */
  read(view: string | null | undefined, name: string): string | null
  /** The value through a parser; the fallback for absent, empty or refused. */
  readAs<T>(view: string | null | undefined, name: string, parse: (raw: string) => T | null, fallback: T): T
  write(view: string | null | undefined, name: string, value: string | null, fallback?: string | null): string
} {
  prefixedKey(prefix, 'x')
  return {
    key: (name) => prefixedKey(prefix, name),
    read: (view, name) => parseWith(rawOf(view, prefixedKey(prefix, name)), (raw) => raw, null),
    readAs: (view, name, parse, fallback) => parseWith(rawOf(view, prefixedKey(prefix, name)), parse, fallback),
    write: (view, name, value, fallback) => writeRaw(view, prefixedKey(prefix, name), value, fallback),
  }
}

/**
 * The pairs of `view` a screen will not take, for its 'Ignored x=y' notice
 * (`{kind: 'ignored', pairs}`). `checks` maps a key to a predicate over its raw
 * value; each present, non-empty value of a checked key that its predicate
 * refuses is returned, in view order. An unchecked key is never refused (an
 * open route passes it through), and an empty value reads as absent. A
 * reserved sign-in or one-time key is never returned, so a token is never
 * echoed; the one exception is `state` when the screen checks it as its own
 * filter -- and, given `routeKey`, only on a route that registers it so.
 */
export function refusedPairs(
  view: string | null | undefined,
  checks: Readonly<Record<string, (raw: string) => boolean>>,
  routeKey?: string,
): Array<[string, string]> {
  const out: Array<[string, string]> = []
  for (const [k, v] of new URLSearchParams((view ?? '').replace(/^\?/, ''))) {
    if (v === '' || !Object.prototype.hasOwnProperty.call(checks, k)) continue
    if (isReserved(k)) {
      if (k !== SHAREABLE_RESERVED) continue
      if (routeKey !== undefined && REGISTRY.spec(routeKey, k)?.sharesReservedName !== true) continue
    }
    if (!checks[k]!(v)) out.push([k, v])
  }
  return out
}

// ---------------------------------------------------------------- id segments

/** An id segment of a path, decoded; null on a malformed percent escape (never throws). */
export function decodeSegment(seg: string): string | null {
  try {
    return decodeURIComponent(seg)
  } catch {
    return null
  }
}

// ---------------------------------------------------------------- the notice

/** What a link carried that the page could not honour: keys it does not take, or an id it could not find. */
export type LinkNoticeData =
  | { kind: 'ignored'; pairs: Array<[string, string]> }
  // Keys alone, where a value may be a one-time link's and is never shown (Config › Secrets, issue 526).
  | { kind: 'ignored-keys'; keys: string[] }
  | { kind: 'not-found'; thing: string }
  // A page the reader may not see, opened by its link and moved to one they may (Voice it › Telemetry, issue 528).
  | { kind: 'not-open'; thing: string }

/**
 * 'Ignored bogus=1' (several: 'Ignored a=1, b=2'; keys alone: 'Ignored a, b'),
 * '<Thing> in this link not found.', or '<Thing> is not open to you.'
 */
export function linkNoticeText(n: LinkNoticeData): string {
  if (n.kind === 'ignored') return `Ignored ${n.pairs.map(([k, v]) => k + '=' + v).join(', ')}`
  if (n.kind === 'ignored-keys') return `Ignored ${n.keys.join(', ')}`
  if (n.kind === 'not-open') return `${n.thing} is not open to you.`
  return `${n.thing} in this link not found.`
}
