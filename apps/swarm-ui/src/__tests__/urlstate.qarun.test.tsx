// THE QA RUN PAGE KEEPS ITS ENVIRONMENT IN THE URL (issue 523, rows 20, 22, 23).
//
//   * /qa-runs/<id>?env=<name> opens on that environment; the Environment
//     switch pushes env= through the route, so Back returns to the one before;
//     an env the group does not have says so once and opens the first;
//   * the lead banner's 'Open QA targets' and 'Open its workflow' are links
//     with an href, drawn as buttons, and a plain click goes in the app;
//   * the plugin interview's 'Back to Needs you' is a link to /agents/live.
//
// BREAK IT: keep the switch in useState -- env= opens the first column and a
// switch calls no onView. Leave the banner's controls buttons -- no href.
//
// Stubbed fetch; no network, no credentials.

import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { serve } from './repofixture'

const WAIT = { timeout: 6000 }
const realFetch = globalThis.fetch
const GROUP = 'qrg_' + '5e'.repeat(8)
const TARGET = 'qat_' + '2c'.repeat(8)
const WF_STAGING = 'wf_' + 'a1'.repeat(10)
const WF_PRODUCTION = 'wf_' + 'b2'.repeat(10)

type Json = Record<string, unknown>

function leg(environment: string, over: Json = {}): Json {
  return { environment, state: 'submitted', workflow_id: null, browser_steps: ['capture-g1'], reason: null, workflow_state: null, ...over }
}

function group(legs: Json[]): Json {
  return {
    qa_run: {
      group_id: GROUP, tenant_id: 'eng', target_id: TARGET, revision: 4, file: 'issues', browser_tool: null,
      schedule_id: null, by: 'vera@example.com', at: '2026-10-23T21:12:00+00:00', legs,
    },
  }
}

function workflow(id: string, state: string): Json {
  return {
    workflow: { workflow_id: id, state, tenant_id: 'eng', created_at: '2026-10-23T21:12:01+00:00', steps: [{ step_id: 'report' }] },
    tasks: [{ id: `task_${id}_report`, step_id: 'report', workflow_id: id, state, tenant_id: 'eng' }],
  }
}

function target(): Json {
  return {
    qa_target: {
      id: TARGET, tenant_id: 'eng', name: 'Studio', revision: 4, screens: [{ id: 'home', path: '/' }],
      environments: ['staging', 'production'].map((name) => ({
        name, host: `${name}.example.test`, environment: name === 'production' ? 'production' : 'non_production', discovered: [],
      })),
    },
  }
}

function live(legs: Json[]) {
  const answers: Record<string, Json> = {
    [`/v1/qa-runs/${GROUP}`]: group(legs),
    [`/v1/workflows/${WF_STAGING}`]: workflow(WF_STAGING, 'SUCCEEDED'),
    [`/v1/workflows/${WF_PRODUCTION}`]: workflow(WF_PRODUCTION, 'RUNNING'),
    [`/v1/qa-targets/${TARGET}`]: target(),
  }
  serve((m, url) => {
    const body = m === 'GET' ? answers[url.split('?')[0] ?? ''] : undefined
    return body === undefined ? null : { status: 200, body }
  })
  vi.stubEnv('VITE_LIVE', '1')
  vi.resetModules()
}

const BOTH_ENDED = [
  leg('staging', { workflow_id: WF_STAGING, workflow_state: 'SUCCEEDED' }),
  leg('production', { workflow_id: WF_PRODUCTION, workflow_state: 'SUCCEEDED' }),
]

async function mountRun(view: string, go = vi.fn(), onView = vi.fn()) {
  const { QaRunGroupScreen } = await import('../QaRunGroup')
  const { RouteParamsProvider } = await import('../routeParam')
  const q = new URLSearchParams({ qarun: GROUP })
  for (const [k, v] of new URLSearchParams(view)) q.set(k, v)
  render(
    <RouteParamsProvider value={{ routeKey: 'config/repositories', view: q.toString(), onView, notice: null }}>
      <QaRunGroupScreen groupId={GROUP} go={go} />
    </RouteParamsProvider>,
  )
  await waitFor(() => expect(legs()).toHaveLength(2), WAIT)
  return { go, onView }
}

