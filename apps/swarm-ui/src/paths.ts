/**
 * REAL ROUTES (rebrand, owner decision 2026-10-01; navigation.html §C).
 *
 * The console's addresses are History-API paths now -- `/agents/live`,
 * `/capacity/pools/profiles`, `/help/reading-a-figure#absent-vs-zero` -- and
 * the hash router is gone. Two spellings meet here:
 *
 *   an ADDRESS  the router's internal key, which is the hash the old router
 *               canonicalised to (`work/task/<id>/attempts`, `capacity/profiles`).
 *               `fromAddress` in App.tsx resolves it, aliases and all, and it is
 *               what `go()` and every in-app `href="#..."` still name.
 *   a PATH      what the address bar shows and what a person copies.
 *
 * `addressToPath` and `pathToAddress` are inverses over every canonical
 * address, and `paths.test.ts` holds them to it -- and holds every legacy hash
 * (SECTION_ALIASES, LEGACY, MOVED_PANES) to the path it must land on.
 *
 * THE SERVER MUST SERVE index.html FOR EVERY PATH. images/swarm-ui/nginx.conf
 * already does (`try_files $uri $uri/ /index.html`); `/v1/*` never reaches it.
 */
import { AGENT_TABS, RECENT_STATES, agentList, agentListQuery, listFlags, parseAgentList, withoutListAddress, type AgentList, type AgentTab, type RecentState } from './agentlist'
import { HELP, HELP_GROUPS, HELP_ROUTE, type TopicId } from './help'
import { RESERVED_KEYS, decodeSegment, splitQuery, type LinkNoticeData } from './routeParams'
import { workspacePartRefused } from './workspacePaths'
import { WORKSPACE_KEY, isWorkspaceScoped, linkWorkspace, withWorkspace, workspaceIn } from './workspaceAddress'

/** The non-section addresses this file knows by name. */
/**
 * The keys one approval's address keeps beside its id: the inbox's kind
 * filter (AUT-15), and `from=pipeline` with the Pipeline board's filters
 * when the item was opened from the board (plans-pipeline §2.1).
 */
const APPROVAL_PATH_KEYS: readonly string[] = ['kind', 'from', 'source', 'state', 'waits']
// THE KEYS ONE SCHEDULE'S PATH KEEPS beside its id (issue 524): its tab, the
// list's state filter drawn under the sheet, and the Firings view and both
// pagers, so a reload or a link lands on the same view. The editor
// (`/edit`) keeps only the tab and the list's filter.
const SCHEDULE_PATH_KEYS: readonly string[] = ['tab', 'state', 'firings', 'page', 'hpage']
const SCHEDULE_EDIT_PATH_KEYS: readonly string[] = ['tab', 'state']

export const SUBMIT_ADDRESS = 'submit'
/**
 * API READS' OLD ADDRESS (NAV-FOOT, archived issue 1672): the page is Capacity's last tab,
 * `capacity/api-reads`, and App.tsx `fromAddress` sends this head there.
 */
export const REFERENCE_ADDRESS = 'reference'
/**
 * The paths API reads was served at before it became a Capacity page:
 * `/reference`, the hash router's own spelling, and `/api-reads`, the
 * rebrand's. Each lands on `/capacity/api-reads`, the bar rewritten once by
 * App's normalise, so a saved link still opens the page.
 */
const OLD_API_READS_PATHS: readonly string[] = ['/reference', '/api-reads']

/**
 * THE GITHUB APP'S CALLBACK (archived issue 780, OB3): the URL registered on the App,
 * https://swarm.example.com/onboarding/github/callback. Not a section and not in
 * FIXED -- nothing links to it, and the not-found page must never offer it.
 * ITS QUERY IS NEVER PART OF THE ADDRESS: GitHub's `code` and `state` ride on
 * it, and an address is what the router writes back into the bar.
 */
export const GITHUB_CALLBACK_ADDRESS = 'onboarding/github/callback'
export const GITHUB_CALLBACK_PATH = '/onboarding/github/callback'

/** The callback's `code`, `state` and `error` as the address carried them, each null when absent. */
export interface GitHubCallbackParams {
  readonly code: string | null
  readonly state: string | null
  readonly error: string | null
}

/**
 * THE CALLBACK'S QUERY, READ BY APP AS IT FIRST RENDERS (issue 526), before
 * its normalise effect rewrites the bar to the bare path: a page that mounts
 * later (behind a takeover, after a suspension) is handed what the link
 * carried instead of reading a bar already scrubbed. Null on any other path,
 * so no other page's `code` or `state` is ever held. Never logged.
 */
export function githubCallbackFrom(pathname: string, search: string): GitHubCallbackParams | null {
  let path = pathname
  while (path.endsWith('/')) path = path.slice(0, -1)
  if (path !== GITHUB_CALLBACK_PATH) return null
  const q = new URLSearchParams(search)
  return { code: q.get('code'), state: q.get('state'), error: q.get('error') }
}

/**
 * ADMIN › SETUP'S ONE-TIME LINK (DAYONE-SETUP-UI-5B; part of archived issue 2688): swarm-api
 * mints `/admin/setup/link/<token>` (`setup_links.LINK_FORM`) for a Claude
 * pool account's owner, a team's git slot or an add-on's secret, and the person
 * it names opens it. Not in FIXED and not behind the admin gate: the owner is
 * rarely a platform admin. ITS TOKEN IS NEVER PART OF AN ADDRESS: App reads it
 * off the bar once (`setupLinkToken`) and rewrites the bar to SETUP_LINK_PATH.
 */
export const SETUP_LINK_PATH = '/admin/setup/link'

/** The link's token, read off a path: only under SETUP_LINK_PATH, '' for a
 *  segment that is not one, null where the path is not the link's. */
export function setupLinkToken(pathname: string): string | null {
  const path = pathname.replace(/\/+$/, '')
  if (path === SETUP_LINK_PATH) return null
  if (!path.startsWith(`${SETUP_LINK_PATH}/`)) return null
  const seg = path.slice(SETUP_LINK_PATH.length + 1)
  return /^[A-Za-z0-9_-]+$/.test(seg) ? seg : ''
}

/** Whether a path is the link's page, with or without its token. */
export function isSetupLinkPath(pathname: string): boolean {
  const path = pathname.replace(/\/+$/, '')
  return path === SETUP_LINK_PATH || path.startsWith(`${SETUP_LINK_PATH}/`)
}

/**
 * THE TYPESAFE KEY FORM'S ONE-TIME LINK (KEYS-UI; docs/provider-keys.md §3):
 * `POST /v1/provider-keys/typesafe/links` answers
 * `/settings/keys/typesafe?scope=user|tenant&t=<token>`, and `/sc` hands that
 * to the person so the key never passes through Claude. Not in FIXED: nothing
 * in the console links to it and the not-found page must never offer it.
 * ITS TOKEN IS NEVER PART OF THE ADDRESS, exactly like the GitHub callback's
 * `code`: the address is what the router writes back into the bar, so the
 * token is dropped here and only `scope` is kept. App reads the token off the
 * bar once (`secretsLinkToken`) and hands it to Config › Secrets' key form.
 */
export const KEY_LINK_ADDRESS = 'settings/keys/typesafe'
export const KEY_LINK_PATH = '/settings/keys/typesafe'

/**
 * The link's token, read off a location: only on KEY_LINK_PATH, so a `t` on
 * any other page is never taken for one. App reads it once, before its
 * normalise effect rewrites the bar without it.
 */
export function keyLinkToken(pathname: string, search: string): string | null {
  if (pathname.replace(/\/+$/, '') !== KEY_LINK_PATH) return null
  const t = new URLSearchParams(search).get('t')
  return t === null || t === '' ? null : t
}

/**
 * SETTINGS › WORKSPACE › SECRETS AND ITS ONE-TIME LINK (lane SEC-UI-LIST,
 * part of archived issue 1347; docs/design/workspace-secrets.md §5). The page is a pane of
 * Settings › Workspace. `POST /v1/workspace/secrets/links` answers
 * `/settings/workspace/secrets?action=add|rotate[&name=<secret>]&t=<token>`
 * (swarm_api `WorkspaceSecrets.mint_link`), and `/sc` hands that to the person
 * so the value never passes through Claude. ITS TOKEN IS NEVER PART OF THE
 * ADDRESS, for the key link's reason: only `action` and, on a rotate, `name`
 * enter the route (`secretsLinkView`), in both directions, and the page reads
 * the token off the bar once (WorkspaceSecrets.tsx).
 */
export const SECRETS_ADDRESS = 'settings/workspace/secrets'
export const SECRETS_LINK_PATH = '/settings/workspace/secrets'
/**
 * CONFIG › SECRETS (CONFIG-NAV; part of archived issue 2157, owner 2026-10-23): where the
 * page lives now. THE LINK KEEPS ITS PATH: the API still mints
 * SECRETS_LINK_PATH (swarm_api `WorkspaceSecrets.mint_link`), App reads its
 * token there before the bar is rewritten to this path, and the route keeps
 * the link's action and name and never its token, exactly as it did.
 */
export const CONFIG_SECRETS_ADDRESS = 'config/secrets'
export const CONFIG_SECRETS_PATH = '/config/secrets'

