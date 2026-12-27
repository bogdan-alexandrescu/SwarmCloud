/**
 * ADMIN › WORKSPACES (HOME-ADMIN, part of archived issue 2688; the owner picked a page per
 * workspace for administration, the 'place' mock-up's Workspaces list,
 * 2026-11-03). It was Workspaces you admin (NAV-ADMIN-ROLE; part of archived issue 1633,
 * docs/design/workspace-roles.md §4.8).
 *
 * WHICH WORKSPACES IT LISTS, BY WHO READS IT (`listedWorkspaces`): every group
 * workspace for a platform admin -- the ones they are in and the ones they
 * reach only as a platform admin (`via: "platform_admin"`) alike; the ones a
 * workspace admin administers (`adminWorkspaces`); and for a member, the group
 * workspaces they are in, read only. The caller's own personal workspace is
 * the first row, as the mock-up draws it; other people's never are. Every
 * entry comes from the one read the page made before, `GET /v1/tenants/mine`,
 * and who is a platform admin from `GET /v1/tenants/me`, which the frame reads
 * on every page.
 *
 * FURTHEST BEHIND ON SETUP FIRST (`orderWorkspaces`): each workspace's setup
 * is read for that workspace (`loadWorkspaceSetup`, which names it in
 * `X-Swarm-Tenant` without switching the one in hand, CONFIG-PANEL-E), and the
 * rows are ordered by steps done, fewest first; a workspace whose setup is not
 * read yet, or could not be, is not known to be behind or ahead, so it goes
 * after every measured one. "A to Z" orders by name. A read that failed draws
 * "not read", never done, and a count that needs a read the page lacks says
 * "not known", never 0.
 *
 * EACH ROW, ONE GRID LINE (styles/config.css, the frame's columns): the
 * workspace's name, linking to its own page (`admin/workspaces/<tenant>`); its
 * setup progress (the Config strip's own `SetupProgress`); its roster facts
 * (`rosterFacts`); what waits in it (a failed step, a step to re-check, the
 * next step, or nothing); and the caller's role there. The four Config links
 * a row carried until the workspace page was routed (Workspace Settings, MCP
 * servers, People and roles, Secrets) are gone with the admin routes lane:
 * the row's name opens the page, whose People, Roles and Settings tabs are
 * two of them and whose Setup tab links the other two.
 *
 * THE ROSTER FACTS ARE READ ON THE LIST (the owner picked "Read each
 * workspace's roster on the list", 2026-11-03): per workspace, its roles
 * (`GET /v1/workspace/roles` naming it in `X-Swarm-Tenant`, readable by every
 * role; for a platform admin, `GET /v1/admin/workspaces/{tenant_id}/roles`,
 * which reads a workspace they reach without being in it) and, where the
 * caller administers it, who joined by request (`GET /v1/workspace/members`,
 * admin only, so a member's row never asks for it). A platform admin of N
 * workspaces so makes up to 2N more reads here. A fact whose read failed
 * says "not known", never 0. THE LEAD'S AND A SETUP STEP'S CONFIG LINK NAMES
 * ITS ROW'S WORKSPACE IN ITS HREF (`?workspace=<id>`, issue 521, owner
 * 2026-11-29), not the tab's: the address wins, so the page it lands on reads
 * that workspace, and a plain click goes to that same path without picking
 * anything itself -- a click, a cmd-click and a copied link open the same
 * page. The workspace page views its own (App.tsx `WorkspacePageRoute`).
 *
 * THE LEAD names the administered workspace furthest behind, its next step,
 * and one button, "Open <X>'s Config", which opens that step's Config page in
 * that workspace (CONFIG-ADMIN-POLISH; part of archived issue 2157, S10a).
 *
 * THE ROLE IS THE ONE THE API ACTS ON (VQ-044; part of archived issue 2391): each entry's
 * `role` is `RoleStore.resolve`'s answer, which is `admin` for a platform admin
 * in every group workspace, whatever their stored grant says. So the page
 * never calls it a stored role, and marks such a row "admin as a platform
 * admin", the words People and roles uses for the same answer.
 */
