// THE OUTCOME LEDGER'S CONTRACT AND ITS PURE HALF (archived issue 185).
//
// `GET /v1/outcomes` is the one aggregate the Timeline reads. Its response is
// typed here field for field from the contract the API lane builds against
// (swarm_api/outcomes.py), and nothing in this module computes a figure the
// server serves: the rate, its Wilson interval, the totals, the failure
// classes and the percentiles all arrive computed. Restating any of them here
// would be the mirrored copy this repository keeps paying for -- the server is
// the one implementation, and the UI draws what it says.
//
// What IS here, and why it is pure:
//
//   * the VIEW -- every filter the page has -- as a hash query and back, so a
//     link reproduces the page and the tests can drive it without a DOM;
//   * the view as the route's query string, so the page cannot ask for a
//     parameter combination the contract refuses;
//   * the words a bucket is read out as, in the zone the server bucketed in
//     (the response's `tz`, never the browser's guess at it);
//   * which axis ticks carry a label, at each drawing's width (TS-2, TS-3).
//
// NULL MEANS NOT KNOWN, NEVER ZERO. Every nullable field below is nullable in
// the contract for that reason, and no helper here turns one into a 0.

import type {
  BucketState as ApiBucketState,
  CancelCauseKey as ApiCancelCauseKey,
  CancelSplit as ApiCancelSplit,
  CostCell as ApiCostCell,
  EndedRow as ApiEndedRow,
  EndedRows as ApiEndedRows,
  FailureClassKey as ApiFailureClassKey,
  GroupBy as ApiGroupBy,
  GroupRow as ApiGroupRow,
  LatencyOutcome as ApiLatencyOutcome,
  LatencyRow as ApiLatencyRow,
  LedgerBucketSize as ApiLedgerBucketSize,
  OutcomeBucket as ApiOutcomeBucket,
  OutcomeTotals as ApiOutcomeTotals,
  Outcomes as ApiOutcomes,
  PlatformScope as ApiPlatformScope,
  Rate as ApiRate,
  RowOutcome as ApiRowOutcome,
  Stat as ApiStat,
  TenantScope as ApiTenantScope,
  UnreadReason as ApiUnreadReason,
  WorkflowFailedRow as ApiWorkflowFailedRow,
} from './generated/api-types'
import outcomesConstants from './generated/constants/outcomes.json'
import { refusedPairs } from './routeParams'

// ---------------------------------------------------------------------------
// The response
// ---------------------------------------------------------------------------

// GENERATED SHAPES (part of #72). Every type of the response is the one
// ./generated/api-types.ts declares, generated from `swarm_api/wire_types.py`,
// whose test holds each model to what the route serves at every depth, and a
// drift check fails when the generated file is stale. The unions the page
// switches on (failure classes, cancel causes, bucket sizes, groups, unread
// reasons) are generated from the route's own tuples. What stays here is the
// console's narrowing: a failure-class record keyed by the generated union.

export type LedgerBucketSize = ApiLedgerBucketSize

/** k succeeded of n decided, with its Wilson 95 % interval. null when n = 0. */
export type Rate = ApiRate

export type CancelSplit = ApiCancelSplit

export type CostCell = ApiCostCell

export type FailureClassKey = ApiFailureClassKey

export type CancelCauseKey = ApiCancelCauseKey

export type BucketState = ApiBucketState

export type UnreadReason = ApiUnreadReason

/** One bucket. When `state` is unread, every count below is null. */
export interface OutcomeBucket extends ApiOutcomeBucket {
  failure_classes: Record<FailureClassKey, number> | null
}

export type Stat = ApiStat

export type LatencyOutcome = ApiLatencyOutcome

export type LatencyRow = ApiLatencyRow

export type GroupBy = ApiGroupBy

export type GroupRow = ApiGroupRow

export type WorkflowFailedRow = ApiWorkflowFailedRow

export interface OutcomeTotals extends ApiOutcomeTotals {
  failure_classes: Record<FailureClassKey, number>
}

export type OutcomeScope = ApiTenantScope | ApiPlatformScope

export interface Outcomes extends ApiOutcomes {
  buckets: OutcomeBucket[]
  totals: OutcomeTotals
}

/**
 * THE HEADLINE'S PAYLOAD (archived issue 2422): the page reads `coverage` and `previous` in
 * a second request after first paint, so a payload that decides something
 * before then may lack them. Absent is "not read yet", never empty.
 */
