/* eslint-disable testing-library/no-node-access -- the checklist's lines are read by their data-step, as consoleFinish.plugins.test.tsx does */
/**
 * ADMIN › SETUP'S STEP ON THE ADDRESS (issue 527 requirement 10, epic 529).
 * Inside a RouteParamsProvider keyed 'admin/setup' standing in for App's route:
 *
 *   * `?step=<line key>` opens the checklist on that step;
 *   * picking a line writes `step` as a PUSH, so Back undoes it;
 *   * a value that is no line key reads as none (the next step) and is said
 *     once, 'Ignored step=<value>';
 *   * on GitHub's callback page (the route's view is GitHub's own query) a
 *     pick is never written into the view;
 *
 * and, mounted with no provider, a pick still moves the panel.
 *
 * BREAK IT: keep `picked` in useState -> the opens-on and push cases fail;
 * write on the callback page -> its case fails; read with useRouteParam
 * rather than useRouteParamOrLocal -> the mounted-alone case fails.
 *
 * Stubbed fetch only; no network, no credentials. Placeholders only.
 */
import { fireEvent, render, screen, within } from '@testing-library/react'
import { useState, type ReactNode } from 'react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { serve } from './repofixture'

const NOW = Date.parse('2026-10-19T12:00:00Z')

type Mods = {
  setup: typeof import('../AdminSetup')
  finish: typeof import('../consolefinish/ChecklistFinish')
  moments: typeof import('../consolefinish/moments')
  api: typeof import('../api')
  rp: typeof import('../routeParam')
}
let mods: Mods

beforeAll(async () => {
  vi.stubEnv('VITE_LIVE', '1')
  vi.resetModules()
  const [setup, finish, moments, api, rp] = await Promise.all([
    import('../AdminSetup'),
    import('../consolefinish/ChecklistFinish'),
    import('../consolefinish/moments'),
    import('../api'),
    import('../routeParam'),
  ])
  mods = { setup, finish, moments, api, rp }
}, 180_000)

afterEach(() => {
  vi.restoreAllMocks()
})

const state = () => mods.api.normSetupState(mods.moments.momentSetupState('verify-running', NOW))

type Write = { view: string; push: boolean }

function routed(routeKey: string, initial: string, children: ReactNode): Write[] {
  const writes: Write[] = []
  const { RouteParamsProvider } = mods.rp
  function Route() {
    const [view, setView] = useState(initial)
    return (
      <RouteParamsProvider
        value={{
          routeKey,
          view,
          notice: null,
          onView: (next, opts) => {
            writes.push({ view: next, push: opts.push })
            setView(next)
          },
        }}
      >
        {children}
      </RouteParamsProvider>
    )
  }
  render(<Route />)
  return writes
}

const list = () => screen.getByRole('navigation', { name: 'Setup steps' })
const item = (key: string) => list().querySelector<HTMLElement>(`[data-step="${key}"]`)!
const selected = () => list().querySelector<HTMLElement>('[aria-current="step"]')?.closest('[data-step]')?.getAttribute('data-step')
const pick = (key: string) => fireEvent.click(within(item(key)).getAllByRole('button')[0] as HTMLElement)
const notices = () => [...document.querySelectorAll('[role="status"]')].map((e) => (e.textContent ?? '').trim()).filter((t) => t.startsWith('Ignored '))

describe('Admin › Setup: ?step=', () => {
  it('opens on the address’s step, and a pick is a push', () => {
    serve(() => null)
    const st = state()
    const next = mods.finish.nextLineKey(mods.finish.finishLines(st, NOW))
    const target = next === 'team' ? 'accounts' : 'team'
    const writes = routed('admin/setup', `step=${target}`, <mods.setup.AdminSetupPage state={st} now={NOW} />)
    // MUTATION: keep the pick in useState -> the next step is selected.
    expect(selected()).toBe(target)
    pick('smoke')
    expect(writes).toEqual([{ view: 'step=smoke', push: true }])
    expect(selected()).toBe('smoke')
    expect(notices()).toEqual([])
  })

  it('a step that is no line opens the next step and says so once', () => {
    serve(() => null)
    const st = state()
    const next = mods.finish.nextLineKey(mods.finish.finishLines(st, NOW))
    const writes = routed('admin/setup', 'step=bogus', <mods.setup.AdminSetupPage state={st} now={NOW} />)
    expect(selected()).toBe(next)
    // MUTATION: fall back silently -> no notice.
    expect(notices()).toEqual(['Ignored step=bogus'])
    expect(writes).toEqual([])
  })

  it('on the GitHub App callback page a pick is not written into the view', () => {
    serve(() => null)
    const st = state()
    const writes = routed(
      'admin/setup',
      'installation_id=1&setup_action=install',
      <mods.finish.ChecklistFinish state={st} now={NOW} callback={<p>Back from GitHub</p>} />,
    )
    expect(selected()).toBe('github')
    pick('smoke')
    // MUTATION: write the pick there -> GitHub's query gains step=smoke.
    expect(writes).toEqual([])
    expect(notices()).toEqual([])
  })

  it('mounted with no provider, a pick still moves the panel', () => {
    serve(() => null)
    const st = state()
    render(<mods.setup.AdminSetupPage state={st} now={NOW} />)
    pick('smoke')
    expect(selected()).toBe('smoke')
    pick('team')
    expect(selected()).toBe('team')
  })
})