import { useContext, useEffect, useRef, useState, useSyncExternalStore, type MouseEvent as ReactMouseEvent } from 'react'
import { loadAdminWorkspaceRoles, loadMe, loadMyTenants, type TenantChoice } from './api'
import { SetupProgress, behindOf, setupCount, setupNext, setupSteps, type SetupStep } from './ConfigSetup'
import { loadWorkspaceJoined, loadWorkspaceRoster, loadWorkspaceSetup } from './configSetupApi'
import type { Result } from './fetch'
import type { JoinedMembers, OnboardingDoc, WorkspaceRoster } from './types'
import { ButtonLink, Chip, EmptyState, Segmented, routedClick } from './components'
import { InfoTip } from './InfoTip'
import { AdminLead } from './AdminSettings'
import { feedData, notificationsSnapshot, subscribeNotifications } from './notificationFeed'
import { addressToPath, addressToPathIn, workspacePageAddress } from './paths'
import { UrRefresh, UrRegion, useUrRead } from './RepositoriesParts'
import { roleOf } from './roles'
import { LinkNotice, RouteParamsContext, useRouteParamOrLocal } from './routeParam'
import { WORKSPACES_ORDERS, refusedPairs, type WorkspacesOrderKey } from './routeParams'
import { PageHead } from './Shell'
import { adminWorkspaces, isReach, joinsToDecide, nameTenants } from './Spine'
import { WORKSPACE_NEW_ADDRESS } from './WorkspaceSettings'

/** Where "Open <X>'s Config" lands when no step is next: Config's first page, as `/config` does. */
const CONFIG_LANDING = 'config/github'

/** One workspace's own page, `/admin/workspaces/<tenant>` (paths.ts), opened on People. */
export const workspacePagePath = (tenantId: string): string => addressToPath(workspacePageAddress(tenantId))

/** A Config page in one row's workspace: `?workspace=<that id>`, whatever the tab's own (issue 521). */
const configPath = (tenantId: string, to: string): string => addressToPathIn(to, tenantId)

/** Whose list this is: a platform admin's, a workspace admin's, or a member's (read only). */
export type WorkspacesView = 'platform' | 'admin' | 'member'

/**
 * The workspaces the list draws, and as whom. A platform admin is the frame's
 * `is_admin`, or -- with `/me` unread -- any entry the server marks as theirs
 * (a reach entry, or a role resolved from the platform role).
 */
export function listedWorkspaces(
  choices: readonly TenantChoice[],
  platformAdmin: boolean,
): { view: WorkspacesView; listed: TenantChoice[]; personal: TenantChoice | null } {
  const personal = choices.find((c) => c.kind === 'user') ?? null
  const groups = choices.filter((c) => c.kind === 'group')
  if (platformAdmin || choices.some((c) => isReach(c) || c.role?.source === 'platform_admin')) return { view: 'platform', listed: groups, personal }
  const administered = adminWorkspaces(choices)
  if (administered.length > 0) return { view: 'admin', listed: administered, personal }
  return { view: 'member', listed: groups.filter((c) => !isReach(c)), personal }
}

/** The list's order, as the registry's `?order=` names it (routeParams.ts `WORKSPACES_ORDERS`). */
export type WorkspacesOrder = WorkspacesOrderKey

/**
 * Furthest behind first: fewest setup steps done first, ties by name; a
 * workspace whose setup is not read (`steps` null) after every measured one,
 * by name. `name` is A to Z.
 */
export function orderWorkspaces<T extends { name: string; steps: readonly SetupStep[] | null }>(rows: readonly T[], order: WorkspacesOrder): T[] {
  const byName = (a: T, b: T) => a.name.localeCompare(b.name)
  if (order === 'name') return rows.slice().sort(byName)
  const done = (r: T) => (r.steps === null ? Number.POSITIVE_INFINITY : setupCount(r.steps).done)
  return rows.slice().sort((a, b) => done(a) - done(b) || byName(a, b))
}