/** Config › Secrets' Browser logins tab, `?view=logins` (GA-MOVE-VIEWS). */
export const SECRETS_LOGINS_VIEW = 'logins'

/**
 * The link's token, read off a location: only on the secrets page's paths, as
 * `keyLinkToken`. Since SSC-UI (part of archived issue 2158) that includes the TypeSafe key
 * link's old path, which lands on Config › Secrets with its token: Settings ›
 * API keys moved into Keys for agents and MCP (owner 2026-10-23 23:57Z).
 */
export function secretsLinkToken(pathname: string, search: string): string | null {
  const path = pathname.replace(/\/+$/, '')
  if (path !== SECRETS_LINK_PATH && path !== CONFIG_SECRETS_PATH && path !== KEY_LINK_PATH) return null
  const t = new URLSearchParams(search).get('t')
  return t === null || t === '' ? null : t
}

/**
 * THE PART OF A SECRETS-PAGE QUERY THE ROUTE KEEPS (SSC-UI, part of archived issue 2158;
 * docs/design/secrets-scopes.md §6.1): the scope picker's
 * `scope=workspace|personal|repository`, a repository's `repo` and its
 * destination `dest=agents|actions`; a form's `action=add|rotate` and, on a
 * rotate, `name` (an add link names no secret); the GitHub Actions link's
 * `name` and `env` (swarm_api `actions_secrets`); the runner-key link's
 * `runner_key=<provider>` (SSC-LINKS, owner 2026-10-24); and `key=typesafe`,
 * the TypeSafe key form Settings › API keys used to be; and, when none of
 * those forms is named, `add=secret` with an optional `consumer` (Add a
 * secret, a consumer picked: `secretsAddAddress`); and, when none of
 * those is named at all, `view=logins`, the Browser logins tab
 * (GA-MOVE-VIEWS). NEVER `t`, and nothing else: an unknown key, or a value
 * of the wrong shape, is dropped, not carried. Always in this order, so one view has one spelling. '' for none.
 */
export function secretsLinkView(query: string): string {
  const given = new URLSearchParams(query)
  const kept = new URLSearchParams()
  const take = (key: string, ok: (v: string) => boolean): string | null => {
    const v = given.get(key)
    if (v === null || v === '' || !ok(v)) return null
    kept.set(key, v)
    return v
  }
  // Add a secret's sheet and its step (issue 526), when no form is named.
  const takeAdd = () => {
    if (take('add', SECRETS_SHAPES.add) === null) return false
    take('step', SECRETS_SHAPES.step)
    return true
  }
  const scope = take('scope', SECRETS_SHAPES.scope)
  const repo = scope === 'repository' ? take('repo', SECRETS_SHAPES.repo) : null
  const dest = repo !== null ? take('dest', SECRETS_SHAPES.dest) : null
  if (dest === 'actions') {
    const named = take('name', SECRETS_SHAPES.name) !== null
    take('env', SECRETS_SHAPES.env)
    if (!named) takeAdd()
    return kept.toString()
  }
  const action = take('action', SECRETS_SHAPES.action)
  if (action === 'rotate') take('name', SECRETS_SHAPES.name)
  let form = action !== null
  if (action === null && scope !== 'repository') {
    form = take('runner_key', SECRETS_SHAPES.runner_key) !== null || take('key', SECRETS_SHAPES.key) !== null
  }
  if (!form && takeAdd()) take('consumer', SECRETS_SHAPES.consumer)
  // Browser logins, the page's second tab (GA-MOVE-VIEWS), only when nothing
  // else is named: a scope, a link's form or an add is on the first tab.
  if (kept.toString() === '' && given.get('view') === SECRETS_LOGINS_VIEW) return `view=${SECRETS_LOGINS_VIEW}`
  return kept.toString()
}

/** Add a secret's wizard step, 1 to 4 (`step`, issue 526); null for any other. */
export function secretsWizardStep(raw: string): number | null {
  return /^[1-4]$/.test(raw) ? Number(raw) : null
}

/** Each key `secretsLinkView` keeps, and the shape its value must have. */
const SECRETS_SHAPES = {
  scope: (v) => v === 'workspace' || v === 'personal' || v === 'repository',
  repo: (v) => SECRETS_ID.test(v),
  dest: (v) => v === 'agents' || v === 'actions',
  name: (v) => SECRETS_NAME.test(v),
  env: (v) => v.length <= 255,
  action: (v) => v === 'add' || v === 'rotate',
  runner_key: (v) => SECRETS_ID.test(v),
  key: (v) => v === 'typesafe',
  add: (v) => v === 'secret',
  step: (v) => secretsWizardStep(v) !== null,
  consumer: (v) => SECRETS_CONSUMER.test(v),
  view: (v) => v === SECRETS_LOGINS_VIEW,
} as const satisfies Readonly<Record<string, (v: string) => boolean>>

/**
 * THE KEYS OF A SECRETS-PAGE QUERY THAT WERE REFUSED (issue 526): a key the
 * page does not take, or one of its keys with a value of the wrong shape, so
 * the page says 'Ignored <key>' once instead of opening its default silently.
 * KEYS ONLY, NEVER A VALUE: the query may be a one-time link's, whose name
 * and token must never be shown or written, so the notice names the key
 * alone (`ignored-keys`). The link's token `t`, every other reserved
 * sign-in key and the workspace (`workspaceAddress.ts`) are never named. A known key dropped only because another
 * key's form leaves it out (an add link's `name`) is not refused.
 */
export function secretsLinkRefused(query: string): LinkNoticeData | undefined {
  const keys: string[] = []
  for (const [k, v] of new URLSearchParams(query)) {
    if (v === '' || RESERVED_KEYS.includes(k) || k === WORKSPACE_KEY || keys.includes(k)) continue
    const shapes: Readonly<Record<string, (v: string) => boolean>> = SECRETS_SHAPES
    const shape = Object.prototype.hasOwnProperty.call(shapes, k) ? shapes[k] : undefined
    if (shape === undefined || !shape(v)) keys.push(k)
  }
  return keys.length === 0 ? undefined : { kind: 'ignored-keys', keys }
}

/** A catalogue consumer's name, `<kind>:<name>` (`mcp:kb`, `profile:claude-code`); the page checks it against the catalogue. */
const SECRETS_CONSUMER = /^[a-z][a-z_-]{0,31}:[A-Za-z0-9_.-]{1,128}$/

/**
 * ADD A SECRET, A CONSUMER PICKED (lane MCP-LEAD-FORM, part of archived issue 2157; owner
 * 2026-10-25, "Open the form, consumer picked"; proposal E S5a: the MCP
 * servers lead's button "opens setting it"). Config › Secrets with its Add a
 * secret sheet open and `consumer` ticked at Who reads it. NEVER
 * `?action=add`: that is the /sc one-time link's form, and the page then says
 * it was opened from one. Through `secretsLinkView`, so a bookmark survives;
 * a consumer the catalogue does not list opens the sheet with nothing ticked,
 * and a reader who may not add secrets gets the page with no sheet.
 */
export function secretsAddAddress(consumer: string | null): string {
  const q = new URLSearchParams({ add: 'secret' })
  if (consumer !== null) q.set('consumer', consumer)
  return `${CONFIG_SECRETS_ADDRESS}?${secretsLinkView(q.toString())}`
}

/** A registration id or a provider name, as the API mints them. */
const SECRETS_ID = /^[A-Za-z0-9_-]{1,64}$/
/** A store secret's or a GitHub Actions secret's name (the API checks it again). */
const SECRETS_NAME = /^[A-Za-z0-9_.-]{1,128}$/

/** The TypeSafe key link's old address (`settings/keys/typesafe?scope=user|tenant`) as its Config › Secrets view. */
function keyLinkView(query: string): string {
  const scope = keyLinkScope(query)
  return scope === null ? 'key=typesafe' : `scope=${scope === 'user' ? 'personal' : 'workspace'}&key=typesafe`
}

/**
 * THE QA TARGET CREDENTIAL FORM'S ONE-TIME LINK (lane VQ6-ROUTE, part of
 * archived issue 1933; docs/design/visual-qa-any-app.md §5): the plugin's
 * `swarm_qa_target_credential_link` hands a workspace admin
 * `/qa-targets/<id>/credential?t=<token>` (swarm_api `qatargets.mint_link`).
 * It lands on Config › Repositories › QA targets (QaTargets.tsx
 * `QA_TARGETS_PAGE`). Not in FIXED, for the key link's reasons, and ITS
 * TOKEN IS NEVER PART OF THE ADDRESS: neither the target id nor `t` enters the
 * route. App reads both off the bar once (qaTargetsApi.ts
 * `qaCredentialLinkFrom`) before its normalise effect rewrites it.
 */
export const QA_LINK_ADDRESS = 'config/repositories?page=qa-targets'
// A `field: "challenge_bypass"` link's `/qa-targets/<id>/challenge-bypass?t=..`
// lands there too, its form opened by the same capture (archived issue 2280).
const QA_LINK_PATH = /^\/qa-targets\/[^/]+\/(credential|challenge-bypass)$/

