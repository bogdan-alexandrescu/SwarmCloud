/**
 * VOICE IT'S BAD LINK VALUES, SAID ONCE (issue 528): Telemetry's and Talk's
 * side of the console's one link notice (`LinkNotice`, routeParam.tsx).
 *
 * `refuse` takes the pairs of the address a page will not honour: they leave
 * the bar in one in-place write, and are held here so the page can still say
 * them. Values are found bad at different times (a range at once, a session
 * once the sessions are read, a turn once its trace is), so a later one joins
 * the notice already shown instead of drawing a second. App's own 'Ignored
 * x=y' for a key the route does not carry is taken over the same way; any
 * other notice of App's stands alone, and this one is not drawn beside it.
 */
import { useCallback, useContext, useEffect, useMemo, useState } from 'react'

import { RouteParamsContext, useRouteWrite } from '../routeParam'
import type { LinkNoticeData } from '../routeParams'

type Pair = [string, string]

/** `held` with `more` after it, one pair per key: the first value said for a key stays. */
const joined = (held: readonly Pair[], more: readonly Pair[]): Pair[] => [...held, ...more.filter(([k]) => !held.some(([h]) => h === k))]

const ignored = (pairs: Pair[]): LinkNoticeData => ({ kind: 'ignored', pairs })

export interface StaleLink {
  /** Take `pairs` off the address in place and say them; `along` are keys removed with them, unsaid. */
  refuse: (pairs: readonly Pair[], along?: readonly string[]) => void
  /** The notice to draw, or null. */
  notice: LinkNoticeData | null
  /** Forget it: dismissed, or the reader has moved on. */
  clear: () => void
}

/** `words` names a refused set its own way (a not-found thing); default 'Ignored x=y'. It must be a stable function. */
export function useStaleLink(words: (pairs: Pair[]) => LinkNoticeData = ignored): StaleLink {
  const ctx = useContext(RouteParamsContext)
  const { write } = useRouteWrite()
  const [pairs, setPairs] = useState<Pair[]>([])
  const refuse = useCallback(
    (more: readonly Pair[], along: readonly string[] = []) => {
      setPairs((held) => joined(held, more))
      write(Object.fromEntries([...more.map(([k]) => k), ...along].map((k) => [k, null])), false)
    },
    [write],
  )
  const clear = useCallback(() => setPairs([]), [])

  const appNotice = ctx?.notice ?? null
  const dismissApp = ctx?.onDismissNotice
  const some = pairs.length > 0
  useEffect(() => {
    if (!some || appNotice?.kind !== 'ignored' || dismissApp === undefined) return
    setPairs((held) => joined(appNotice.pairs, held))
    dismissApp()
  }, [some, appNotice, dismissApp])

  const notice = useMemo(() => (some && appNotice === null ? words(pairs) : null), [some, appNotice, words, pairs])
  return { refuse, notice, clear }
}