export type OutcomesHead = Omit<Outcomes, 'coverage' | 'previous'> & Partial<Pick<Outcomes, 'coverage' | 'previous'>>

// ---------------------------------------------------------------------------
// The tasks behind one figure (archived issue 116): `rows=…` on the same route
// ---------------------------------------------------------------------------

/**
 * WHAT A FIGURE'S ROWS MAY BE, `swarm_api.outcomes.ROW_OUTCOMES` (the generated
 * union; the list below must equal the generated constants' `row_outcomes`,
 * or the page offers a figure the route refuses). Failed is FAILED +
 * DEAD_LETTERED, the one definition the drawing and the Reliability table use.
 */
export type RowOutcome = ApiRowOutcome
export const ROW_OUTCOMES: readonly RowOutcome[] = ['failed', 'cancelled', 'succeeded']

/** One ended task, as the ledger placed it: by `completed_at`, in the viewer's zone. */
export type EndedRow = ApiEndedRow

/**
 * THE ROWS BEHIND ONE FIGURE, from the fold the figure was counted from, so
 * `total` is the figure and `rows` are the tasks in it (newest end first, at
 * most `rows_max`). `at`/`end` name the bucket, or are null for the span;
 * `key` is the group row under `group`, or null for every row.
 */
export type EndedRows = ApiEndedRows

// ---------------------------------------------------------------------------
// The view: every filter, as the hash carries it
// ---------------------------------------------------------------------------

export const SPANS = ['24h', '7d', '14d', '30d', '90d'] as const
export type Span = (typeof SPANS)[number]

/**
 * 14 DAYS, THE OWNER'S DEFAULT (archived issue 185, 2026-09-25). Long enough that a quiet
 * week and a busy one are both on the page, short enough that every bucket is
 * a day with a readable label at 1440.
 */
export const DEFAULT_SPAN: Span = '14d'

export const BUCKET_CHOICES = ['auto', 'hour', 'day', 'week', 'month'] as const
export type BucketChoice = (typeof BUCKET_CHOICES)[number]

export const KINDS = ['all', 'standalone', 'steps'] as const
export type Kind = (typeof KINDS)[number]

export const GROUPS: readonly GroupBy[] = ['runner_profile', 'submitted_by', 'tenant_id', 'model', 'model_class']

// THE ROUTE'S LIMITS, READ FROM THE GENERATED CONSTANTS SO THE PAGE NEVER ASKS
// FOR WHAT IT REFUSES. Each is `swarm_api.outcomes`'s constant of the same
// name, written to ./generated/constants/outcomes.json by
// `scripts/gen_api_types.py` (part of #72), whose drift check turns CI red when
// the file is stale. The literal lists above stay literal for their types and
// must each equal the same file, or the page offers what the route refuses.

/** At most this many buckets in one read: an hourly 90 days is 2,160, which the route refuses. */
export const MAX_BUCKETS: number = outcomesConstants.max_buckets
/** `bucket=month` needs a span at least this many days long. */
export const MONTH_MIN_DAYS: number = outcomesConstants.month_min_days
/** A span is at most this many days. */
export const MAX_SPAN_DAYS: number = outcomesConstants.max_span_days
/** A complete payload is reused for this many seconds, and only a complete one (`cacheable`). */
export const OUTCOMES_CACHE_S: number = outcomesConstants.outcomes_cache_s

/**
 * THE ONE TENANT THE TOOLBAR NAMES, and only as a one-click exclusion (owner
 * decision on archived issue 185: "the verify tenant is included, with a one-click
 * exclude"). The smoke and verification runs submit under it -- 390 of dev's
 * 730 tasks on 25 Sep -- so in platform scope it can outweigh every real
 * tenant. The button is drawn only when the admin tenant listing actually
 * serves a tenant by this id, and it sends `exclude_tenant`, not an include
 * list, so a tenant created tomorrow is still counted.
 */
export const VERIFY_TENANT = 'verify'