/**
 * ONE QA DISPATCH'S RUN PAGE (lane QAENV-UI-RUNPAGE, part of archived issue 2136;
 * docs/design/qa-environments.md §7): `/qa-runs/<group_id>`, one column per
 * leg. The API names this path in the issues a leg files (swarm_api
 * `qaspec._group_sentence`). The page sits under Config › Repositories › QA
 * targets, as Config proposal E's S9b draws its breadcrumb, so its address
 * rides on that tab's query as `qarun=<id>`, the way a repository does.
 */
export function qaRunAddress(groupId: string, env: string | null = null): string {
  // The environment picked on the page rides beside it (`?env=`, issue 523).
  const q = new URLSearchParams({ qarun: groupId })
  if (env !== null && env !== '') q.set('env', env)
  return `config/repositories?${q.toString()}`
}

/** The scopes a key link may name; anything else is dropped, not guessed at. */
export function keyLinkScope(query: string): 'user' | 'tenant' | null {
  const scope = new URLSearchParams(query).get('scope')
  return scope === 'user' || scope === 'tenant' ? scope : null
}

/** Address -> path for the panes that are one fixed path each. */
/** Exported for the not-found page, which offers the nearest of these (NotFound.tsx). */
export const FIXED: Readonly<Record<string, string>> = {
  'overview/now': '/overview',
  'work/running': '/agents',
  'work/workflows': '/workflows',
  'work/timeline': '/timeline',
  // Timeline's second page, today's outcome ledger (timeline.html pick A).
  'work/timeline/outcomes': '/timeline/outcomes',
  'work/new': '/submit/task',
  'work/new-workflow': '/submit/workflow',
  // intake-tenants.html 1A: the issue form, and Work › Runs (one run is
  // `/runs/<id>`, below).
  'work/new-issue': '/submit/issue',
  'work/runs': '/runs',
  // docs/schedules.md §6.1 (SD1): Automate › Schedules. One schedule is
  // `/automate/schedules/<id>`, below.
  'automate/schedules': '/automate/schedules',
  // §6.1: Approvals is Automate's second page, at `/automate/approvals` beside
  // `/automate/schedules` (APPROVALS-MOVE, owner 2026-10-26, VQ-030). One item is
  // `/automate/approvals/<id>`, below; the old `/approvals` and
  // `/approvals/<id>` land on them (`pathToAddress`).
  'automate/approvals': '/automate/approvals',
  // plans-pipeline §2.1: the Pipeline board, between Schedules and Approvals.
  // Its filters ride on its query (`?source=&state=&waits=person`).
  'automate/pipeline': '/automate/pipeline',
  // plans-pipeline §6.4: Automate › Settings, after Approvals.
  'automate/settings': '/automate/settings',
  submit: '/submit',
  'capacity/pools': '/capacity/pools',
  'capacity/profiles': '/capacity/pools/profiles',
  'capacity/catalogue': '/capacity/runtimes',
  'capacity/holders': '/capacity/holders',
  // The old Accounts path: still served, and App's `fromAddress` lands it on
  // LLM Providers › Plans with its `?account=` kept (LP-U1, llm-providers.md §6.1).
  'capacity/accounts': '/capacity/accounts',
  // Capacity › LLM Providers' two sub-pages (LlmProviders.tsx); the tab's
  // own address opens Plans, its first. Listed first so the path reads back
  // as Plans' own address (FIXED_BACK keeps the last entry for a path).
  'capacity/llm-providers': '/capacity/llm-providers/plans',
  'capacity/llm-providers/plans': '/capacity/llm-providers/plans',
  'capacity/llm-providers/api-keys': '/capacity/llm-providers/api-keys',
  // ACCOUNT-HEALTH-PAGE (part of archived issue 2302): Capacity › Account health.
  'capacity/account-health': '/capacity/account-health',
  'capacity/quota': '/capacity/accounts/quota',
  // JEV-USAGE-PAGE (part of archived issue 2688): Capacity › Jev usage.
  'capacity/jev-usage': '/capacity/jev-usage',
  // NAV-FOOT (archived issue 1672): API reads, Capacity's last page. It was `/api-reads`
  // at the spine's foot; that path and `/reference` still land here.
  'capacity/api-reads': '/capacity/api-reads',
  'admin/limits': '/admin/limits',
  // SIZES-UI (part of archived issue 1689): Admin › Runner sizes.
  'admin/runner-sizes': '/admin/runner-sizes',
  'admin/tenants': '/admin/tenants',
  'admin/counts': '/admin/counts',
  // SSC-UI (part of archived issue 2158; docs/design/secrets-scopes.md §5): Admin › Platform
  // secrets, a platform admin's alone, status only.
  'admin/platform-secrets': '/admin/platform-secrets',
  // DAYONE-SETUP-UI-3 (part of archived issue 2688; docs/design/day-one-plan.md §5.1):
  // Admin › Setup, where swarm install hands the people part of an install
  // over to the console, and Health, the scheduled doctor's findings, under
  // it. The GitHub App callback is the page GitHub sends the person back to
  // with `?code=&state=`; FIXED_BACK keeps that query on the way in, and the
  // route drops it from the bar once the page has read it (App.tsx).
  'admin/setup': '/admin/setup',
  'admin/health': '/admin/setup/health',
  'admin/setup/github-app/callback': '/admin/setup/github-app/callback',
  // archived issue 847 W8: Admin › People, everyone who has signed in and their workspace requests.
  'admin/people': '/admin/people',
  // NAV-ADMIN-ROLE (part of archived issue 1633): Admin › Workspaces you admin, the group
  // workspaces whose stored role for the caller is admin.
  'admin/workspaces': '/admin/workspaces',
  // Admin › Plugins (part of archived issue 2688; docs/design/managed-plugins.md): the
  // platform catalogue. Add plugin and each plugin's page are its pages,
  // `/admin/plugins/add` and `/admin/plugins/<install_id>` (PLUGIN_PAGE, below).
  'admin/plugins': '/admin/plugins',
  // CONFIG (CONFIG-NAV; part of archived issue 2157, owner 2026-10-23): everything about
  // setting up and running a workspace, in the owner's order. Each page was
  // somewhere else until then -- Work › Access, Work › Repositories, Work ›
  // Setup and three Settings pages -- and its old path and its old address
  // still land here (OLD_CONFIG_PATHS, MOVED_TO_CONFIG, below). A
  // repository's pages are `/config/repositories/<id>/<tab>`, Secrets' link
  // view is CONFIG_SECRETS_PATH, and Workspace setup is
  // `/config/workspace/setup`, all below.
  'config/github': '/config/github',
  'config/repositories': '/config/repositories',
  // A literal, as every row here is: the issue-form test reads this table as text. It is CONFIG_SECRETS_PATH.
  'config/secrets': '/config/secrets',
  'config/mcp-servers': '/config/mcp-servers',
  // Config › Plugins, the workspace's allowed agent plugins (part of archived issue 2688).
  'config/plugins': '/config/plugins',
  'config/people': '/config/people',
  'config/workspace': '/config/workspace',
  // Settings › API keys was here (KEYS-UI) until SSC-UI (part of archived issue 2158) moved
  // it into Config › Secrets as Keys for agents and MCP (owner 2026-10-23
  // 23:57Z); `/settings/keys` and its link land there (OLD_CONFIG_PATHS).
  // PROFILE-NAV: Settings › Profile, the person's own identity, workspaces,
  // connections, bell and Claude accounts (docs/design/user-profile.md).
  // Settings keeps it and nothing else since SSC-UI.
  'settings/profile': '/settings/profile',
  // VOICE IT (docs/design/voice-it.md §10, phase one): its panes, one path
  // each. `/voice` opens Talk (SECTION_ROOTS). Settings and Telemetry, the
  // two tabs of one page (voice/Section.tsx), each have their own path, so
  // each opens its own tab (owner's pick, 2026-11-08).
  'voice/talk': '/voice/talk',
  'voice/projects': '/voice/projects',
  'voice/preferences': '/voice/preferences',
  'voice/settings': '/voice/settings',
  'voice/telemetry': '/voice/telemetry',
  [HELP_ROUTE]: '/help',
}

const FIXED_BACK: Readonly<Record<string, string>> = Object.fromEntries(
  Object.entries(FIXED).map(([a, p]) => [p, a]),
)

/** Config › Workspace Settings' Workspace setup part: today's Work › Setup, unchanged. */
export const WORKSPACE_SETUP_ADDRESS = 'config/workspace?part=setup'
const WORKSPACE_SETUP_PATH = '/config/workspace/setup'

/**
 * THE ADDRESSES THE CONFIG PAGES HAD BEFORE CONFIG-NAV (part of archived issue 2157), old
 * spelling to new. The pages themselves still name some of these (their own
 * constants, which later lanes move), and so do saved `#...` links: App's
 * `fromAddress` and this file's `addressToPath` both rewrite through here, so
 * an old address opens the new page and is written as its new path. The
 * query an old address carries goes with it -- a repository, a page of the
 * registry, the Access view -- except the secrets link's, which keeps its
 * action and name and nothing else (`secretsLinkView`), and Setup's, which
 * read none.
 */
