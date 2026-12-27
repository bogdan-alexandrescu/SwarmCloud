/**
 * Issue 521 step 1: the fetch layer's VIEWED workspace (memory only, the
 * address's) and the record of a refused one. The viewed workspace outranks
 * the tab's stored pick without writing it; a real pick clears it; a
 * `tenant_not_member` 403 records the refused id, and for a viewed tenant
 * clears the view and leaves the stored pick as it was.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  TENANT_HEADER,
  TENANT_PREF,
  apiHeaders,
  chooseTenant,
  chosenTenant,
  clearRefusedTenant,
  dropRefusedTenant,
  read,
  refusedTenantSnapshot,
  rememberedTenant,
  route,
  subscribeRefusedTenant,
  subscribeTenant,
  tenantQuery,
  viewTenant,
  write,
} from '../fetch'

const JSON_HEADERS = { 'content-type': 'application/json' }
const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: JSON_HEADERS })
const refused = () =>
  new Response(JSON.stringify({ code: 'tenant_not_member', message: 'not a verified member' }), { status: 403, headers: JSON_HEADERS })

function sentTenants(fetchMock: { mock: { calls: Array<Parameters<typeof fetch>> } }): (string | null)[] {
  return fetchMock.mock.calls.map(([, init]) => new Headers(init?.headers).get(TENANT_HEADER))
}

afterEach(() => {
  viewTenant(null)
  clearRefusedTenant()
  window.sessionStorage.clear()
})

describe('the viewed workspace', () => {
  it('changes chosenTenant and the header without writing sessionStorage', async () => {
    chooseTenant('home-ws')
    viewTenant('linked-ws')
    expect(chosenTenant()).toBe('linked-ws')
    expect(rememberedTenant()).toBe('home-ws')
    expect(window.sessionStorage.getItem(TENANT_PREF)).toBe('home-ws')
    expect(apiHeaders({})).toEqual({ [TENANT_HEADER]: 'linked-ws' })
    expect(tenantQuery(new URLSearchParams()).get('tenant')).toBe('linked-ws')
    const f = vi.fn<typeof fetch>(() => Promise.resolve(ok({ pools: [] })))
    globalThis.fetch = f
    await read(route('/v1/capacity'), () => false)
    await write(route('/v1/tasks'), 'POST', { x: 1 })
    expect(sentTenants(f)).toEqual(['linked-ws', 'linked-ws'])
  })

  it('is never stored, even with no stored pick', () => {
    viewTenant('linked-ws')
    expect(chosenTenant()).toBe('linked-ws')
    expect(window.sessionStorage.getItem(TENANT_PREF)).toBeNull()
    expect(rememberedTenant()).toBeNull()
  })

  it('cleared, restores the stored pick', () => {
    chooseTenant('home-ws')
    viewTenant('linked-ws')
    viewTenant(null)
    expect(chosenTenant()).toBe('home-ws')
  })

  it('is cleared by a real pick', () => {
    viewTenant('linked-ws')
    chooseTenant('other-ws')
    expect(chosenTenant()).toBe('other-ws')
    viewTenant(null)
    expect(chosenTenant()).toBe('other-ws')
    expect(window.sessionStorage.getItem(TENANT_PREF)).toBe('other-ws')
  })

  it('tells tenant listeners once per change of chosenTenant, and not for a no-op', () => {
    chooseTenant('home-ws')
    const fn = vi.fn()
    const off = subscribeTenant(fn)
    viewTenant('linked-ws')
    expect(fn).toHaveBeenCalledTimes(1)
    viewTenant('linked-ws')
    expect(fn).toHaveBeenCalledTimes(1)
    viewTenant('home-ws') // linked-ws -> home-ws: a change
    expect(fn).toHaveBeenCalledTimes(2)
    viewTenant(null) // home-ws viewed -> home-ws stored: chosenTenant does not change
    expect(fn).toHaveBeenCalledTimes(2)
    viewTenant('linked-ws')
    viewTenant(null)
    expect(fn).toHaveBeenCalledTimes(4)
    off()
  })
})

describe('a refused workspace', () => {
  it('on the viewed tenant: clears the view, keeps the stored pick, records the refusal', async () => {
    chooseTenant('home-ws')
    viewTenant('linked-ws')
    const heard = vi.fn()
    const off = subscribeRefusedTenant(heard)
    const f = vi.fn<typeof fetch>().mockResolvedValueOnce(refused()).mockResolvedValueOnce(ok({ pools: [] }))
    globalThis.fetch = f
    const r = await read(route('/v1/capacity'), () => false)
    expect(r.status).toBe('ok')
    expect(sentTenants(f)).toEqual(['linked-ws', 'home-ws'])
    expect(chosenTenant()).toBe('home-ws')
    expect(window.sessionStorage.getItem(TENANT_PREF)).toBe('home-ws')
    expect(refusedTenantSnapshot()).toBe('linked-ws')
    expect(heard).toHaveBeenCalledTimes(1)
    clearRefusedTenant()
    expect(refusedTenantSnapshot()).toBeNull()
    expect(heard).toHaveBeenCalledTimes(2)
    off()
  })

  it('on the stored tenant: drops it and records it', () => {
    chooseTenant('home-ws')
    expect(dropRefusedTenant(403, 'tenant_not_member', 'home-ws')).toBe(true)
    expect(chosenTenant()).toBeNull()
    expect(window.sessionStorage.getItem(TENANT_PREF)).toBeNull()
    expect(refusedTenantSnapshot()).toBe('home-ws')
  })

  it('keeps a switch made while the request was in flight', () => {
    chooseTenant('home-ws')
    viewTenant('linked-ws')
    // The request left with linked-ws; before it was refused the reader picked another.
    chooseTenant('newer-ws')
    expect(dropRefusedTenant(403, 'tenant_not_member', 'linked-ws')).toBe(true)
    expect(chosenTenant()).toBe('newer-ws')
    expect(window.sessionStorage.getItem(TENANT_PREF)).toBe('newer-ws')
    // And a view set while the request was in flight is kept too.
    viewTenant('third-ws')
    expect(dropRefusedTenant(403, 'tenant_not_member', 'newer-ws')).toBe(true)
    expect(chosenTenant()).toBe('third-ws')
    expect(rememberedTenant()).toBe('newer-ws')
  })

  it('a probe read (opts.tenant) records and drops nothing', async () => {
    chooseTenant('home-ws')
    viewTenant('linked-ws')
    const f = vi.fn<typeof fetch>(() => Promise.resolve(refused()))
    globalThis.fetch = f
    const r = await read(route('/v1/capacity'), () => false, { tenant: 'probe-ws' })
    expect(r.status).toBe('error')
    expect(refusedTenantSnapshot()).toBeNull()
    expect(chosenTenant()).toBe('linked-ws')
    expect(rememberedTenant()).toBe('home-ws')
  })

  it('any other 403 records nothing', () => {
    viewTenant('linked-ws')
    expect(dropRefusedTenant(403, 'forbidden', 'linked-ws')).toBe(false)
    expect(refusedTenantSnapshot()).toBeNull()
    expect(chosenTenant()).toBe('linked-ws')
  })
})