// One column per leg; on a desktop every column is drawn, and `is-off` marks
// the ones a phone hides behind the switch (qarungroup.css), so hidden ones count.
const legs = () => screen.queryAllByRole('region', { name: / leg$/, hidden: true })
const shownLeg = () => legs().filter((l) => !l.classList.contains('is-off')).map((l) => l.getAttribute('aria-label')?.replace(/ leg$/, ''))
// The switch is drawn on a phone only, so it is found among hidden elements too.
// (A hidden element's accessible name is empty, so it is found by its text.)
const switchButton = (env: string) => screen.getByText(env, { selector: '[aria-label="Environment"] button' })

/** Click as a browser would; true when the click was left to the browser (no preventDefault), which jsdom then does not navigate. */
function clickLeftToBrowser(el: Element, init: MouseEventInit = {}): boolean {
  let left = false
  const after = (e: Event) => {
    left = !e.defaultPrevented
    e.preventDefault()
  }
  window.addEventListener('click', after, { once: true })
  fireEvent.click(el, init)
  return left
}

afterEach(() => {
  globalThis.fetch = realFetch
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  localStorage.clear()
  sessionStorage.clear()
})

describe('/qa-runs/<id>?env=: the environment is the route’s', () => {
  it('env=<second> opens on the second environment', async () => {
    live(BOTH_ENDED)
    await mountRun('env=production')
    expect(shownLeg()).toEqual(['production'])
    expect(switchButton('production').getAttribute('aria-pressed')).toBe('true')
    expect(screen.queryByText(/in this link not found/)).toBeNull()
  })

  it('no env= opens the first; a switch pushes env= through the route', async () => {
    live(BOTH_ENDED)
    const { onView } = await mountRun('')
    expect(shownLeg()).toEqual(['staging'])
    fireEvent.click(switchButton('production'))
    expect(onView).toHaveBeenCalledTimes(1)
    const [written, opts] = onView.mock.calls[0] as [string, { push: boolean }]
    expect(new URLSearchParams(written).get('env')).toBe('production')
    expect(new URLSearchParams(written).get('qarun')).toBe(GROUP)
    expect(opts).toEqual({ push: true })
  })

  it('an env the group does not have says so once and opens the first', async () => {
    live(BOTH_ENDED)
    await mountRun('env=preview')
    expect(shownLeg()).toEqual(['staging'])
    expect(screen.getAllByText('Environment in this link not found.')).toHaveLength(1)
  })
})

describe('the lead banner’s controls are links drawn as buttons', () => {
  it('Open QA targets has an href, and a plain click goes in the app', async () => {
    live(BOTH_ENDED)
    const { go } = await mountRun('')
    const link = await screen.findByRole('link', { name: 'Open QA targets' }, WAIT)
    expect(link.getAttribute('href')).toMatch(/^\/config\/repositories/)
    expect(link.className).toMatch(/c-btn/)
    expect(clickLeftToBrowser(link)).toBe(false)
    expect(go).toHaveBeenCalledTimes(1)
  })

  it('Open its workflow has the running workflow’s href', async () => {
    live([
      leg('staging', { workflow_id: WF_STAGING, workflow_state: 'SUCCEEDED' }),
      leg('production', { workflow_id: WF_PRODUCTION, workflow_state: 'RUNNING' }),
    ])
    const { go } = await mountRun('')
    const link = await screen.findByRole('link', { name: 'Open its workflow' }, WAIT)
    expect(link.getAttribute('href')).toBe(`/workflows/${WF_PRODUCTION}`)
    expect(link.className).toMatch(/c-btn/)
    expect(clickLeftToBrowser(link, { ctrlKey: true })).toBe(true)
    expect(go).not.toHaveBeenCalled()
  })

  it('a not-started leg’s Open QA targets is a link too', async () => {
    live([leg('staging', { workflow_id: WF_STAGING, workflow_state: 'SUCCEEDED' }), leg('production')])
    await mountRun('')
    const link = await screen.findByRole('link', { name: 'Open QA targets' }, WAIT)
    expect(link.getAttribute('href')).toMatch(/^\/config\/repositories/)
  })
})

describe('the interview’s Back to Needs you', () => {
  it('is a link to /agents/live drawn as a button', async () => {
    const { BackToNeedsYou } = await import('../InterviewPage')
    const go = vi.fn()
    render(<BackToNeedsYou go={go} />)
    const link = screen.getByRole('link', { name: 'Back to Needs you' })
    expect(link.getAttribute('href')).toBe('/agents/live')
    expect(link.className).toMatch(/c-btn/)
    expect(clickLeftToBrowser(link)).toBe(false)
    expect(go).toHaveBeenCalledWith('work/running/live')
  })
})
