// The workspace pages' addresses -- Workspace Settings' parts
// (WorkspaceSettings.tsx), the workspace page's tabs (WorkspacePage.tsx) and
// the join page (JoinWorkspace.tsx) -- apart from the pages, so App.tsx reads
// them without loading any of the three.

import { readParam } from './routeParams'

export type WorkspacePart = 'settings' | 'setup' | 'new'

/** The part a route's view names: `part=setup` or `part=new`; anything else is Settings. */
export function workspacePartOf(view: string | null): WorkspacePart {
  const part = readParam('config/workspace', view, 'part')
  return part === 'setup' || part === 'new' ? part : 'settings'
}

/**
 * A `part` Workspace Settings does not have, as the pair its notice names
 * ('Ignored part=x', issue 526); null when the address names none or one of
 * its parts (`settings`, `setup`, `new`).
 */
export function workspacePartRefused(query: string | null): [string, string] | null {
  const part = new URLSearchParams((query ?? '').replace(/^\?/, '')).get('part')
  return part === null || part === '' || part === 'settings' || part === 'setup' || part === 'new' ? null : ['part', part]
}

export type WorkspaceTab = 'people' | 'roles' | 'settings' | 'setup'

export const WORKSPACE_TABS: readonly WorkspaceTab[] = ['people', 'roles', 'settings', 'setup']

/** The tab a query names (`tab=roles`); anything else is People. */
export function workspaceTabOf(view: string | null | undefined): WorkspaceTab {
  const t = readParam('admin/workspaces', view, 'tab')
  return (WORKSPACE_TABS as readonly string[]).includes(t ?? '') ? (t as WorkspaceTab) : 'people'
}

/**
 * A `tab` the workspace page does not have, as the pair its notice names
 * ('Ignored tab=x', issue 527); null when the query names none or one of
 * WORKSPACE_TABS. The page opens People either way.
 */
export function workspaceTabRefused(query: string | null): [string, string] | null {
  const tab = new URLSearchParams((query ?? '').replace(/^\?/, '')).get('tab')
  return tab === null || tab === '' || (WORKSPACE_TABS as readonly string[]).includes(tab) ? null : ['tab', tab]
}

/** The page's path. Not a section and not a tab: only a shared link leads here. */
export const JOIN_PATH = '/join'

/** The code a join link carries in its fragment, on `/join` only; null anywhere else or with none. */
export function joinCodeFrom(pathname: string, hash: string): string | null {
  if (pathname !== JOIN_PATH && pathname !== `${JOIN_PATH}/`) return null
  const code = hash.replace(/^#/, '').trim()
  return code === '' ? null : code
}
