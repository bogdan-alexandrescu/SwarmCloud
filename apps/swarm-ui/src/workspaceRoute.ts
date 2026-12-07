/**
 * THE ADDRESS'S WORKSPACE, BOUND TO THE WORKSPACE IN HAND (issue 521, step 2).
 * workspaceAddress.ts is the pure half (which routes are scoped, the read and
 * write of `?workspace=<id>`); this is App's half: reading the key off a
 * location onto the route, writing it back, and keeping the route and the
 * tenant store (fetch.ts) one, in history as the owner decided (2026-11-29):
 *
 *   * THE ADDRESS WINS. A scoped route naming a workspace other than the one
 *     in hand picks it (`chooseTenant`) -- a pasted link, a reload, Back and
 *     Forward alike. The tab's remembered choice follows the address on
 *     purpose, so the next page that names none (Help, Admin) and the nav's
 *     links stay in the workspace the reader is looking at.
 *   * NO WORKSPACE NAMED: the remembered pick, else the default `/v1/tenants/me`
 *     names, is written into the route in place (the normalise effect
 *     REPLACES the bar). A null pick is never turned into a stored one.
 *   * A SWITCH PUSHES: a pick this module did not make moves a scoped route to
 *     the same page naming the new workspace with `pushState`, so Back returns
 *     to the previous workspace's page; "Back to default" pushes the default's
 *     id once `me` names it.
 *   * NOT A MEMBER: a refused workspace the route names (fetch.ts
 *     `refusedTenantSnapshot`) clears it with ONE notice, 'Workspace in this
 *     link not found.', in place (no push), and the default is then named in
 *     place, so one Back leaves the page. A refused workspace PAGE
 *     (`/admin/workspaces/<tenant>`) is set to the Workspaces list in place.
 *   * /admin/workspaces/<tenant> VIEWS its workspace (`viewTenant`), memory
 *     only, for that page alone: leaving it returns the tab to its own.
 *
 * Naming a workspace in the address GRANTS NOTHING: the console sends it as
 * `X-Swarm-Tenant`, which only selects among the memberships the API itself
 * verifies (403 `tenant_not_member` otherwise). CONTRACT invariant 9 is the
 * API's, untouched.
 */
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type MutableRefObject } from 'react'

import { loadMe } from './api'
import { chooseTenant, chosenTenant, clearRefusedTenant, refusedTenantSnapshot, subscribeRefusedTenant, subscribeTenant, viewTenant } from './fetch'
import type { LinkNoticeData } from './routeParams'
import { isWorkspaceScoped, setLinkWorkspace, withWorkspace, withoutWorkspace, workspaceIn } from './workspaceAddress'

/** The part of App's Route this module reads and writes. */
export interface WorkspaceRouted {
  sectionId: string
  tab: string
  missing?: string | null
  /** The workspace the address names, on a workspace-scoped route only. */
  workspace?: string | null
  notice?: LinkNoticeData | null
}

/** The one notice for a workspace the reader is not in (routeParams.ts `linkNoticeText`). */
export const WORKSPACE_NOT_FOUND: LinkNoticeData = { kind: 'not-found', thing: 'Workspace' }

/** Whether a route's address carries `?workspace=`: a page of this console whose reads the workspace scopes. */
export function routeIsScoped(r: WorkspaceRouted): boolean {
  return r.missing == null && isWorkspaceScoped(r.sectionId, r.tab)
}

/**
 * A route read off a location's query: `parse` sees the query WITHOUT the
 * workspace key, and the key goes on the route, when that route is scoped --
 * so no scoped page says 'Ignored workspace=...' and no screen's view holds
 * it. A route that is not scoped is parsed from the query exactly as given.
 */
export function readWorkspace<R extends WorkspaceRouted>(search: string, parse: (search: string) => R): R {
  const rest = withoutWorkspace(search)
  if (rest === search) return parse(search)
  const r = parse(rest)
  if (!routeIsScoped(r)) return parse(search)
  const id = workspaceIn(search)
  return id === null ? r : { ...r, workspace: id }
}

/** `path` with the route's workspace as its last query pair, on a scoped route naming one. */
export function writeWorkspace(r: WorkspaceRouted, path: string): string {
  return r.workspace && routeIsScoped(r) ? withWorkspace(path, r.workspace) : path
}

function hereNow(): string {
  return window.location.pathname + window.location.search + window.location.hash
}

interface Binding<R extends WorkspaceRouted> {
  at: R
  setAt: (r: R | ((was: R) => R)) => void
  /** App's ref to the route in force, which a push updates before its render. */
  atNow: MutableRefObject<R>
  pathFor: (r: R) => string
  /** The workspace `/admin/workspaces/<tenant>` is about, or null on any other route. */
  pageTenant: string | null
  /** The Workspaces list, where a refused workspace page lands. */
  workspacesList: () => R
}

