/**
 * WORK › AGENTS' QUERY, ON THE LIST AND ON AN OPEN AGENT (issue 522).
 *
 * One view rides on both addresses (`/agents/<tab>` and
 * `/agents/<tab>/<id>/<pane>`): the registry's `work/running` keys and the
 * inspector's, diff viewer's and checkpoint browser's `<prefix>.<name>` keys
 * (routeParams.ts). The list's tab, Recent state and toggles are not in it:
 * they are the path and App's `list` (agentlist.ts).
 *
 * TWO KINDS OF KEY. The LIST'S keys (its filters and sort) describe the list
 * the agent was opened from, so they ride into an opened agent's address and
 * back out to the list. Every other key is the PANE'S (a log stream, an
 * opened checkpoint, a viewer's offset, the theater): it describes what one
 * pane of one agent shows, so it is dropped when the agent, the pane, the
 * artifact, the file or the staged file changes. A link's own query always
 * wins: one that names a list key carries its own, not the reader's.
 *
 * Pure helpers, and the context App hands the inspector: the staged file its
 * address names and the one way a pane says a name in its link was not found.
 */

import { createContext } from 'react'

/** The list's own keys, in registry order: carried into an opened agent and back. */
export const LIST_KEYS = ['profile', 'q', 'owner', 'sort', 'only', 'needs'] as const

export type ListKey = (typeof LIST_KEYS)[number]

function isListKey(k: string): boolean {
  return (LIST_KEYS as readonly string[]).includes(k)
}

function params(view: string | null | undefined): URLSearchParams {
  return new URLSearchParams((view ?? '').replace(/^\?/, ''))
}

/** A view cut in two: the list's keys and the pane's (every other key), each in the order given. */
export function splitView(view: string | null | undefined): { list: string; pane: string } {
  const list = new URLSearchParams()
  const pane = new URLSearchParams()
  for (const [k, v] of params(view)) (isListKey(k) ? list : pane).append(k, v)
  return { list: list.toString(), pane: pane.toString() }
}

/** Two halves joined back into one view: the list's keys first. */
function joinView(...parts: string[]): string {
  return parts.filter((p) => p !== '').join('&')
}

/** What one pane of the Agents route shows: the agent, its pane, and the artifact, file or staged file open in it. */
export interface AgentPlace {
  taskId: string | null
  taskPane: string
  artifact?: string | null
  file?: string | null
  staged?: string | null
}

/** Whether two routes show the same pane of the same agent (both the list counts as one place). */
export function samePlace(a: AgentPlace, b: AgentPlace): boolean {
  if (a.taskId === null || b.taskId === null) return a.taskId === b.taskId
  return (
    a.taskId === b.taskId &&
    a.taskPane === b.taskPane &&
    (a.artifact ?? null) === (b.artifact ?? null) &&
    (a.file ?? null) === (b.file ?? null) &&
    (a.staged ?? null) === (b.staged ?? null)
  )
}

/**
 * Whether a move only opens another file of the same pane (the Changes pane's
 * file list): the diff viewer and the patch window it is drawn in stay on
 * screen, so their keys (`diff.*`, `offset`) still describe it.
 */
function sameViewerOtherFile(a: AgentPlace, b: AgentPlace): boolean {
  return (
    a.taskId !== null &&
    a.taskId === b.taskId &&
    a.taskPane === b.taskPane &&
    (a.artifact ?? null) === (b.artifact ?? null) &&
    (a.staged ?? null) === (b.staged ?? null) &&
    (b.file ?? null) !== null
  )
}

/**
 * The view a navigation within the Agents route lands with: the link's own
 * view, plus the current list keys when the link names none, plus the current
 * pane keys when the link stays on the same place, or only opens another file
 * in the same viewer, and names none of its own. Null for an empty view.
 */
export function carryView(from: AgentPlace & { view?: string | null }, to: AgentPlace & { view?: string | null }): string | null {
  const now = splitView(from.view)
  const link = splitView(to.view)
  const list = link.list !== '' ? link.list : now.list
  const keep = samePlace(from, to) || sameViewerOtherFile(from, to)
  const pane = link.pane !== '' || !keep ? link.pane : now.pane
  const view = joinView(list, pane)
  return view === '' ? null : view
}

/** What a missing name in a pane's link is called in its notice. */
export type NotFoundThing = 'File' | 'Artifact'

export interface AgentRouteValue {
  /** The staged (upstream) file the address names (`/artifacts/staged/<key>`), or null. */
  staged: string | null
  /**
   * The artifact, file or staged file the link named is not there: the route
   * becomes the same pane without it, written in place, with the one notice
   * '<Thing> in this link not found.'.
   */
  notFound: (thing: NotFoundThing) => void
}

/** App's agent route for the inspector's panes; null outside App (a screen mounted alone). */
export const AgentRouteContext = createContext<AgentRouteValue | null>(null)