export interface LedgerView {
  /** null when an explicit range is set. */
  span: Span | null
  /** YYYY-MM-DD or an ISO instant with its offset, exactly as sent. */
  since: string | null
  /** Exclusive, as the route reads it. */
  until: string | null
  bucket: BucketChoice
  platform: boolean
  tenant: string[]
  exclude_tenant: string[]
  profile: string[]
  submitted_by: string[]
  kind: Kind
  group: GroupBy
  table: boolean
  /** The view a zoom came from, as its own query string, so the chip can go back. */
  back: string | null
  /**
   * THE FIGURE WHOSE TASKS ARE OPEN (archived issue 116), or null: an outcome, the bucket
   * it was in (its start, as `buckets[i].start` serves it) or null for the
   * span, and the Reliability row (its key under `group`) or null for all.
   * In the address, so the list behind "Failed 21" is a link.
   */
  rows: RowOutcome | null
  at: string | null
  rowsKey: string | null
}

export const DEFAULT_VIEW: LedgerView = {
  span: DEFAULT_SPAN,
  since: null,
  until: null,
  bucket: 'auto',
  platform: false,
  tenant: [],
  exclude_tenant: [],
  profile: [],
  submitted_by: [],
  kind: 'all',
  group: 'runner_profile',
  table: false,
  back: null,
  rows: null,
  at: null,
  rowsKey: null,
}

const isSpan = (s: string | null): s is Span => (SPANS as readonly string[]).includes(s ?? '')
const isBucket = (s: string | null): s is BucketChoice => (BUCKET_CHOICES as readonly string[]).includes(s ?? '')
const isKind = (s: string | null): s is Kind => (KINDS as readonly string[]).includes(s ?? '')
const isGroup = (s: string | null): s is GroupBy => (GROUPS as readonly string[]).includes(s ?? '')
const isRowOutcome = (s: string | null): s is RowOutcome => (ROW_OUTCOMES as readonly string[]).includes(s ?? '')

/** A tenant id is [a-z0-9-] (identity._TENANT_SAFE); anything else never reaches the route. */
const TENANT_ID = /^[a-z0-9-]{1,63}$/
const PROFILE_NAME = /^[a-z0-9][a-z0-9._-]{0,62}$/

function uniq(values: readonly string[]): string[] {
  return Array.from(new Set(values)).sort()
}

/**
 * The hash's query, read into a view. Anything the page could not send is
 * dropped rather than guessed at: an unknown span falls back to the default,
 * a range needs both ends, and the tenant filters exist only in platform scope.
 */
export function parseView(query: string | null | undefined): LedgerView {
  const q = new URLSearchParams((query ?? '').replace(/^\?/, ''))
  const since = q.get('since')
  const until = q.get('until')
  const range = since !== null && since !== '' && until !== null && until !== ''
  const span = q.get('span')
  const bucket = q.get('bucket')
  const kind = q.get('kind')
  const group = q.get('group')
  const rows = q.get('rows')
  const at = q.get('at')
  const rowsKey = q.get('rows_key')
  const tenant = uniq(q.getAll('tenant').filter((t) => TENANT_ID.test(t)))
  const exclude = uniq(q.getAll('exclude_tenant').filter((t) => TENANT_ID.test(t)))
  // Tenant and exclude_tenant are mutually exclusive in the contract; an
  // include list wins, because it is the narrower of the two claims.
  const platform = q.get('scope') === 'platform' || tenant.length > 0 || exclude.length > 0
  const view: LedgerView = {
    span: range ? null : isSpan(span) ? span : DEFAULT_SPAN,
    since: range ? since : null,
    until: range ? until : null,
    bucket: isBucket(bucket) ? bucket : 'auto',
    platform,
    tenant: platform ? tenant : [],
    exclude_tenant: platform && tenant.length === 0 ? exclude : [],
    profile: uniq(q.getAll('profile').filter((p) => PROFILE_NAME.test(p))),
    submitted_by: uniq(q.getAll('submitted_by').map((s) => s.trim().toLowerCase()).filter((s) => s.includes('@'))),
    kind: isKind(kind) ? kind : 'all',
    group: isGroup(group) && (group !== 'tenant_id' || platform) ? group : 'runner_profile',
    table: q.get('table') === '1',
    back: q.get('back'),
    // A bucket or a row narrows a figure's rows; without the figure there is nothing to narrow.
    rows: isRowOutcome(rows) ? rows : null,
    at: isRowOutcome(rows) && at !== null && at !== '' ? at : null,
    rowsKey: isRowOutcome(rows) && rowsKey !== null ? rowsKey : null,
  }
  return monthAllowed(view) ? view : { ...view, bucket: 'auto' }
}