const MOVED_TO_CONFIG: Readonly<Record<string, string>> = {
  'work/access': 'config/github',
  'work/repositories': 'config/repositories',
  'work/setup': WORKSPACE_SETUP_ADDRESS,
  'settings/workspace': 'config/workspace',
  [SECRETS_ADDRESS]: CONFIG_SECRETS_ADDRESS,
  'settings/mcp-servers': 'config/mcp-servers',
  'settings/people': 'config/people',
  // Settings › API keys and its TypeSafe link (SSC-UI): Keys for agents and MCP.
  'settings/keys': CONFIG_SECRETS_ADDRESS,
  [KEY_LINK_ADDRESS]: CONFIG_SECRETS_ADDRESS,
}

/**
 * GITHUB ACCESS' TWO OLD VIEWS, EACH ON THE PAGE WHOSE SUBJECT IT IS
 * (GA-MOVE-VIEWS; part of archived issue 2157, owner 2026-10-24: "Members to Config › People
 * and roles, Browser logins to Config › Secrets"). GitHub access is mock-up
 * S2's two tabs and nothing else since; `?view=members` and `?view=logins`
 * there -- and on `/access` and `#work/access` before it -- name these.
 */
const MOVED_VIEWS: ReadonlyMap<string, string> = new Map([
  ['members', 'config/people?view=members'],
  [SECRETS_LOGINS_VIEW, `${CONFIG_SECRETS_ADDRESS}?view=${SECRETS_LOGINS_VIEW}`],
])

/** An old Config page's address, rewritten to its new one; null for any other address. */
export function movedToConfig(address: string): string | null {
  const q = address.indexOf('?')
  const bare = q === -1 ? address : address.slice(0, q)
  const query = q === -1 ? '' : address.slice(q + 1)
  const view = MOVED_VIEWS.get(new URLSearchParams(query).get('view') ?? '')
  if (view !== undefined && (bare === 'config/github' || bare === 'work/access')) return view
  const to = MOVED_TO_CONFIG[bare]
  if (to === undefined) return null
  if (bare === SECRETS_ADDRESS || bare === 'settings/keys') {
    const view = secretsLinkView(query)
    return view === '' ? to : `${to}?${view}`
  }
  if (bare === KEY_LINK_ADDRESS) return `${to}?${keyLinkView(query)}`
  return query === '' || to.includes('?') ? to : `${to}?${query}`
}

/**
 * ONE WORKSPACE'S PAGE (admin routes lane; part of archived issue 2688, the owner's pick of a
 * page per workspace for administration): `admin/workspaces/<tenant>`, its tab
 * on the query, `/admin/workspaces/<tenant>?tab=roles`. People is the page's
 * first tab and is written bare. The tenant is one encoded segment.
 * WorkspacePage.tsx's `WORKSPACE_TABS` is the same list (held together by
 * `workspacePage.routes.test.tsx`); it is not imported, as that page imports
 * this file.
 */
export const WORKSPACE_PAGE_TABS: readonly string[] = ['people', 'roles', 'settings', 'setup']

export const WORKSPACES_ADDRESS = 'admin/workspaces'
const WORKSPACES_PATH = '/admin/workspaces'

/** The tab a query names, when it is one of the page's; null for none or any other. */
function workspaceTabIn(query: string): string | null {
  const t = new URLSearchParams(query).get('tab')
  return t !== null && WORKSPACE_PAGE_TABS.includes(t) ? t : null
}

/**
 * The address of a workspace's page on a tab. `tenantId` null is the
 * workspace in hand, not yet named (an old Config address, below): the route
 * names it as soon as it is known.
 */
export function workspacePageAddress(tenantId: string | null, tab: string = 'people'): string {
  const t = WORKSPACE_PAGE_TABS.includes(tab) ? tab : 'people'
  if (tenantId === null) return `${WORKSPACES_ADDRESS}?tab=${t}`
  const base = `${WORKSPACES_ADDRESS}/${encodeURIComponent(tenantId)}`
  return t === 'people' ? base : `${base}?tab=${t}`
}

/**
 * The workspace a path's page is (`workspacePageAddress`'s path): its tenant,
 * null for the workspace in hand (an old Config address, not yet named), and
 * undefined when the path is no workspace's page -- the list included.
 */
export function workspacePagePathTenant(path: string): string | null | undefined {
  const q = path.indexOf('?')
  const bare = q === -1 ? path : path.slice(0, q)
  if (bare === WORKSPACES_PATH) return q !== -1 && workspaceTabIn(path.slice(q + 1)) !== null ? null : undefined
  if (!bare.startsWith(`${WORKSPACES_PATH}/`)) return undefined
  const seg = bare.slice(WORKSPACES_PATH.length + 1)
  if (seg === '' || seg.includes('/')) return undefined
  try {
    return decodeURIComponent(seg)
  } catch {
    return undefined
  }
}

/**
 * A PLUGIN CATALOGUE'S PAGES (part of archived issue 2688; docs/design/managed-plugins.md):
 * `/admin/plugins/add`, `/admin/plugins/<install_id>` and
 * `/config/plugins/<install_id>`, each its own address, the install id one
 * encoded segment (AdminPlugins.tsx `adminPluginPath`). Config's one-time
 * settings link (`swarm_api.pluginconfig.mint_link`,
 * `/config/plugins/<install_id>?field=<key>&t=<token>`) is not a plugin's
 * page: it lands on Config › Plugins, and ITS TOKEN IS NEVER PART OF AN
 * ADDRESS -- App reads the link off the bar once (ConfigPlugins.tsx
 * `pluginLinkOf`) before its normalise effect rewrites it.
 */
const PLUGIN_PAGE_SECTIONS: readonly string[] = ['admin', 'config']

/** A plugin page's `?tab=` (issue 526), the one key its address carries; '' for Add plugin or none. */
function pluginTabQuery(page: string, query: string): string {
  if (page === 'add') return ''
  const tab = new URLSearchParams(query).get('tab')
  return tab === null || tab === '' ? '' : `?${new URLSearchParams({ tab }).toString()}`
}

/** A plugin page's segments (`admin`, `plugins`, `<add or id>`), or null for anything else. */
function pluginPageSegments(seg: readonly string[]): [string, string] | null {
  const [section, tab, page] = seg
  if (seg.length !== 3 || tab !== 'plugins' || section === undefined || page === undefined || page === '') return null
  if (!PLUGIN_PAGE_SECTIONS.includes(section)) return null
  return [section, page]
}

/**
 * CONFIG › PEOPLE AND ROLES AND CONFIG › WORKSPACE SETTINGS LEFT THE CONFIG
 * PANEL for the workspace's own page (admin routes lane; part of archived issue 2688): their
 * addresses -- and every older one that already landed on them (`#settings/people`,
 * `/settings/workspace`, `/setup`, `/config/workspace/setup`) -- open the
 * selected workspace's People, Settings and Setup tabs. Members' GitHub
 * (`?view=members`) is a fold of People, so it opens People. Add a new
 * workspace (`part=new`) is a platform admin's form, not a tab of any
 * workspace, and keeps its own address. Null for every other address.
 */
export function movedToWorkspacePage(address: string): string | null {
  const q = address.indexOf('?')
  const bare = q === -1 ? address : address.slice(0, q)
  const query = q === -1 ? '' : address.slice(q + 1)
  if (bare === 'config/people') return workspacePageAddress(null, 'people')
  if (bare !== 'config/workspace') return null
  const part = new URLSearchParams(query).get('part')
  if (part === 'new') return null
  return workspacePageAddress(null, part === 'setup' ? 'setup' : 'settings')
}

/**
 * THE PATHS THE CONFIG PAGES HAD, each landing on its new address, the bar
 * rewritten once by App's normalise (CONFIG-NAV). Bookmarks, issue links,
 * the plugin's console links and the API's notification links
 * (`/access`, `/setup#workspace`) name these. `/repositories/<id>/...` and the
 * secrets link's path are read below, with their tails.
 */
const OLD_CONFIG_PATHS: Readonly<Record<string, string>> = {
  '/access': 'config/github',
  '/repositories': 'config/repositories',
  '/setup': WORKSPACE_SETUP_ADDRESS,
  '/settings/workspace': 'config/workspace',
  '/settings/mcp-servers': 'config/mcp-servers',
  '/settings/people': 'config/people',
  '/settings/keys': CONFIG_SECRETS_ADDRESS,
}

/**
 * A SECTION'S ROOT OPENS ITS FIRST PAGE (owner QA R14, 2026-10-04): `/capacity`
 * and `/admin` said "No page at /capacity", though each is a section the spine
 * names. One way only -- the address goes back to the page's own path, so the
 * bar is rewritten to `/capacity/pools` (App's one-time redirect) and no page
 * has two spellings. `/agents` and `/overview` are pages already.
 */
export const SECTION_ROOTS: Readonly<Record<string, string>> = {
  '/work': 'work/running',
  '/automate': 'automate/schedules',
  '/capacity': 'capacity/pools',
  '/admin': 'admin/limits',
  '/config': 'config/github',
  '/voice': 'voice/talk',
  // Not a section, but `/settings` is the head of Profile's path, and a person
  // trimming the link back to it should land on the page rather than a 404.
  '/settings': 'settings/profile',
}