/** What waits in a workspace, from its setup: a failed step, one to re-check, the next one, or nothing. */
export function setupWaits(steps: readonly SetupStep[] | null): { text: string; tone: 'bad' | 'park' | null }[] {
  if (steps === null) return [{ text: 'not known', tone: null }]
  const held = steps.filter((s) => s.state === 'failed' || s.state === 'stale')
  if (held.length > 0) return held.map((s) => ({ text: `${s.label}: ${s.state === 'failed' ? 'failed' : 'needs a re-check'}`, tone: s.state === 'failed' ? 'bad' : 'park' }))
  const next = setupNext(steps)
  if (next !== null) return [{ text: `${next.label}: waits`, tone: 'park' }]
  const { done, of } = setupCount(steps)
  return [{ text: done === of ? 'nothing waits' : 'not known', tone: null }]
}

export type Fact = { text: string; tone: 'park' | null }

/**
 * A workspace's roster, in the frame's words: its default role, how many hold
 * a role of their own, how many of those hold admin, the roles that wait for
 * their person (held by someone whose only way in, a membership by request,
 * admits nobody since the group was replaced), and the people let in by
 * request. `roster` null is its read failed; `joined` undefined is a read the
 * row does not make (the caller does not administer it), null one that failed.
 */
export function rosterFacts(roster: WorkspaceRoster | null, joined: JoinedMembers | null | undefined): Fact[] {
  if (roster === null) return [{ text: 'roles not known', tone: null }]
  const own = roster.people.length
  const admins = roster.people.filter((p) => p.role === 'admin').length
  const facts: Fact[] = [
    { text: roster.default_role === null || roster.default_role === '' ? 'default role: not known' : `default role: ${roster.default_role}`, tone: null },
    { text: `${own} with a role of their own`, tone: null },
    { text: `${admins} ${admins === 1 ? 'admin' : 'admins'}`, tone: admins === 0 ? 'park' : null },
  ]
  if (joined === undefined) return facts
  if (joined === null) return [...facts, { text: 'let in by request: not known', tone: null }]
  const stale = new Set(joined.members.filter((m) => m.group_changed && m.still_in_group !== true).map((m) => m.email.toLowerCase()))
  const waiting = roster.people.filter((p) => stale.has(p.email.toLowerCase())).length
  if (waiting > 0) facts.push({ text: `${waiting} ${waiting === 1 ? 'role waits' : 'roles wait'} for ${waiting === 1 ? 'its person' : 'their people'}`, tone: 'park' })
  facts.push({ text: `${joined.members.length} let in by request`, tone: null })
  return facts
}

/** The page's sub line, a few words on the surface (issue 81)... */
const SUB_SHORT: Readonly<Record<WorkspacesView, string>> = {
  platform: 'Every group workspace; you are admin in each',
  admin: 'The group workspaces you administer, and your own',
  member: 'The group workspaces you are in, read only',
}

/** ...and the sentences it shortens, behind its (i), word for word. */
const SUB: Readonly<Record<WorkspacesView, string>> = {
  platform: 'Every group workspace; you are admin in each as a platform admin. A workspace’s name opens its page and selects it.',
  admin: 'The group workspaces you administer, and your own. A workspace’s name opens its page and selects it.',
  member: 'The group workspaces you are in, and your own, read only: their admins change them.',
}

function EmptyList({ view }: { view: WorkspacesView | null }) {
  if (view === 'platform') {
    return (
      <EmptyState kind="empty" heading="No group workspace yet">
        No group workspace is registered. Add one with Add a new workspace; your personal workspace is under Profile.
      </EmptyState>
    )
  }
  if (view === 'member') {
    return (
      <EmptyState kind="empty" heading="You are in no group workspace">
        No group workspace lists you. Your personal workspace is yours to change, under Profile.
      </EmptyState>
    )
  }
  return (
    <EmptyState kind="empty" heading="You administer no group workspace">
      No group workspace names you as its admin. Your personal workspace is yours to change, under Profile.
    </EmptyState>
  )
}