/**
 * WHAT A LINK CARRIED THAT OUTCOMES WILL NOT TAKE (issue 523, row 16), as the
 * `[key, value]` pairs of its 'Ignored x=y' notice. `parseView` keeps its
 * fallbacks; this names what fell back: a span, bucket, kind, grouping or
 * figure (`rows`) that is not one, a bucket or grouping the rest of the link
 * does not allow (month under 60 days, tenant outside platform scope), and a
 * malformed tenant or runner profile name.
 */
export function ledgerRefused(query: string | null | undefined): Array<[string, string]> {
  const v = parseView(query)
  const tenant = (raw: string): boolean => TENANT_ID.test(raw)
  return refusedPairs(query, {
    span: (raw) => isSpan(raw),
    bucket: (raw) => v.bucket === raw,
    kind: (raw) => isKind(raw),
    group: (raw) => v.group === raw,
    rows: (raw) => isRowOutcome(raw),
    tenant,
    exclude_tenant: tenant,
    profile: (raw) => PROFILE_NAME.test(raw),
  })
}

/**
 * The view as the hash writes it: canonical order, defaults left out, so the
 * default page is plain `#work/timeline` and two routes to one view produce
 * one address.
 */
export function serializeView(v: LedgerView): string {
  const q = new URLSearchParams()
  if (v.since !== null && v.until !== null) {
    q.set('since', v.since)
    q.set('until', v.until)
  } else if (v.span !== null && v.span !== DEFAULT_SPAN) {
    q.set('span', v.span)
  }
  if (v.bucket !== 'auto') q.set('bucket', v.bucket)
  if (v.platform && v.tenant.length === 0 && v.exclude_tenant.length === 0) q.set('scope', 'platform')
  for (const t of v.platform ? v.tenant : []) q.append('tenant', t)
  for (const t of v.platform && v.tenant.length === 0 ? v.exclude_tenant : []) q.append('exclude_tenant', t)
  for (const p of v.profile) q.append('profile', p)
  for (const s of v.submitted_by) q.append('submitted_by', s)
  if (v.kind !== 'all') q.set('kind', v.kind)
  if (v.group !== 'runner_profile') q.set('group', v.group)
  if (v.table) q.set('table', '1')
  if (v.back !== null) q.set('back', v.back)
  if (v.rows !== null) {
    q.set('rows', v.rows)
    if (v.at !== null) q.set('at', v.at)
    if (v.rowsKey !== null) q.set('rows_key', v.rowsKey)
  }
  return q.toString()
}

/** Days the view's range covers, or null when it cannot be known without the server. */
export function viewDays(v: LedgerView): number | null {
  if (v.span !== null) return v.span === '24h' ? 1 : Number(v.span.replace('d', ''))
  if (v.since === null || v.until === null) return null
  const a = Date.parse(v.since)
  const b = Date.parse(v.until)
  return Number.isFinite(a) && Number.isFinite(b) ? (b - a) / 86_400_000 : null
}

/** Month buckets over a span under 60 days draw one lonely column: the route refuses it (422), so the page never asks. */
export function monthAllowed(v: LedgerView): boolean {
  if (v.bucket !== 'month') return true
  const d = viewDays(v)
  return d !== null && d >= MONTH_MIN_DAYS
}

/** At most 2,000 buckets: an hourly 90 days is 2,160, which the route refuses. */
export function hourAllowed(v: LedgerView): boolean {
  const d = viewDays(v)
  return d === null || d * 24 <= MAX_BUCKETS
}

/**
 * Why a from-to range cannot be asked for, or null when it can. `from` and
 * `to` are the inclusive YYYY-MM-DD days the inputs hold; `today` is the
 * viewer's day in the zone the page sends as `tz`. The route refuses a
 * `since` in the future and a span over `MAX_SPAN_DAYS` (422), so the apply
 * button is disabled with the reason instead. A range ending in the future is
 * fine: the route clamps `until` to now.
 */