/** Keep the route's workspace and the tenant store one (see the module comment). */
export function useWorkspaceAddress<R extends WorkspaceRouted>({ at, setAt, atNow, pathFor, pageTenant, workspacesList }: Binding<R>): void {
  const tenant = useSyncExternalStore(subscribeTenant, chosenTenant, chosenTenant)
  const refused = useSyncExternalStore(subscribeRefusedTenant, refusedTenantSnapshot, refusedTenantSnapshot)
  // The workspace in hand as this module last left it: a change to anything
  // else was made elsewhere -- the switcher, its toast, Back to default, a refusal.
  const ours = useRef<string | null>(tenant)
  // The default `me` names while no workspace is picked.
  const [fallback, setFallback] = useState<string | null>(null)
  const fallbackNow = useRef(fallback)
  fallbackNow.current = fallback
  // Back to default on a scoped page: pushed once `me` names the default.
  const pushDefault = useRef(false)
  const scoped = routeIsScoped(at)
  const named = scoped ? (at.workspace ?? null) : null
  // THE LINKS NAME THE WORKSPACE IN HAND (step 3): the one a scoped address
  // names, else the tab's pick, else the default -- on Help and Admin too, so
  // a link to /runs drawn there opens where the reader is. Null only while
  // nothing is known, when the links are bare and App names the route's in
  // place once it is. Set HERE, during App's render and before its children
  // render, because every href is computed at render: an effect would run
  // after the spine and the page had drawn theirs with the previous one. It
  // is a pure function of this render's state, so a repeated or abandoned
  // render writes the same value, and the layout effect below re-asserts the
  // committed one. On /admin/workspaces/<tenant> the workspace in hand is the
  // one the page views (`chosenTenant` answers it while viewed), so a link
  // drawn there -- its Setup tab's Config pages, the spine's -- names it.
  const linkTo = named ?? tenant ?? fallback
  setLinkWorkspace(linkTo)

  const push = (next: R) => {
    const path = pathFor(next)
    if (hereNow() !== path) window.history.pushState(null, '', path)
    atNow.current = next
    setAt(next)
  }

  // THE ADDRESS WINS, and the workspace page views its own. A LAYOUT effect,
  // like `beginScreenReads`, so it has run before any screen's effect reads.
  useLayoutEffect(() => {
    setLinkWorkspace(linkTo)
    // An unmounted App draws no links: a screen drawn alone after it writes bare hrefs again.
    return () => setLinkWorkspace(null)
  }, [linkTo])

  useLayoutEffect(() => {
    viewTenant(pageTenant)
    if (named !== null && named !== (chosenTenant() ?? fallbackNow.current)) chooseTenant(named)
    ours.current = chosenTenant()
    // Only a change of the address re-applies it: a switch is the store's to make.
  }, [named, pageTenant])

  // THE DEFAULT, read while nothing is picked: a frame read, de-duplicated with the shell's.
  useEffect(() => {
    if (tenant !== null) return
    let live = true
    void loadMe({ frame: true }).then((r) => {
      if (!live || chosenTenant() !== null) return
      if (r.status === 'ok' || r.status === 'stale') setFallback(r.data.tenant.tenant_id)
    })
    return () => {
      live = false
    }
  }, [tenant])

  // A SWITCH PUSHES; A REFUSAL IS SAID ONCE AND REPLACES.
  useEffect(() => {
    const gone = refusedTenantSnapshot()
    if (gone !== null) {
      ours.current = chosenTenant()
      pushDefault.current = false
      clearRefusedTenant()
      const r = atNow.current
      if (routeIsScoped(r) && r.workspace === gone) setAt({ ...r, workspace: null, notice: WORKSPACE_NOT_FOUND })
      else if (pageTenant === gone) setAt({ ...workspacesList(), notice: WORKSPACE_NOT_FOUND })
      return
    }
    // Read live: an earlier render's effect may run after this module's own pick.
    const now = chosenTenant()
    if (now === ours.current) return
    ours.current = now
    const r = atNow.current
    if (!routeIsScoped(r)) return
    if (now === null) {
      pushDefault.current = true
      if (fallbackNow.current !== null) {
        pushDefault.current = false
        push({ ...r, workspace: fallbackNow.current, notice: null })
      }
      return
    }
    push({ ...r, workspace: now, notice: null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tenant, refused])

  // NO WORKSPACE NAMED: the one in hand, in place; and Back to default's push once the default is known.
  useEffect(() => {
    if (!scoped) {
      pushDefault.current = false
      return
    }
    const picked = chosenTenant()
    const inHand = picked ?? fallback
    if (inHand === null) return
    if (pushDefault.current && picked === null) {
      pushDefault.current = false
      if (atNow.current.workspace !== inHand) push({ ...atNow.current, workspace: inHand, notice: null })
      return
    }
    if (!atNow.current.workspace) setAt((r) => (routeIsScoped(r) && !r.workspace ? { ...r, workspace: inHand } : r))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scoped, named, tenant, fallback])
}