/** One read per listed workspace, by tenant id; absent while in flight. `load` is read when the ids change. */
function useNamedReads<T>(ids: readonly string[], load: (id: string, signal: AbortSignal) => Promise<Result<T>>): Readonly<Record<string, Result<T>>> {
  const [reads, setReads] = useState<Record<string, Result<T>>>({})
  const loader = useRef(load)
  loader.current = load
  const key = ids.join('\n')
  useEffect(() => {
    const controller = new AbortController()
    setReads({})
    for (const id of key === '' ? [] : key.split('\n')) {
      void loader.current(id, controller.signal).then((r) => {
        if (!controller.signal.aborted) setReads((was) => ({ ...was, [id]: r }))
      })
    }
    return () => controller.abort()
  }, [key])
  return reads
}

const dataOf = <T,>(r: Result<T> | undefined): T | null => (r !== undefined && (r.status === 'ok' || r.status === 'stale') ? r.data : null)
const docOf = (r: Result<OnboardingDoc> | undefined): OnboardingDoc | null => dataOf(r)

type Open = (e: ReactMouseEvent, tenantId: string, to: string) => void
type Go = (e: ReactMouseEvent, to: string) => void
/** Opens one workspace's page, routed in place. */
type OpenPage = (e: ReactMouseEvent, tenantId: string) => void

/** The counts over the list, and the requests the feed serves: a count the page cannot know says so. */
function Counts({ view, total, setUp, behind }: { view: WorkspacesView; total: number; setUp: number | null; behind: number | null }) {
  const feed = feedData(useSyncExternalStore(subscribeNotifications, notificationsSnapshot, notificationsSnapshot))
  const requests = view === 'platform' ? (typeof feed?.admin_pending === 'number' ? feed.admin_pending : null) : view === 'admin' ? joinsToDecide(feed) : undefined
  const n = (v: number | null) => (v === null ? 'not known' : String(v))
  return (
    <div className="wya-links wya-counts" role="list" aria-label="Workspaces, counted">
      <span role="listitem"><Chip><b>{total}</b> group {total === 1 ? 'workspace' : 'workspaces'}</Chip></span>
      <span role="listitem"><Chip><b>{n(setUp)}</b> set up</Chip></span>
      <span role="listitem"><Chip tone={behind !== null && behind > 0 ? 'park' : undefined}><b>{n(behind)}</b> behind</Chip></span>
      {requests !== undefined && (
        <span role="listitem">
          <Chip href={addressToPath('admin/people')} tone={requests !== null && requests > 0 ? 'park' : undefined}>
            <b>{n(requests)}</b> {requests === 1 ? 'request waits' : 'requests wait'} in Platform people
          </Chip>
        </span>
      )}
    </div>
  )
}