export function rangeRefusal(from: string, to: string, today: string): string | null {
  const day = /^\d{4}-\d{2}-\d{2}$/
  if (!day.test(from) || !day.test(to)) return 'choose both days'
  if (from > to) return 'from is after to'
  if (from > today) return 'from is in the future'
  const days = (Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86_400_000 + 1
  if (days > MAX_SPAN_DAYS) return `at most ${MAX_SPAN_DAYS} days`
  return null
}

/**
 * The route's query for a view. `tz` is REQUIRED by the contract and is the
 * viewer's IANA zone; `compare=previous` is always asked for, because the
 * headline's delta needs the span before this one and the route prices it in.
 * The tenant filters go only in platform scope: in tenant scope the route
 * refuses them (422 `conflicting_scope`) and would name no tenant anyway.
 */
export function outcomesQuery(v: LedgerView, tz: string): URLSearchParams {
  const q = new URLSearchParams()
  q.set('tz', tz)
  if (v.since !== null && v.until !== null) {
    q.set('since', v.since)
    q.set('until', v.until)
  } else {
    q.set('span', v.span ?? DEFAULT_SPAN)
  }
  q.set('bucket', monthAllowed(v) && (v.bucket !== 'hour' || hourAllowed(v)) ? v.bucket : 'auto')
  if (v.platform) {
    q.set('scope', 'platform')
    for (const t of v.tenant) q.append('tenant', t)
    if (v.tenant.length === 0) for (const t of v.exclude_tenant) q.append('exclude_tenant', t)
  }
  for (const p of v.profile) q.append('profile', p)
  for (const s of v.submitted_by) q.append('submitted_by', s)
  if (v.kind !== 'all') q.set('kind', v.kind)
  q.set('group', v.platform || v.group !== 'tenant_id' ? v.group : 'runner_profile')
  q.set('compare', 'previous')
  return q
}

/**
 * The route's query for the open figure's rows (archived issue 116), or null when none is
 * open: the page's own query -- the same filters, span and grouping, so the
 * route serves it from the fold the figures came from -- plus the figure.
 * Only `totals` is asked for beside it, the cheapest section, already folded.
 */
export function rowsQuery(v: LedgerView, tz: string): URLSearchParams | null {
  if (v.rows === null) return null
  const q = outcomesQuery(v, tz)
  q.set('rows', v.rows)
  if (v.at !== null) q.set('rows_at', v.at)
  if (v.rowsKey !== null) q.set('rows_key', v.rowsKey)
  return q
}

/** The view with one figure's rows open: an outcome, in a bucket or the span, in a row or all. */
export function withRows(v: LedgerView, rows: RowOutcome, at: string | null, rowsKey: string | null = null): LedgerView {
  return { ...v, rows, at, rowsKey }
}

/** The number of secondary filters set, for the phone's `Filters · N`. */
export function filtersSet(v: LedgerView): number {
  return (
    (v.bucket !== 'auto' ? 1 : 0) +
    (v.platform ? 1 : 0) +
    (v.tenant.length > 0 || v.exclude_tenant.length > 0 ? 1 : 0) +
    (v.profile.length > 0 ? 1 : 0) +
    (v.submitted_by.length > 0 ? 1 : 0) +
    (v.kind !== 'all' ? 1 : 0)
  )
}

/** The span a view reads, in words: `14d`, or the range's two ends. */
export function spanWords(v: LedgerView): string {
  if (v.span !== null) return v.span
  return 'this range'
}

// ---------------------------------------------------------------------------
// Figures as words
// ---------------------------------------------------------------------------

/** A proportion as a percentage with one decimal and a space before the sign: `90.7 %`. */
export function pct(p: number): string {
  return `${(p * 100).toFixed(1)} %`
}

/** A rate's interval, `86.8–93.5 %`. */
export function interval(r: Rate): string {
  return `${(r.lo * 100).toFixed(1)}–${(r.hi * 100).toFixed(1)} %`
}

/** The whole rate in one clause: `90.7 % (272 of 300 · 95 % 86.8–93.5 %)`. */
export function rateClause(r: Rate): string {
  return `${pct(r.p)} (${r.k} of ${r.n} · 95 % ${interval(r)})`
}

/** A point is filled at five decided or more; below that it is hollow, so 1 of 2 never reads as an outage. */
export const LOW_N = 5

/** Money as the contract serves it (USD), for a person: never a `$0.00` for an absence -- the caller checks for null first. */
export function money(n: number): string {
  if (n === 0) return '$0.00'
  if (Math.abs(n) < 0.01) return `$${n.toFixed(4)}`
  return `$${n.toFixed(2)}`
}

/** Seconds as the shortest honest duration: `48s`, `11m`, `2h 5m`, `1d 3h`. */
export function secs(s: number): string {
  const v = Math.max(0, Math.round(s))
  if (v < 60) return `${v}s`
  const m = Math.floor(v / 60)
  if (m < 60) return v % 60 === 0 || m >= 10 ? `${m}m` : `${m}m ${v % 60}s`
  const h = Math.floor(m / 60)
  if (h < 24) return m % 60 === 0 ? `${h}h` : `${h}h ${m % 60}m`
  const d = Math.floor(h / 24)
  return h % 24 === 0 ? `${d}d` : `${d}d ${h % 24}h`
}

// ---------------------------------------------------------------------------
// Time, in the zone the server bucketed in
// ---------------------------------------------------------------------------

/** The browser's IANA zone, which the route requires; 'UTC' when the runtime will not say. */
export function viewerZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}

