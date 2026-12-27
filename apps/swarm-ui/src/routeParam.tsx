/**
 * `useRouteParam` and `LinkNotice`: the React side of routeParams.ts (issue
 * 520, epic 529).
 *
 * THE ROUTE APP ALREADY HOLDS IS THE ONE SOURCE. The hook reads `view` off
 * RouteParamsContext and writes through its `onView(view, { push })`, never
 * off the browser's address bar or into its session history, so popstate, `go()` and
 * App's normalise effect stay the single place the address is read and
 * written. Without a provider (a screen mounted on its own) it reads the
 * fallback and its setter does nothing.
 */

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'

import { Button } from './components'
import {
  REGISTRY,
  linkNoticeText,
  parseWith,
  prefixedKey,
  refuseOnRoute,
  writeRaw,
  type HistoryKind,
  type LinkNoticeData,
} from './routeParams'

export interface RouteParamsValue {
  /** The route's `<sectionId>/<tab>`, the registry's key. */
  routeKey: string
  /** The route's query, without `?`. */
  view: string
  /** Write a new view: push adds a Back step, replace does not. */
  onView: (view: string, opts: { push: boolean }) => void
  /** The link notice the route opened with, or null. */
  notice: LinkNoticeData | null
  /** Clear the notice (its dismiss control); absent, LinkNotice hides itself. */
  onDismissNotice?: () => void
}

export const RouteParamsContext = createContext<RouteParamsValue | null>(null)

export function RouteParamsProvider({ value, children }: Readonly<{ value: RouteParamsValue; children?: ReactNode }>) {
  return <RouteParamsContext.Provider value={value}>{children}</RouteParamsContext.Provider>
}

export interface RouteParamOptions<T> {
  /** String to value, null for a value it will not take; default the registry's parser, else any non-empty string. */
  parse?: (raw: string) => T | null
  /** What an absent or refused value reads as; writing it removes the key. */
  fallback: T
  /** Default the registry's kind for the key, else replace. */
  history?: HistoryKind
  /** A shared component's prefix (`agent`, `diff`, `ckpt`): the key is written `<prefix>.<name>`. */
  prefix?: string
  /** Value to string; default String. */
  format?: (value: T) => string
}

/**
 * One query key of the route as state: `[value, set]`. `set(null)`, `set('')`
 * or `set(fallback)` removes the key. Throws for a reserved sign-in or
 * one-time link key, as the registry does.
 */
export function useRouteParam<T>(name: string, opts: RouteParamOptions<T>): [T, (value: T | null) => void] {
  const ctx = useContext(RouteParamsContext)
  const routeKey = ctx?.routeKey ?? ''
  const key = opts.prefix === undefined ? name : prefixedKey(opts.prefix, name)
  if (opts.prefix === undefined) refuseOnRoute(routeKey, name)
  const spec = REGISTRY.spec(routeKey, key)
  const parse = opts.parse ?? (spec?.parse as ((raw: string) => T | null) | undefined) ?? ((raw: string) => raw as unknown as T)
  const view = ctx?.view ?? ''
  const raw = ctx === null ? null : new URLSearchParams(view).get(key)
  const value = parseWith(raw, parse, opts.fallback)
  const history = opts.history ?? spec?.history ?? 'replace'
  const format = opts.format ?? String
  const onView = ctx?.onView
  const fallback = opts.fallback
  const set = useCallback(
    (next: T | null) => {
      if (onView === undefined) return
      const s = next === null ? null : format(next)
      const fb = fallback === null ? null : format(fallback)
      const nextView = writeRaw(view, key, s, fb)
      if (nextView === view) return
      onView(nextView, { push: history === 'push' })
    },
    [onView, view, key, history, format, fallback],
  )
  return [value, set]
}

/**
 * `useRouteParam` for a component also drawn where no route is (issue 522:
 * the checkpoint browser, the Logs pane): inside a RouteParamsProvider the
 * key is the route's, as `useRouteParam` reads and writes it; with none it is
 * the component's own state, which starts at the fallback, so the control
 * still works.
 */
export function useRouteParamOrLocal<T>(name: string, opts: RouteParamOptions<T>): [T, (value: T | null) => void] {
  const ctx = useContext(RouteParamsContext)
  const routed = useRouteParam(name, opts)
  const fallback = opts.fallback
  const [local, setLocal] = useState<T>(fallback)
  const setOwn = useCallback((next: T | null) => setLocal(next === null ? fallback : next), [fallback])
  return ctx === null ? [local, setOwn] : routed
}

/**
 * THE ONE LINK NOTICE: 'Ignored x=y' or '<Thing> in this link not found.',
 * drawn as the Pools and Pool limits link notices are (`warn-text`, a status).
 * Its notice is the one given, else the provider's.
 */
export function LinkNotice({ notice, onDismiss }: Readonly<{ notice?: LinkNoticeData | null; onDismiss?: () => void }>) {
  const ctx = useContext(RouteParamsContext)
  const shown = notice === undefined ? ctx?.notice ?? null : notice
  const [hidden, setHidden] = useState<LinkNoticeData | null>(null)
  const dismiss = onDismiss ?? (notice === undefined ? ctx?.onDismissNotice : undefined)
  const words = useMemo(() => (shown === null ? null : linkNoticeText(shown)), [shown])
  if (shown === null || words === null || hidden === shown) return null
  return (
    <div>
      <p className="warn-text" role="status">{words}</p>
      <Button
        kind="ghost"
        size="sm"
        aria-label="Dismiss"
        onClick={() => {
          setHidden(shown)
          dismiss?.()
        }}
      >
        ×
      </Button>
    </div>
  )
}

/**
 * SEVERAL KEYS OF THE ROUTE IN ONE WRITE (issue 526): `write(patch, push)`
 * sets each key of `patch` (null or '' removes it) and hands the router ONE
 * new view, so an interaction that moves several keys is one history step or
 * one in-place replace, never one per key. `view` is the route's query; with
 * no provider it is '' and `write` does nothing.
 */
export function useRouteWrite(): { view: string; write: (patch: Readonly<Record<string, string | null>>, push: boolean) => void } {
  const ctx = useContext(RouteParamsContext)
  const view = ctx?.view ?? ''
  const onView = ctx?.onView
  const write = useCallback(
    (patch: Readonly<Record<string, string | null>>, push: boolean) => {
      if (onView === undefined) return
      let next = view
      for (const [k, v] of Object.entries(patch)) next = writeRaw(next, k, v === '' ? null : v)
      if (next !== view) onView(next, { push })
    },
    [onView, view],
  )
  return { view, write }
}