function WorkspaceList({ choices, platformAdmin, open, openPage }: { choices: readonly TenantChoice[]; platformAdmin: boolean; open: Open; openPage: OpenPage }) {
  // THE ORDER RIDES ON THE ADDRESS (issue 527): A to Z is `?order=name`,
  // written in place; Furthest behind is the bare address; a value it does
  // not take is said once. Mounted alone (no route) it is the list's own state.
  const [order, setOrder] = useRouteParamOrLocal<WorkspacesOrder>('order', { fallback: 'behind' })
  const route = useContext(RouteParamsContext)
  const refused = refusedPairs(route?.view, { order: (raw) => (WORKSPACES_ORDERS as readonly string[]).includes(raw) })
  const { view, listed, personal } = listedWorkspaces(choices, platformAdmin)
  const admins = new Set(listed.filter((c) => view === 'platform' || roleOf(c) === 'admin').map((c) => c.tenant_id))
  // `nameTenants` keeps no role, so whose admin role is a platform admin's is read before naming.
  const asPlatformAdmin = new Set(listed.filter((c) => view === 'platform' || c.role?.source === 'platform_admin').map((c) => c.tenant_id))
  const roles = new Map(listed.map((c) => [c.tenant_id, roleOf(c)]))
  const named = nameTenants(listed, null)
  const setups = useNamedReads(named.map((w) => w.tenant_id), loadWorkspaceSetup)
  // A platform admin's roster read is the admin route: it reads a workspace they only reach.
  const rosters = useNamedReads(named.map((w) => w.tenant_id), (id, signal) => (view === 'platform' ? loadAdminWorkspaceRoles(id) : loadWorkspaceRoster(id, signal)))
  // Who joined by request is admin only: a row the caller does not administer never asks.
  const joins = useNamedReads(named.filter((w) => admins.has(w.tenant_id)).map((w) => w.tenant_id), loadWorkspaceJoined)
  if (named.length === 0) return <EmptyList view={view} />
  // Every listed workspace is a group one, so each has four steps.
  const rows = named.map((w) => {
    const read = setups[w.tenant_id]
    const doc = docOf(read)
    return { w, name: w.display_name, read, steps: doc === null ? null : setupSteps(doc, false) }
  })
  const measured = rows.filter((r): r is (typeof rows)[number] & { steps: SetupStep[] } => r.steps !== null)
  const allRead = measured.length === rows.length
  const setUp = allRead ? measured.filter((r) => { const c = setupCount(r.steps); return c.done === c.of }).length : null
  const behind = behindOf(measured.filter((r) => admins.has(r.w.tenant_id)))
  const behindNext = behind === null ? null : setupNext(behind.steps)
  return (
    <>
      <Counts view={view} total={rows.length} setUp={setUp} behind={setUp === null ? null : rows.length - setUp} />
      {behind !== null && (
        <AdminLead
          tone="next"
          kicker="Your workspaces"
          title={`${behind.name} is furthest behind`}
          body={behindNext !== null ? `Next: ${behindNext.label.toLowerCase()} (${behindNext.line}).` : undefined}
          action={
            <ButtonLink kind="primary" href={configPath(behind.w.tenant_id, behindNext?.to ?? CONFIG_LANDING)} onClick={(e) => open(e, behind.w.tenant_id, behindNext?.to ?? CONFIG_LANDING)}>
              Open {behind.name}’s Config
            </ButtonLink>
          }
        />
      )}
      <LinkNotice notice={refused.length === 0 ? null : { kind: 'ignored', pairs: refused }} />
      <Segmented
        small
        label="Order"
        value={order}
        onChange={setOrder}
        options={[
          { key: 'behind', label: 'Furthest behind first' },
          { key: 'name', label: 'A to Z' },
        ]}
      />
      <ul className="wya-list" data-view={view}>
        {personal !== null && (
          <li className="wya-row is-personal" data-tenant={personal.tenant_id}>
            <span className="wya-name">
              <a href={workspacePagePath(personal.tenant_id)} onClick={(e) => openPage(e, personal.tenant_id)}>
                <b>Your workspace</b>
              </a>
              <small>{personal.tenant_id}</small>
            </span>
            <small className="wya-reading">personal · you are its fixed admin · settings under Profile</small>
          </li>
        )}
        {orderWorkspaces(rows, order).map(({ w, read, steps }) => {
          const admin = admins.has(w.tenant_id)
          const role = roles.get(w.tenant_id) ?? null
          const roster = rosters[w.tenant_id]
          const join = joins[w.tenant_id]
          return (
            <li key={w.tenant_id} className="wya-row" data-tenant={w.tenant_id} data-admin={admin ? 'yes' : 'no'}>
              <span className="wya-name">
                <a href={workspacePagePath(w.tenant_id)} onClick={(e) => openPage(e, w.tenant_id)}>
                  <b>{w.display_name}</b>
                </a>
                <small>{w.group !== w.display_name ? w.group : w.tenant_id}</small>
              </span>
              <div className="wya-setup">
                {read === undefined ? (
                  <small className="wya-reading">Reading setup…</small>
                ) : read.status === 'error' ? (
                  <small className="wya-reading">Setup not read: {read.error.message}</small>
                ) : (
                  <SetupProgress name={w.display_name} steps={steps ?? setupSteps(null, false)} onNext={(s, e) => open(e, w.tenant_id, s.to)} nextHref={(s) => configPath(w.tenant_id, s.to)} />
                )}
              </div>
              <span className="wya-facts" aria-label={`Who holds a role in ${w.display_name}`}>
                {roster === undefined || (admin && join === undefined) ? (
                  <small className="wya-facts-note">Reading roles…</small>
                ) : (
                  rosterFacts(dataOf(roster), admin ? dataOf(join) : undefined).map((f) => (
                    <Chip key={f.text} tone={f.tone ?? undefined} faint={f.tone === null}>
                      {f.text}
                    </Chip>
                  ))
                )}
              </span>
              <span className="wya-waits" aria-label={`What waits in ${w.display_name}`}>
                {setupWaits(steps).map((t) => (
                  <Chip key={t.text} tone={t.tone ?? undefined} faint={t.tone === null}>
                    {t.text}
                  </Chip>
                ))}
              </span>
              {asPlatformAdmin.has(w.tenant_id) ? (
                <small className="wya-role" data-via="platform_admin">admin as a platform admin</small>
              ) : (
                <small className="wya-role" data-role={role ?? 'unknown'}>{role === null ? 'your role: not known' : `your role: ${role}`}</small>
              )}
            </li>
          )
        })}
      </ul>
    </>
  )
}