/** A bucket start's wall clock in `tz`: its calendar date and its hour. */
export interface Wall {
  /** `2026-09-21`, the date on the zone's calendar. */
  date: string
  hour: number
}

const wallCache = new Map<string, Intl.DateTimeFormat>()

function wallFormat(tz: string): Intl.DateTimeFormat {
  let f = wallCache.get(tz)
  if (f === undefined) {
    f = new Intl.DateTimeFormat('en-CA', {
      timeZone: tz,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      hourCycle: 'h23',
    })
    wallCache.set(tz, f)
  }
  return f
}

export function wallOf(iso: string, tz: string): Wall {
  const parts = wallFormat(tz).formatToParts(new Date(iso))
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? ''
  return { date: `${get('year')}-${get('month')}-${get('day')}`, hour: Number(get('hour')) % 24 }
}

function fmt(iso: string, tz: string, opts: Intl.DateTimeFormatOptions): string {
  return new Date(iso).toLocaleString(undefined, { timeZone: tz, ...opts })
}

/** The date an axis prints: `Sep 21` (or the locale's order). */
export function dateLabel(iso: string, tz: string): string {
  return fmt(iso, tz, { day: 'numeric', month: 'short' })
}

/** An hour as an axis prints it: `08 PM` (or the locale's). */
export function hourLabel(iso: string, tz: string): string {
  return fmt(iso, tz, { hour: '2-digit' })
}

/** The label an axis tick carries for a bucket, before any thinning. */
export function tickLabel(iso: string, bucket: LedgerBucketSize, tz: string): string {
  if (bucket === 'hour') return hourLabel(iso, tz)
  if (bucket === 'month') return fmt(iso, tz, { month: 'short' })
  return dateLabel(iso, tz)
}

/**
 * A bucket's FULL name, for the readout and a column's accessible name (TS-9):
 * the date and hour of an hour, the date and weekday of a day, `week of` its
 * Monday, a month with its year. Never the axis's thinned label.
 */
export function bucketName(iso: string, bucket: LedgerBucketSize, tz: string): string {
  if (bucket === 'hour') return `${dateLabel(iso, tz)} ${hourLabel(iso, tz)}`
  if (bucket === 'day') return `${dateLabel(iso, tz)} · ${fmt(iso, tz, { weekday: 'short' })}`
  if (bucket === 'week') return `week of ${dateLabel(iso, tz)}`
  return fmt(iso, tz, { month: 'long', year: 'numeric' })
}