/**
 * WORK'S TABS BY THEIR NAMES UNDER `/work` (visual QA pass 2 runs2-14, was
 * runs-submit-32, part of archived issue 2694): `/work` opens Work, so a person who types
 * `/work/runs` for the Runs tab was told "Not found". Each tab's name, as the
 * spine writes it, lands on the tab -- one way only, like a section root: the
 * address goes back to the tab's own path (`/runs`), the bar rewritten once by
 * App's normalise, so no page gains a second spelling. `/work/running` is the
 * internal address, not a name anyone reads, and stays a missing page.
 */
const WORK_TAB_PATHS: Readonly<Record<string, string>> = {
  '/work/agents': 'work/running',
  '/work/workflows': 'work/workflows',
  '/work/runs': 'work/runs',
  '/work/timeline': 'work/timeline',
}

const GROUP_IDS: readonly string[] = HELP_GROUPS.map((g) => g.id)

/** The Help group a topic is drawn under, or null for a topic this build lacks. */
/** Help's search as the query it rides in (`?q=lease`, issue 526), or '' for none. */
export function helpSearchQuery(query: string): string {
  const q = new URLSearchParams(query.replace(/^\?/, '')).get('q')
  return q === null || q === '' ? '' : `?${new URLSearchParams({ q }).toString()}`
}

export function helpGroupOf(topic: string): string | null {
  const t = (HELP as Readonly<Record<string, { group: string } | undefined>>)[topic as TopicId]
  return t === undefined ? null : t.group
}

/**
 * `changes` is the agent's Changes tab (design docs/design/diff-viewer.md §2
 * variant 2): `/agents/<tab>/<id>/changes`, and `/changes/<file>` with the open
 * file as ONE encoded segment, so a link can name the file it is about.
 * `browser` is the live browser's tab (live-browser.md §6, LB-UX1):
 * `/agents/<tab>/<id>/browser`, and `?theater=1` there opens the theater.
 */
export const TASK_PANES = ['logs', 'children', 'attempts', 'artifacts', 'checkpoints', 'changes', 'browser'] as const

function isAgentTab(s: string | undefined): s is AgentTab {
  return (AGENT_TABS as readonly string[]).includes(s ?? '')
}

function isRecentState(s: string | null): s is RecentState {
  return (RECENT_STATES as readonly string[]).includes(s ?? '')
}

/**
 * A list's query on a path: `state=failed&group=wf&first=failed` (G2-22). The
 * state is the address's last segment and a query key on the path, as it
 * always was; the toggles are a query on both.
 *
 * EXPORTED FOR AN OPEN AGENT'S PATH, which carries the list it was opened
 * from: `/agents/recent/<id>?state=failed&group=wf`. Opening an agent from
 * `Recent · failed` wrote `/agents/recent/<id>`, so a reload or a shared link
 * landed beside the unfiltered list. `pathToAddress` reads it back as `list`.
 */
export function agentListSearch(list: AgentList): string {
  const q = new URLSearchParams()
  if (list.tab === 'recent' && list.state !== null) q.set('state', list.state)
  for (const [k, v] of new URLSearchParams(agentListQuery(list))) q.append(k, v)
  return q.toString()
}

/**
 * THE AGENTS ROUTE'S VIEW off a path's query (issue 522): every key but the
 * list address's own (state and toggles) and the reserved sign-in and
 * one-time link keys, in the order written. The same on the list and on an
 * open agent's pane (agentRoute.tsx).
 */
export function agentRouteView(query: string): string {
  return splitQuery('work/running', withoutListAddress(query)).kept
}

function joinQuery(...parts: string[]): string {
  return parts.filter((p) => p !== '').join('&')
}

/** The list a path's query names, with the tab the path carries. */
function listFromQuery(tab: AgentTab, query: string): AgentList {
  const state = new URLSearchParams(query).get('state')
  return agentList(tab, isRecentState(state) ? state : null, listFlags(query))
}


/**
 * The panes of one workflow that are a path segment: `/workflows/<id>/<pane>`.
 * `changes` is the workflow's Changes tab (diff-viewer.md §2 variants 2 + 5).
 */
export const WORKFLOW_PANES: readonly string[] = ['table', 'timeline', 'changes']

/** The panes of one issue run that are a path segment: `/runs/<id>/changes`. Its page is the bare id. */
export const RUN_PANES: readonly string[] = ['changes']
/**
 * The query a run's Changes tab carries: the matrix's step filter and its
 * open file (`/runs/<id>/changes?step=fix&file=src%2Fa.ts`, diff-viewer.md §2
 * variant 5). A workflow's carries the same two through its filters.
 */
const RUN_PANE_QUERY: readonly string[] = ['step', 'file']

/** Config › Repositories' path (CONFIG-NAV); it was `/repositories`, which still lands here. */
const REPOSITORIES_PATH = '/config/repositories'

/** A repository's tabs that are a path segment: `/config/repositories/<id>/<tab>`; Overview is the bare id. */
export const REPO_TABS: readonly string[] = ['graph', 'impact', 'test-map', 'hot-spots', 'index-runs', 'settings', 'used-by']
/**
 * The query a repository tab carries in the bar: the pull request the Impact
 * tab opens on, and the Graph view and symbol search a Test map row opens
 * (`view=tests&q=<directory>`, QA G4-09).
 */
const REPO_TAB_QUERY: readonly string[] = [
  'pr', 'view', 'q',
  // Impact's asked commit; the Graph's picked module and symbol, its view
  // options and drawing; the Test map's path lookup (issue 526 rows 15-24).
  'commit', 'node', 'symbol', 'colour', 'cluster', 'open', 'depth', 'dir', 'heat', 'hide', 'zoom', 'drawing', 'path',
]

/**
 * The path for an address. `agentTab` is the list an open agent sits in
 * (`/agents/<tab>/<id>`), which the address does not carry; it defaults to
 * `live`, the list a pasted agent link is most often from.
 *
 * The list's state and toggles ride on an open agent's path as its query
 * (`agentListSearch`, G2-22), which `App` appends: this signature is the one
 * `swarm_api.codec.agent_console_url` is held to.
 *
 * A LINK NAMES ITS WORKSPACE (issue 521): with a link workspace set
 * (workspaceAddress.ts `setLinkWorkspace`, App sets it to the workspace in
 * hand) a workspace-scoped page's path ends in `workspace=<id>`, its last
 * query pair, so a cmd-click or a copied link opens where it was drawn. With
 * none set -- the API's codec, a screen mounted alone -- it writes exactly
 * what it always wrote. App's own `pathFor` uses `bareAddressToPath` and
 * writes the route's workspace once itself.
 */
export function addressToPath(address: string, agentTab: AgentTab = 'live'): string {
  const path = pathOf(address, agentTab)
  // An address this console does not know lands on Overview, as it always
  // did, and names no workspace: it is not a link to a scoped page.
  if (path === null) return '/overview'
  return linkPath(path)
}

/**
 * A console path a screen writes itself (`/runs/<id>`, `/workflows/<id>`,
 * `/agents/waiting`, Home's `/`) as an in-app link's `href`: with a link
 * workspace set and the path's page workspace-scoped, `workspace=<id>` is its
 * last query pair, so a cmd-click or a copied link opens in the workspace it
 * was drawn in (issue 521). With none set it is returned unchanged.
 */
export function linkPath(path: string): string {
  const ws = linkWorkspace()
  return ws !== null && pathIsWorkspaceScoped(path) ? withWorkspace(path, ws) : path
}

/**
 * The path for an address with `workspace=<tenantId>` as its last query pair
 * when its page is workspace-scoped, whatever the link workspace: for a link
 * that names a workspace other than the one in hand (Admin › Workspaces'
 * rows, Profile's GitHub rows). A page that is not scoped gains nothing.
 */
export function addressToPathIn(address: string, tenantId: string): string {
  const path = pathOf(address, 'live')
  if (path === null) return '/overview'
  return pathIsWorkspaceScoped(path) ? withWorkspace(path, tenantId) : path
}

/**
 * A path's first segment, as `addressToPath` writes it, to the section and a
 * tab of it that workspaceAddress.ts's table classifies. Every tab of each of
 * these sections is classified alike, so
 * one tab answers for the head. A head not listed names no workspace.
 */
const PATH_SECTIONS: Readonly<Record<string, readonly [string, string]>> = {
  overview: ['overview', 'now'],
  agents: ['work', 'running'],
  workflows: ['work', 'workflows'],
  timeline: ['work', 'timeline'],
  runs: ['work', 'runs'],
  submit: ['submit', ''],
  automate: ['automate', 'schedules'],
  capacity: ['capacity', 'pools'],
  config: ['config', 'github'],
  'qa-runs': ['config', 'repositories'],
  voice: ['voice', 'talk'],
  admin: ['admin', 'limits'],
  settings: ['settings', 'profile'],
  help: ['help', ''],
  onboarding: [GITHUB_CALLBACK_ADDRESS, ''],
  // Home, the console's root `/` (Spine.tsx `hrefOf`): no address writes it, a link does.
  '': ['home', ''],
}