export function WorkspacesYouAdminScreen({ go }: { go: (to: string) => void }) {
  const mine = useUrRead(loadMyTenants, 'mine')
  const me = useUrRead(loadMe, 'me')
  const who = me.state.status === 'ok' || me.state.status === 'stale' ? me.state.data : null
  const platformAdmin = who?.principal.is_admin === true
  const goTo: Go = (e, to) => {
    if (!routedClick(e)) return
    e.preventDefault()
    go(to)
  }
  // The href's own path: App reads the row's workspace off it (the address wins); nothing is picked here.
  const open: Open = (e, tenantId, to) => goTo(e, configPath(tenantId, to))
  const openPage: OpenPage = (e, tenantId) => goTo(e, workspacePageAddress(tenantId))
  const choices = mine.state.status === 'ok' || mine.state.status === 'stale' ? mine.state.data : []
  const view = mine.state.status === 'ok' || mine.state.status === 'stale' ? listedWorkspaces(choices, platformAdmin).view : platformAdmin ? 'platform' : null
  return (
    <div className="ur-page wya-page">
      <PageHead title="Workspaces">
        {view === 'platform' && (
          <ButtonLink kind="primary" href={addressToPath(WORKSPACE_NEW_ADDRESS)} onClick={(e) => goTo(e, WORKSPACE_NEW_ADDRESS)}>
            Add a new workspace
          </ButtonLink>
        )}
        <UrRefresh reads={[mine, me]} ageOf={[mine]} />
      </PageHead>
      <p className="ur-sub">
        {SUB_SHORT[view ?? 'admin']} <InfoTip about="this list" tip={SUB[view ?? 'admin']} />
      </p>
      <UrRegion state={mine.state} route="GET /v1/tenants/mine" what="Your workspaces" plural onRetry={mine.reload} empty={<EmptyList view={view} />}>
        {(data) => <WorkspaceList choices={data} platformAdmin={platformAdmin} open={open} openPage={openPage} />}
      </UrRegion>
    </div>
  )
}