/** A short instant for the facts line: `Sep 12, 00:00`. */
export function instantLabel(iso: string, tz: string): string {
  return fmt(iso, tz, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
}

/**
 * HOW OLD A READ MAY BE AND STILL END AT 'now': five minutes. The pages
 * re-read the ledger well inside that, so a live page always says 'now'; a
 * read older than this is one the page is showing from before.
 */
export const LEDGER_NOW_MS = 5 * 60_000

/**
 * `Sep 12, 00:00 → now`: the range the server resolved and bucketed, in its zone.
 *
 * 'NOW' IS THE READER'S, NOT THE READ'S (visual QA 5b:QA-014, 2026-10-22).
 * A range that ran to its own `generated_at` printed 'now' however long ago
 * that was: the fixture's ledger, generated on Sep 25, read 'Sep 12, 00:00 →
 * now, 14d' with the clock at Oct 19, a span the page never read. It ends at
 * 'now' only while the read is within `LEDGER_NOW_MS` of `now`, and at its
 * own instant otherwise.
 */
export function ledgerRange(d: Pick<Outcomes, 'since' | 'until' | 'generated_at' | 'tz'>, now: number = Date.now()): string {
  const generated = Date.parse(d.generated_at)
  const toNow = Math.abs(Date.parse(d.until) - generated) < 2_000 && Math.abs(now - generated) < LEDGER_NOW_MS
  return `${instantLabel(d.since, d.tz)} → ${toNow ? 'now' : instantLabel(d.until, d.tz)}`
}

/** A named span's length, `24h` or `30d`, in ms; null for anything else. */
export function spanLengthMs(span: string): number | null {
  const m = /^(\d+)([hd])$/.exec(span)
  return m === null ? null : Number(m[1]) * (m[2] === 'h' ? 3_600_000 : 86_400_000)
}

/**
 * HOW A NAMED SPAN WAS ALIGNED (QA G3-08, 2026-10-07). The route starts a
 * span on a bucket boundary, so Outcomes' `24h` is whole hours from 22:00
 * while Lanes' `24h` is the last 24 hours to the minute -- one label, two
 * spans, two sets of numbers on one page. Null for a from–to range and for a
 * span the route did not move.
 */
export function alignedWords(d: Pick<Outcomes, 'requested' | 'since' | 'until' | 'generated_at' | 'tz' | 'bucket'>): string | null {
  const span = d.requested.span
  const ms = span === null ? null : spanLengthMs(span)
  if (span === null || ms === null) return null
  if (Math.abs(Date.parse(d.generated_at) - ms - Date.parse(d.since)) < 60_000) return null
  return `${span} · ${d.bucket}-aligned from ${instantLabel(d.since, d.tz)}`
}

/**
 * Which columns of an hourly axis begin a day on the zone's calendar: the
 * first column, and every one whose date differs from the one before it.
 * Nothing longer than an hour starts a day part-way through an axis.
 */
export function dayStarts(walls: readonly Wall[], bucket: LedgerBucketSize): boolean[] {
  return walls.map((w, i) => bucket === 'hour' && (i === 0 || walls[i - 1]!.date !== w.date))
}

/**
 * The labels under an axis, `''` where a tick carries none.
 *
 * `stride` is how many columns a label needs, from the drawing's column pitch.
 * TWO RULES FROM TS-2 SURVIVE EVERY WIDTH: an hour is not a time without its
 * day, so the first column of each day carries the DATE and is always
 * labelled; and no label lands within a stride before a day's date, so a date
 * never has a neighbour's label pressed against it.
 *
 * `clock` (TS-3, owner decision 2026-09-25): at phone width an hourly axis
 * labels every third hour ON THE CLOCK -- 00, 03, 06 -- whatever its length,
 * so the ticks read as a scale and not as an accident of where the span began.
 */
export function axisLabels(
  starts: readonly string[],
  bucket: LedgerBucketSize,
  tz: string,
  stride: number,
  clock: number | null = null,
): string[] {
  const walls = starts.map((s) => wallOf(s, tz))
  const day = dayStarts(walls, bucket)
  const step = Math.max(1, Math.ceil(stride))
  const dayWithin = (i: number): boolean => {
    for (let j = 1; j < step; j++) if (day[i + j] === true) return true
    return false
  }
  const out = starts.map(() => '')
  let last = -Infinity
  starts.forEach((s, i) => {
    if (day[i] === true) {
      // The chart's first column starts a day only because the chart starts
      // there; when the real boundary is within a stride, the boundary wins.
      if (i === 0 && step > 1 && dayWithin(0)) return
      out[i] = dateLabel(s, tz)
      last = i
      return
    }
    if (clock !== null && bucket === 'hour' && walls[i]!.hour % clock !== 0) return
    if (i - last < step) return
    if (step > 1 && dayWithin(i)) return
    out[i] = tickLabel(s, bucket, tz)
    last = i
  })
  return out
}

// ---------------------------------------------------------------------------
// A bucket as a sentence
// ---------------------------------------------------------------------------

/** Why a bucket was not read, in the reader's words. */
export function unreadWords(r: UnreadReason | null): string {
  if (r === 'derive_budget') return 'not built yet: past this read’s budget'
  if (r === 'too_large') return 'too large to read'
  if (r === 'read_failed') return 'the read failed'
  return 'not read'
}

/** A bucket size as a plural unit: `hours`, `days`, `weeks`, `months`. */
export function unitWord(bucket: LedgerBucketSize): string {
  return bucket === 'hour' ? 'hours' : `${bucket}s`
}

/**
 * HOW MUCH OF THE SPAN EVERY TOTAL COVERS (TS-9). The route sums `totals`,
 * `retries`, `latency`, `groups` and `workflows_failed` over the buckets it
 * READ, and serves an unread bucket with no numbers at all. So a total is a
 * floor whenever one bucket was not read, and when none was read every "0" in
 * the payload is a sum over nothing -- not a measurement. Every figure the
 * page draws from the payload asks this first:
 *
 *   * `complete` -- draw the figure plainly;
 *   * partial   -- draw it, with the partial mark and `read of n <unit>`;
 *   * `none`    -- draw NO figure: the not-read mark, never a zero, never a
 *                  "real zero" and never "no finished work", which would
 *                  each claim something was measured.
 */
export interface SpanCoverage {
  complete: boolean
  none: boolean
  read: number
  of: number
  unit: string
  /** Why the unread buckets were not read, in the reader's words, each once. */
  reasons: string[]
}

export function spanCoverage(d: Outcomes): SpanCoverage {
  const t = d.totals
  const reasons: string[] = []
  for (const b of d.buckets) {
    if (b.state !== 'unread') continue
    const w = unreadWords(b.unread_reason)
    if (!reasons.includes(w)) reasons.push(w)
  }
  return {
    complete: t.complete,
    none: t.buckets_read === 0,
    read: t.buckets_read,
    of: t.buckets,
    unit: unitWord(d.bucket),
    reasons,
  }
}

/**
 * `coverage.days`'s unit, in words, for a count of `n`: `UTC days` in tenant
 * scope, `workspace-days` in platform scope (a reader's word is workspace,
 * VQ-056; the rollup's document is still per tenant). The route counts rollup documents,
 * one per tenant per UTC day, so "56 days sealed" over a 14-day platform view
 * of four tenants would name a unit the figure is not in.
 */
export function dayDocWords(d: Pick<Outcomes, 'scope'>, n: number): string {
  if (d.scope.kind === 'platform') return n === 1 ? 'workspace-day' : 'workspace-days'
  return n === 1 ? 'UTC day' : 'UTC days'
}

/**
 * Whether the route kept this payload for reuse. It caches a payload only
 * when every bucket was read, the previous span's too (`swarm_api.outcomes`
 * `read`), so that a re-read continues a partial build instead of being handed
 * the same gaps for a minute. A partial payload therefore must not say
 * "cached".
 */
export function cacheable(d: OutcomesHead): boolean {
  // No `previous` in the payload: the read did not ask for it, so only the span decides.
  return d.totals.complete && (d.previous === undefined || d.previous === null || d.previous.complete)
}

/** The not-read words for a span nobody read, with no digit in them: the figure slot's words. */
export function nothingReadWords(c: SpanCoverage): string {
  const why = c.reasons.length > 0 ? ` · ${c.reasons.join(' · ')}` : ''
  return `none of this span’s ${c.unit} could be read${why}`
}

/** Whether a sealed-or-open bucket measured nothing at all -- a MEASURED zero, drawn as the axis tick. */
export function measuredNothing(b: OutcomeBucket): boolean {
  return b.state !== 'unread' && (b.ended ?? 0) === 0 && (b.submitted ?? 0) === 0
}

/**
 * The accessible name of a bucket's column: its full name and every count,
 * or `not read` and the reason with no count at all.
 */
export function bucketSaid(b: OutcomeBucket, bucket: LedgerBucketSize, tz: string): string {
  const name = bucketName(b.start, bucket, tz)
  if (b.state === 'unread') return `${name}: not read, ${unreadWords(b.unread_reason)}. No count is shown for it.`
  const c = b.cancelled
  const parts = [
    `${b.succeeded ?? 0} succeeded`,
    `${(b.failed ?? 0) + (b.dead_lettered ?? 0)} failed`,
    b.rate === null ? 'no rate, nothing decided' : `rate ${pct(b.rate.p)} (${b.rate.k} of ${b.rate.n}, 95 % ${interval(b.rate)})`,
    `${c?.total ?? 0} cancelled, ${(c?.after_failure ?? 0) + (c?.workflow_sweep ?? 0)} after a failure, ${c?.after_cancel ?? 0} after a cancel`,
    `${b.submitted ?? 0} submitted`,
  ]
  const when = b.in_progress ? ', so far' : b.state === 'open' ? ', still settling' : ''
  return `${name}${when}: ${parts.join(', ')}`
}