/** Whether a path `addressToPath` wrote is a page whose reads the workspace in hand scopes. */
export function pathIsWorkspaceScoped(path: string): boolean {
  const head = path.replace(/^\//, '').split(/[/?#]/)[0] ?? ''
  const at = Object.prototype.hasOwnProperty.call(PATH_SECTIONS, head) ? PATH_SECTIONS[head] : undefined
  return at !== undefined && isWorkspaceScoped(at[0], at[1])
}

/**
 * `path` (as `addressToPath` wrote it) with `query` (no leading `?`) added to
 * its query, the workspace key kept last and any fragment kept after: for a
 * caller that adds its own pairs to a written path. Concatenating `?${query}`
 * onto a path that names its workspace would write `?workspace=x?pool=y`.
 */
export function withQuery(path: string, query: string): string {
  if (query === '') return path
  const hashAt = path.indexOf('#')
  const beforeHash = hashAt === -1 ? path : path.slice(0, hashAt)
  const fragment = hashAt === -1 ? '' : path.slice(hashAt)
  const ws = workspaceIn(beforeHash.includes('?') ? beforeHash.slice(beforeHash.indexOf('?')) : '')
  // With no workspace named the path is kept byte for byte, as it always was.
  const head = ws === null ? beforeHash : withWorkspace(beforeHash, null)
  const joined = `${head}${head.includes('?') ? '&' : '?'}${query}${fragment}`
  return ws === null ? joined : withWorkspace(joined, ws)
}

/** `addressToPath` naming no workspace, for App's `pathFor`, which names the route's own (workspaceRoute.ts). */
export function bareAddressToPath(address: string, agentTab: AgentTab = 'live'): string {
  return pathOf(address, agentTab) ?? '/overview'
}

/** The path for an address, with no workspace named; null for an address this console does not know. */
function pathOf(address: string, agentTab: AgentTab): string | null {
  // An old Config page's address is written as its new path, never its old one.
  const moved = movedToConfig(address)
  if (moved !== null) return pathOf(moved, agentTab)
  // And People and roles' and Workspace Settings', the workspace page's tab.
  const toPage = movedToWorkspacePage(address)
  if (toPage !== null) return pathOf(toPage, agentTab)
  const q = address.indexOf('?')
  const bare = q === -1 ? address : address.slice(0, q)
  const query = q === -1 ? '' : address.slice(q + 1)
  const seg = bare.split('/')

  // One agent: `work/task/<id>[/<pane>]` -> `/agents/<tab>/<id>[/<pane>]`.
  // Its view (the Agents route's query, issue 522) rides after it.
  if (seg[0] === 'work' && seg[1] === 'task' && seg.length > 2) {
    return withQuery(`/agents/${agentTab}/${seg.slice(2).join('/')}`, agentRouteView(query))
  }
  // The agent list: `work/running/recent/failed?group=wf` ->
  // `/agents/recent?state=failed&group=wf`.
  if (seg[0] === 'work' && seg[1] === 'running' && isAgentTab(seg[2])) {
    const list = parseAgentList(seg.slice(2), query)
    if (list === null) return seg[3] === undefined ? `/agents/${seg[2]}` : `/agents/${seg[2]}?state=${seg[3]}`
    // The list's own query, then the route's view (issue 522).
    const search = joinQuery(agentListSearch(list), agentRouteView(query))
    return search === '' ? `/agents/${list.tab}` : `/agents/${list.tab}?${search}`
  }
  // One workflow rides on the list's query as `wf=<id>`; the rest is its filters.
  if (bare === 'work/workflows' && query !== '') {
    const params = new URLSearchParams(query)
    const wf = params.get('wf')
    params.delete('wf')
    // One workflow's Table or Timeline tab is a path segment of its own:
    // `/workflows/<id>/timeline` (workflows.html, section F). Only on a workflow.
    const tab = params.get('tab')
    const hasWf = wf !== null && wf !== ''
    const pane = hasWf && tab !== null && WORKFLOW_PANES.includes(tab) ? `/${tab}` : ''
    if (pane !== '') params.delete('tab')
    const rest = params.toString()
    const base = wf !== null && wf !== '' ? `/workflows/${encodeURIComponent(wf)}${pane}` : '/workflows'
    return rest === '' ? base : `${base}?${rest}`
  }
  // One issue run rides on the Runs list's query as `run=<id>`: `/runs/<id>`,
  // and its Changes tab as `tab=changes`: `/runs/<id>/changes`.
  if (bare === 'work/runs' && query !== '') {
    const params = new URLSearchParams(query)
    const run = params.get('run')
    const tab = params.get('tab')
    if (run !== null && run !== '' && tab !== null && RUN_PANES.includes(tab)) {
      // The Changes tab's step filter and open file ride on its query.
      const rest = new URLSearchParams()
      for (const k of RUN_PANE_QUERY) {
        const v = params.get(k)
        if (v !== null && v !== '') rest.set(k, v)
      }
      const path = `/runs/${encodeURIComponent(run)}/${tab}`
      return rest.toString() === '' ? path : `${path}?${rest.toString()}`
    }
    // The run's page: the worker's issue comment links here (swarm_api
    // `run_console_url`, held to this line by the issue write-back test).
    if (run !== null && run !== '') return `/runs/${encodeURIComponent(run)}`
  }
  // One schedule rides on the list's query as `schedule=<id>`: `/automate/schedules/<id>`.
  // Its tab rides as `?tab=`, and its editor is a segment, `/edit` (AUT-11).
  if (bare === 'automate/schedules' && query !== '') {
    const q = new URLSearchParams(query)
    const id = q.get('schedule')
    if (id !== null && id !== '') {
      const base = `/automate/schedules/${encodeURIComponent(id)}${q.get('edit') === '1' ? '/edit' : ''}`
      // New schedule's preselected type rides as `?type=` (a starter card's Use).
      const type = id === 'new' ? scheduleTypeOf(q.get('type')) : null
      if (type !== null) return `${base}?${new URLSearchParams({ type }).toString()}`
      const kept = new URLSearchParams()
      for (const k of q.get('edit') === '1' ? SCHEDULE_EDIT_PATH_KEYS : SCHEDULE_PATH_KEYS) {
        const v = q.get(k)
        if (v !== null && v !== '') kept.set(k, v)
      }
      return kept.toString() === '' ? base : `${base}?${kept.toString()}`
    }
  }
  // One inbox item rides on the page's query as `approval=<id>`: `/automate/approvals/<id>`,
  // keeping the inbox's kind filter as `?kind=` (AUT-15).
  if (bare === 'automate/approvals' && query !== '') {
    const q = new URLSearchParams(query)
    const id = q.get('approval')
    if (id !== null && id !== '') {
      const base = `/automate/approvals/${encodeURIComponent(id)}`
      // The kind filter, and the board it was opened from with the board's
      // filters (plans-pipeline §2.1), so Back returns to the board as it was.
      const kept = new URLSearchParams()
      for (const k of APPROVAL_PATH_KEYS) {
        const v = q.get(k)
        if (v !== null && v !== '') kept.set(k, v)
      }
      return kept.toString() === '' ? base : `${base}?${kept.toString()}`
    }
  }
  // Config › Repositories (repositories.html): the page rides on the tab's query.
  if (bare === 'config/repositories' && query !== '') {
    const q = new URLSearchParams(query)
    const qarun = q.get('qarun')
    if (qarun !== null && qarun !== '') {
      const env = q.get('env')
      const base = `/qa-runs/${encodeURIComponent(qarun)}`
      return env === null || env === '' ? base : `${base}?${new URLSearchParams({ env }).toString()}`
    }
    const page = q.get('page')
    const repo = q.get('repo')
    // Register keeps the repository a dashed card picked (REPOS-FOLLOWUPS), so
    // a reload or a shared link opens it on the same repository.
    if (page === 'register') return repo === null || repo === '' ? `${REPOSITORIES_PATH}/register` : `${REPOSITORIES_PATH}/register?${new URLSearchParams({ repo }).toString()}`
    if (page === 'tokens') return `${REPOSITORIES_PATH}/tokens`
    if (page === 'permissions') return `${REPOSITORIES_PATH}/tokens/permissions`
    if (repo !== null && repo !== '') {
      const tab = q.get('tab')
      const repoBase = `${REPOSITORIES_PATH}/${encodeURIComponent(repo)}`
      const base = tab === null || !REPO_TABS.includes(tab) ? repoBase : `${repoBase}/${tab}`
      const rest = new URLSearchParams()
      for (const k of REPO_TAB_QUERY) {
        const v = q.get(k)
        if (v !== null) rest.set(k, v)
      }
      // A query kept from a bad tab rides on the repository itself (issue 526 row 14).
      return rest.toString() === '' ? base : `${base}?${rest.toString()}`
    }
  }
  // Help: a topic lands at its group's page, scrolled to it; a group is a page.
  if (seg[0] === HELP_ROUTE && seg.length > 1) {
    const tail = seg.slice(1).join('/')
    // The search (`?q=`, issue 526) rides before the topic's fragment.
    const q = helpSearchQuery(query)
    if (GROUP_IDS.includes(tail)) return `/help/${tail}${q}`
    const group = helpGroupOf(tail)
    // An unknown topic keeps its name, so the page can say which was asked for.
    return group === null ? `/help/${tail}${q}` : `/help/${group}${q}#${tail}`
  }
  if (bare === GITHUB_CALLBACK_ADDRESS) return GITHUB_CALLBACK_PATH
  // The secrets page keeps its action and name and nothing else, so an
  // address that carries a `t` by hand still writes no token into the bar.
  if (bare === CONFIG_SECRETS_ADDRESS) {
    const view = secretsLinkView(query)
    return view === '' ? CONFIG_SECRETS_PATH : `${CONFIG_SECRETS_PATH}?${view}`
  }
  // One workspace's page: `/admin/workspaces/<tenant>`, its tab on the query
  // (People bare); the tenant is already one encoded segment of the address.
  if (seg[0] === 'admin' && seg[1] === 'workspaces' && seg.length === 3 && seg[2] !== '') {
    const tab = workspaceTabIn(query)
    const base = `${WORKSPACES_PATH}/${seg[2]}`
    return tab === null || tab === 'people' ? base : `${base}?tab=${tab}`
  }
  // The workspace in hand's page, not yet named: only its tab rides along.
  // The list itself keeps its A to Z order (`?order=name`, issue 527).
  if (bare === WORKSPACES_ADDRESS && query !== '') {
    const tab = workspaceTabIn(query)
    if (tab !== null) return `${WORKSPACES_PATH}?tab=${tab}`
    return new URLSearchParams(query).get('order') === 'name' ? `${WORKSPACES_PATH}?order=name` : WORKSPACES_PATH
  }
  // A plugin catalogue's pages: the segment is already encoded in the address;
  // a plugin page's tab rides after it (issue 526).
  const pluginPage = pluginPageSegments(seg)
  if (pluginPage !== null) return `/${pluginPage[0]}/plugins/${pluginPage[1]}${pluginTabQuery(pluginPage[1], query)}`
  // Workspace Settings' Workspace setup part is a path of its own.
  if (bare === 'config/workspace' && new URLSearchParams(query).get('part') === 'setup') return WORKSPACE_SETUP_PATH
  const fixed = FIXED[bare]
  if (fixed !== undefined) return query === '' ? fixed : `${fixed}?${query}`
  return null
}

export interface PathRoute {
  /** The address to resolve, in the router's internal spelling. */
  address: string
  /** For an agent path, the list it was opened from. */
  agentTab: AgentTab | null
  /**
   * For an agent path whose query names the list's state or toggles, that
   * whole list (G2-22). Absent when the query names neither, so the list is
   * `agentTab` alone.
   */
  list?: AgentList
  /**
   * What the link named that this console could not honour (issue 520): an id
   * segment with a malformed percent escape opens the list that id would have
   * opened, and says so. Absent for a link it reads in full.
   */
  notice?: LinkNoticeData
}

/**
 * A schedule type's name as New schedule's `?type=` carries it, or null for a
 * value that cannot be one. The catalogue's names are lower-case words joined
 * by hyphens or underscores (`issue-sweep`); anything else is dropped here, and
 * a well-formed name the catalogue does not serve is ignored by the form,
 * which starts on its first usable type (ScheduleEdit.tsx).
 */
export function scheduleTypeOf(value: string | null): string | null {
  return value !== null && /^[a-z0-9][a-z0-9_-]{0,63}$/.test(value) ? value : null
}

/**
 * The address for a path, or null for a path this console does not serve
 * (the router then lands on Overview, and rewrites the bar to say so).
 */
export function pathToAddress(pathname: string, search = '', hash = ''): PathRoute | null {
  const path = pathname.replace(/\/+$/, '') || '/'
  const query = search.replace(/^\?/, '')
  const seg = path.split('/').slice(1)
  const plain = (address: string): PathRoute => ({ address, agentTab: null })
  // AN ID SEGMENT THAT WILL NOT DECODE (`/workflows/%E0`): a bare
  // decode threw URIError inside App's `useState(fromLocation)`,
  // and the whole console drew the error boundary. The list page opens
  // instead, saying the thing the link named was not found.
  const notFound = (address: string, thing: string): PathRoute => ({ address, agentTab: null, notice: { kind: 'not-found', thing } })

  if (path === '/') return plain('overview/now')

  if (seg[0] === 'agents') {
    const tab = seg[1]
    if (isAgentTab(tab)) {
      const rest = seg.slice(2)
      const list = listFromQuery(tab, query)
      // THE ROUTE'S VIEW (issue 522): every other key the query names -- the
      // list's filters, the pane's own keys, the theater
      // (`/agents/<tab>/<id>/browser?theater=1`, live-browser.md §6) and the
      // workflow it follows -- rides on the address after the list's.
      const view = agentRouteView(query)
      if (rest.length > 0) {
        const named = list.state !== null || agentListQuery(list) !== ''
        const address = `work/task/${rest.join('/')}`
        return { address: view === '' ? address : `${address}?${view}`, agentTab: tab, ...(named ? { list } : {}) }
      }
      // The state is kept as written, as it always was: a misspelt one opens
      // Recent with its notice through `parseAgentList`, not here.
      const state = new URLSearchParams(query).get('state')
      const flags = joinQuery(agentListQuery(list), view)
      const at = state === null || tab !== 'recent' ? `work/running/${tab}` : `work/running/${tab}/${state}`
      return plain(flags === '' ? at : `${at}?${flags}`)
    }
    if (seg.length !== 1) return null
    const view = agentRouteView(query)
    return plain(view === '' ? 'work/running' : `work/running?${view}`)
  }

  if (seg[0] === 'workflows' && seg.length >= 2) {
    // `wf`, then the tab a trailing `/table` or `/timeline` names, then the
    // filters in the order the path carried them, which is the order
    // `addressToPath` took them off: the two stay exact inverses.
    const last = seg[seg.length - 1] ?? ''
    const pane = seg.length >= 3 && WORKFLOW_PANES.includes(last) ? last : null
    // A LAST SEGMENT THAT IS NO PANE (`/workflows/wf_1/bogus`, issue 523) is a
    // bad pane, not part of the id: the address writes an id's slash as %2F,
    // one segment, so a raw extra segment never named a workflow. It opens the
    // workflow's Graph, saying which pane was ignored, rather than 'no such
    // workflow' for `wf_1/bogus`.
    const badPane = pane === null && seg.length >= 3 ? last : null
    const idSegs = pane === null && badPane === null ? seg.slice(1) : seg.slice(1, -1)
    const wf = decodeSegment(idSegs.join('/'))
    if (wf === null) return notFound('work/workflows', 'Workflow')
    const params = new URLSearchParams({ wf })
    if (pane !== null) params.append('tab', pane)
    for (const [k, v] of new URLSearchParams(query)) if (k !== 'wf' && (pane === null || k !== 'tab')) params.append(k, v)
    const address = `work/workflows?${params.toString()}`
    return badPane === null ? plain(address) : { address, agentTab: null, notice: { kind: 'ignored', pairs: [['tab', badPane]] } }
  }

  if (seg[0] === 'runs' && seg.length >= 2) {
    // A trailing `/changes` is the run's Changes tab, as on a workflow.
    const last = seg[seg.length - 1] ?? ''
    const pane = seg.length >= 3 && RUN_PANES.includes(last) ? last : null
    const idSegs = pane === null ? seg.slice(1) : seg.slice(1, -1)
    const run = decodeSegment(idSegs.join('/'))
    if (run === null) return notFound('work/runs', 'Run')
    const params = new URLSearchParams({ run })
    if (pane !== null) {
      params.set('tab', pane)
      const given = new URLSearchParams(query)
      for (const k of RUN_PANE_QUERY) {
        const v = given.get(k)
        if (v !== null && v !== '') params.set(k, v)
      }
    }
    return plain(`work/runs?${params.toString()}`)
  }

  if (seg[0] === 'automate' && seg[1] === 'schedules' && seg[2] !== undefined && seg[2] !== '' && (seg.length === 3 || (seg.length === 4 && seg[3] === 'edit'))) {
    const schedule = decodeSegment(seg[2])
    if (schedule === null) return notFound('automate/schedules', 'Schedule')
    const q = new URLSearchParams({ schedule })
    const given = new URLSearchParams(query)
    const rawType = seg[2] === 'new' && seg.length === 3 ? given.get('type') : null
    const type = scheduleTypeOf(rawType)
    if (type !== null) q.set('type', type)
    for (const k of seg.length === 4 ? SCHEDULE_EDIT_PATH_KEYS : SCHEDULE_PATH_KEYS) {
      const v = given.get(k)
      if (v !== null && v !== '') q.set(k, v)
    }
    if (seg.length === 4) q.set('edit', '1')
    // A `?type=` that cannot be a type's name is dropped, and the link says so
    // (issue 524 row 7): the form starts on its first usable type.
    if (rawType !== null && rawType !== '' && type === null) return notFound(`automate/schedules?${q.toString()}`, 'Schedule type')
    return plain(`automate/schedules?${q.toString()}`)
  }

  // One inbox item, `/automate/approvals/<id>`, and the same item at its old
  // address, `/approvals/<id>` (APPROVALS-MOVE, VQ-030): a notification or a
  // saved link still opens the item, the bar rewritten once by App's normalise.
  const approvalId = seg[0] === 'automate' && seg[1] === 'approvals' && seg.length === 3 ? seg[2] : seg[0] === 'approvals' && seg.length === 2 ? seg[1] : undefined
  if (approvalId !== undefined && approvalId !== '') {
    const approval = decodeSegment(approvalId)
    if (approval === null) return notFound('automate/approvals', 'Approval')
    const q = new URLSearchParams({ approval })
    const from = new URLSearchParams(query)
    for (const k of APPROVAL_PATH_KEYS) {
      const v = from.get(k)
      if (v !== null && v !== '') q.set(k, v)
    }
    return plain(`automate/approvals?${q.toString()}`)
  }

  if (seg[0] === 'qa-runs' && seg.length === 2 && seg[1] !== '') {
    const group = decodeSegment(seg[1]!)
    return group === null ? notFound(QA_LINK_ADDRESS, 'QA run') : plain(qaRunAddress(group, new URLSearchParams(query).get('env')))
  }

  // A repository's pages: `/config/repositories/<id>/...`, and the same tail
  // under `/repositories`, where they were until CONFIG-NAV.
  const repoTail = seg[0] === 'repositories' ? seg.slice(1) : seg[0] === 'config' && seg[1] === 'repositories' ? seg.slice(2) : []
  if (repoTail.length >= 1) {
    const at = (q: Record<string, string>) => plain(`config/repositories?${new URLSearchParams(q).toString()}`)
    if (repoTail[0] === 'register' && repoTail.length === 1) {
      const picked = new URLSearchParams(query).get('repo')
      return picked === null || picked === '' ? at({ page: 'register' }) : at({ page: 'register', repo: picked })
    }
    if (repoTail[0] === 'tokens') return repoTail[1] === 'permissions' ? at({ page: 'permissions' }) : at({ page: 'tokens' })
    const repo = decodeSegment(repoTail[0] ?? '')
    if (repo === null) return notFound('config/repositories', 'Repository')
    const tab = repoTail[1]
    const extra: Record<string, string> = {}
    const given = new URLSearchParams(query)
    for (const k of REPO_TAB_QUERY) {
      const v = given.get(k)
      if (v !== null) extra[k] = v
    }
    if (tab === undefined || tab === '' || tab === 'overview') return at({ repo, ...extra })
    // A TAB THIS PAGE DOES NOT HAVE (issue 526 row 14) opens Overview, says
    // so once, and keeps the query the link carried.
    if (!REPO_TABS.includes(tab)) return { ...at({ repo, ...extra }), notice: { kind: 'ignored', pairs: [['tab', tab]] } }
    return at({ repo, tab, ...extra })
  }

  if (seg[0] === 'help' && seg.length >= 2) {
    const topic = hash.replace(/^#/, '')
    // `/help/<group>#<topic>` names the topic; `/help/<group>` the page; the search rides after it.
    return plain((topic !== '' ? `${HELP_ROUTE}/${topic}` : `${HELP_ROUTE}/${seg.slice(1).join('/')}`) + helpSearchQuery(query))
  }

  // The callback's query (`code`, `state`, `error`) is dropped HERE, so the
  // route never holds it and the router's normalise writes a bare path.
  if (path === GITHUB_CALLBACK_PATH) return plain(GITHUB_CALLBACK_ADDRESS)
  // THE KEY LINK'S TOKEN (`t`) IS DROPPED HERE, for the same reason: only the
  // scope enters the route, so no address the router writes can carry it. It
  // lands on Config › Secrets' TypeSafe key form (SSC-UI); App has read the
  // token off the bar first (`secretsLinkToken`).
  if (path === KEY_LINK_PATH) return plain(`${CONFIG_SECRETS_ADDRESS}?${keyLinkView(query)}`)

  // THE SECRETS LINK'S TOKEN (`t`) IS DROPPED HERE, for the key link's reason,
  // on the path the API mints and on the page's own.
  if (path === SECRETS_LINK_PATH || path === CONFIG_SECRETS_PATH) {
    const view = secretsLinkView(query)
    const at = plain(view === '' ? CONFIG_SECRETS_ADDRESS : `${CONFIG_SECRETS_ADDRESS}?${view}`)
    // A refused key is said once, by name only (`secretsLinkRefused`).
    const notice = secretsLinkRefused(query)
    return notice === undefined ? at : { ...at, notice }
  }
  // One workspace's page: the tenant segment kept as written, its tab kept.
  // A tab the page does not have is kept too, so the route says it once
  // ('Ignored tab=x', issue 527) before the bar is written without it.
  if (seg[0] === 'admin' && seg[1] === 'workspaces' && seg.length === 3 && seg[2] !== '') {
    const raw = new URLSearchParams(query).get('tab')
    const tab = workspaceTabIn(query) ?? (raw === null || raw === '' ? null : raw)
    return plain(tab === null || tab === 'people' ? `${WORKSPACES_ADDRESS}/${seg[2]}` : `${WORKSPACES_ADDRESS}/${seg[2]}?${new URLSearchParams({ tab }).toString()}`)
  }
  // A plugin catalogue's pages, the segment kept as written. Config's one-time
  // settings link drops its field and token here and lands on Config › Plugins.
  const pluginPage = pluginPageSegments(seg)
  if (pluginPage !== null) {
    const link = new URLSearchParams(query)
    if (pluginPage[0] === 'config' && (link.get('t') ?? '') !== '') return plain('config/plugins')
    return plain(`${pluginPage[0]}/plugins/${pluginPage[1]}${pluginTabQuery(pluginPage[1], query)}`)
  }
  // People and roles' and Workspace Settings' paths, old and new, open the
  // selected workspace's page (`movedToWorkspacePage`).
  if (path === WORKSPACE_SETUP_PATH) return plain(movedToWorkspacePage(WORKSPACE_SETUP_ADDRESS) ?? WORKSPACE_SETUP_ADDRESS)
  // The Config pages' old paths (CONFIG-NAV). Setup read no query; the others
  // keep theirs, as the new path would.
  const oldConfig = OLD_CONFIG_PATHS[path]
  if (oldConfig !== undefined) {
    const to = query === '' || oldConfig.includes('?') ? oldConfig : `${oldConfig}?${query}`
    // Workspace Settings' unknown `part` opens Settings, said once (issue 526).
    const badPart = oldConfig === 'config/workspace' ? workspacePartRefused(query) : null
    const at = plain(movedToWorkspacePage(to) ?? to)
    return badPart === null ? at : { ...at, notice: { kind: 'ignored', pairs: [badPart] } }
  }

  // THE QA CREDENTIAL LINK'S TOKEN (`t`) AND TARGET ARE DROPPED HERE: the route
  // is the QA targets page alone, so no address the router writes carries them.
  if (QA_LINK_PATH.test(path)) return plain(QA_LINK_ADDRESS)

  // ADMIN › SCHEDULES IS GONE (SCHED-ONE-PAGE, owner decision 2026-10-13):
  // every tenant's schedules are Automate › Schedules' All tenants view, and
  // its old path lands there, the bar rewritten once by App's normalise.
  if (path === '/admin/schedules') return plain('automate/schedules?scope=all')
  // Approvals' old page (APPROVALS-MOVE, VQ-030): `/approvals` lands on
  // `/automate/approvals`, its `?kind=` kept.
  if (path === '/approvals') return plain(query === '' ? 'automate/approvals' : `automate/approvals?${query}`)
  // API reads' old paths, and anything under them (NAV-FOOT, archived issue 1672).
  if (OLD_API_READS_PATHS.some((old) => path === old || path.startsWith(`${old}/`))) return plain(REFERENCE_ADDRESS)

  const fixed = FIXED_BACK[path] ?? SECTION_ROOTS[path] ?? WORK_TAB_PATHS[path]
  // UNDER CAPACITY › LLM PROVIDERS, A PATH THAT IS NOT A SUB-PAGE'S
  // (`/capacity/llm-providers`, `/capacity/llm-providers/nonsense`) is still
  // the tab's: App's `fromAddress` opens Plans, saying when the segment named
  // no page, rather than the 404 page.
  if (fixed === undefined && seg[0] === 'capacity' && seg[1] === 'llm-providers') {
    const at = seg.join('/')
    return plain(query === '' ? at : `${at}?${query}`)
  }
  if (fixed === undefined) return null
  const to = query === '' ? fixed : `${fixed}?${query}`
  // Workspace Settings' unknown `part` opens Settings, said once (issue 526).
  const badPart = fixed === 'config/workspace' ? workspacePartRefused(query) : null
  const at = plain(movedToWorkspacePage(to) ?? to)
  return badPart === null ? at : { ...at, notice: { kind: 'ignored', pairs: [badPart] } }
}

/**
 * Whether a `#...` fragment is an OLD ROUTE rather than an anchor on the page:
 * its head names a section, an alias, a legacy page, Help or API reads. On
 * `/help/<group>` a bare topic id is an anchor, and `help` is not one, so the
 * two never collide. Anything else is left to the browser.
 */
export function isLegacyHash(hash: string, heads: readonly string[], pathname = ''): boolean {
  const h = hash.replace(/^#/, '')
  if (h === '') return false
  // On `/help/...` a bare `#topic` is ALWAYS an in-page anchor. A topic id may
  // equal a section id (`capacity`, help.ts), and the section would win.
  if (pathname.startsWith('/help/') && !h.includes('/')) return false
  const head = h.split(/[/?]/)[0] ?? ''
  return heads.includes(head)
}
