// RouteHarness: a test-only RouteParamsProvider over a fake history, so a
// screen mounted on its own reads and writes its route as under App, and a
// test can count the Back steps a write added (issue 520). Nothing here
// touches the browser's address bar or session history.

import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'

import { RouteParamsProvider, type RouteParamsValue } from '../routeParam'
import type { LinkNoticeData } from '../routeParams'

export interface FakeHistory {
  /** Every entry, as `/<path>?<query>`. */
  readonly entries: string[]
  /** The entry shown. */
  index: number
  pushState(path: string): void
  replaceState(path: string): void
  /** Step back one entry, as the browser's Back; nothing at the first. */
  back(): void
  /** Called with the entry shown after back(); the harness listens here as App listens for popstate. */
  listen(fn: (path: string) => void): () => void
}

export function fakeHistory(initial: string): FakeHistory {
  const listeners = new Set<(path: string) => void>()
  const h: FakeHistory = {
    entries: [initial],
    index: 0,
    pushState(path) {
      h.entries.splice(h.index + 1)
      h.entries.push(path)
      h.index = h.entries.length - 1
    },
    replaceState(path) {
      h.entries[h.index] = path
    },
    back() {
      if (h.index === 0) return
      h.index -= 1
      const at = h.entries[h.index]!
      for (const fn of listeners) fn(at)
    },
    listen(fn) {
      listeners.add(fn)
      return () => {
        listeners.delete(fn)
      }
    },
  }
  return h
}

/** `/capacity/holders?pool=x` as its route key (`capacity/holders`), path and view (`pool=x`). */
export function routeOf(path: string): { routeKey: string; pathname: string; view: string } {
  const at = path.indexOf('?')
  const pathname = at === -1 ? path : path.slice(0, at)
  const view = at === -1 ? '' : path.slice(at + 1)
  const routeKey = pathname.split('/').filter((seg) => seg !== '').slice(0, 2).join('/')
  return { routeKey, pathname, view }
}

function joinPath(pathname: string, view: string): string {
  return view === '' ? pathname : `${pathname}?${view}`
}

export function RouteHarness({
  path,
  history,
  notice = null,
  children,
}: Readonly<{
  /** The initial path, `/automate/schedules?tab=runs`. */
  path: string
  /** The fake history to record into; a fresh one when absent. */
  history?: FakeHistory
  notice?: LinkNoticeData | null
  children?: ReactNode
}>) {
  const h = useMemo(() => history ?? fakeHistory(path), [history, path])
  const start = routeOf(path)
  const [view, setView] = useState(start.view)
  const [shown, setShown] = useState<LinkNoticeData | null>(notice)
  useEffect(() => h.listen((p) => setView(routeOf(p).view)), [h])
  const onView = useCallback(
    (next: string, opts: { push: boolean }) => {
      const p = joinPath(start.pathname, next)
      if (opts.push) h.pushState(p)
      else h.replaceState(p)
      setView(next)
    },
    [h, start.pathname],
  )
  const value: RouteParamsValue = {
    routeKey: start.routeKey,
    view,
    onView,
    notice: shown,
    onDismissNotice: () => setShown(null),
  }
  return <RouteParamsProvider value={value}>{children}</RouteParamsProvider>
}
