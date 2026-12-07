/* eslint-disable testing-library/no-node-access -- the tabs, rows, theater and diff rows are read by their markup and attributes, as agents.urlstate.list.test.tsx and diff/urlstate.test.tsx read them */
// ISSUE 522'S ACCEPTANCE WALK, THROUGH THE MOUNTED APP.
//
// Each case opens the whole App at an address, on the fixture build (the
// in-memory reads api.ts answers when VITE_LIVE is unset), and checks what a
// reader sees and what the bar says -- the checks of the issue that jsdom can
// show:
//   1. Live -> Recent is a history entry, and Back returns to Live;
//   2. a pasted /agents/recent?profile=..&q=..&owner=..&sort=spent opens
//      Recent with those controls set and the rows filtered;
//   3. /agents/recent?state=bogus opens Recent with one notice
//      'Ignored state=bogus' and the bar rewritten to /agents/recent;
//   4. /logs?agent.stream=stderr&agent.attempt=2 opens attempt 2's stderr;
//   5. ckpt.open opens that checkpoint's files, choosing a file pushes
//      ckpt.file, and Back closes the file with the checkpoint still open;
//   6. diff.view=split draws the Changes pane's diff split;
//   7. /artifacts/nope says 'Artifact in this link not found.' once and the
//      bar is the pane's address;
//   8. /changes/nope says 'File in this link not found.' once, likewise;
//   9. theater=1&wf=<id> survives the list following the agent's group
//      (onGroup), and a remount (a reload) opens the theater again;
//  10. /#home-work keeps the address and scrolls Your work into view.
//
// The one read replaced is the agent's `diff.patch` artifact: the fixture's is
// a placeholder line with no files, and the diff viewer needs a patch to draw.
// No network, no credentials.

import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ArtifactContent } from '../types'
import { withoutWorkspace } from '../workspaceAddress'
import { screenLoaded } from './screenLoaded'

const PATCH = [
  'diff --git a/src/app/config.ts b/src/app/config.ts',
  'index 1111111..2222222 100644',
  '--- a/src/app/config.ts',
  '+++ b/src/app/config.ts',
  '@@ -1,2 +1,2 @@',
  ' export const region = 1',
  '-export const zone = 1',
  '+export const zone = 2',
  '',
].join('\n')

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  return {
    ...actual,
    loadArtifactContent: async (taskId: string, name: string, options?: { offset?: number; limitBytes?: number }) => {
      if (name !== 'diff.patch') return actual.loadArtifactContent(taskId, name, options)
      const content: ArtifactContent = {
        task_id: taskId,
        tenant_id: 'eng',
        attempt_id: 'att_1',
        artifact: { name, bytes: PATCH.length, uri: null },
        status: 'ok',
        detail: null,
        key: 'k',
        uri: null,
        content: PATCH,
        total_bytes: PATCH.length,
        offset: 0,
        returned_bytes: PATCH.length,
        next_offset: null,
        truncated: false,
        redacted: true,
        redaction_count: 0,
        redaction: { applied_at_read_time: true, rules: 9 },
      }
      return { status: 'ok' as const, data: content, fetchedAt: Date.now() }
    },
  }
})

const { App } = await import('../App')

/** The fixture agents the walk opens (api.ts `fixtureTaskRows`). */
const RUNNING = 'task_a073aff5' // RUNNING, three attempts, checkpoints on attempt 3
const FINISHED = 'task_99284d38' // SUCCEEDED: report.md and diff.patch
const BROWSER = 'task_b40e5a1c' // RUNNING claude-code-browser, the fixture's live browser
const WF = 'wf_audit_01'

const WAIT = { timeout: 10_000 }

/** Every element scrollIntoView was called on (jsdom draws no layout). */
let scrolled: Element[] = []

beforeEach(() => {
  scrolled = []
  Object.defineProperty(Element.prototype, 'scrollIntoView', {
    configurable: true,
    writable: true,
    value: function (this: Element) {
      scrolled.push(this)
    },
  })
  vi.stubGlobal('innerWidth', 1280)
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  localStorage.clear()
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})

/** The bar, without the workspace key App names once the tenant is known (issue 521). */
function bar(): string {
  return decodeURIComponent(window.location.pathname + withoutWorkspace(window.location.search))
}

function query(): URLSearchParams {
  return new URLSearchParams(withoutWorkspace(window.location.search))
}

async function open(path: string) {
  window.history.replaceState(null, '', path)
  const page = render(<App />)
  await screenLoaded()
  return page
}

/** The browser's Back: a traversal, answered by App's popstate listener. */
async function back(): Promise<void> {
  const moved = new Promise<void>((resolve) => window.addEventListener('popstate', () => resolve(), { once: true }))
  window.history.back()
  await act(async () => {
    await moved
  })
}

function notices(): string[] {
  return [...document.querySelectorAll('[role="status"]')]
    .map((el) => (el.textContent ?? '').replace(/\s+/g, ' ').trim())
    .filter((t) => /^Ignored |in this link not found\.$/.test(t))
}

function listTab(id: string): HTMLAnchorElement {
  const el = document.querySelector<HTMLAnchorElement>(`.ag-list-tabs a[role="tab"][href^="/agents/${id}"]`)
  expect(el, `no ${id} tab link`).not.toBeNull()
  return el!
}

const selectedTab = () => document.querySelector('.ag-list-tabs [role="tab"][aria-selected="true"]')?.getAttribute('href')?.split(/[?#]/)[0]

describe("issue 522's acceptance walk, through the mounted App", () => {
  it('1. Live -> Recent pushes, and Back returns to Live', async () => {
    await open('/agents/live')
    await waitFor(() => expect(selectedTab()).toBe('/agents/live'), WAIT)
    const push = vi.spyOn(window.history, 'pushState')
    fireEvent.click(listTab('recent'))
    await waitFor(() => expect(selectedTab()).toBe('/agents/recent'))
    expect(bar()).toBe('/agents/recent')
    expect(push).toHaveBeenCalledTimes(1)
    await back()
    await waitFor(() => expect(selectedTab()).toBe('/agents/live'))
    expect(bar()).toBe('/agents/live')
  })

  it('2. a pasted Recent link with profile, q, owner and sort opens with them set and the rows filtered', async () => {
    const link = '/agents/recent?profile=claude-code&q=restore&owner=alice&sort=spent'
    await open(link)
    await waitFor(() => expect(document.querySelector('[data-task-id="task_8e33a3de"]')).not.toBeNull(), WAIT)
    expect(selectedTab()).toBe('/agents/recent')
    const q = query()
    expect([q.get('profile'), q.get('q'), q.get('owner'), q.get('sort')]).toEqual(['claude-code', 'restore', 'alice', 'spent'])
    // Filtered: the restore runbook's rows, and none of the other finished agents.
    expect(document.querySelector(`[data-task-id="${FINISHED}"]`)).toBeNull()
    expect(document.querySelector('[data-task-id="task_fan_0"]')).toBeNull()
    expect(screen.getAllByDisplayValue('restore').length).toBeGreaterThan(0)
  })

  it("3. ?state=bogus opens Recent with one 'Ignored state=bogus' and the bar rewritten", async () => {
    await open('/agents/recent?state=bogus')
    await waitFor(() => expect(selectedTab()).toBe('/agents/recent'), WAIT)
    await waitFor(() => expect(notices()).toEqual(['Ignored state=bogus']))
    expect(bar()).toBe('/agents/recent')
  })

  it('4. /logs?agent.stream=stderr&agent.attempt=2 opens attempt 2 on stderr', async () => {
    await open(`/agents/live/${RUNNING}/logs?agent.stream=stderr&agent.attempt=2`)
    const picker = await screen.findByRole('combobox', { name: 'Attempt, by generation' }, WAIT)
    await waitFor(() => expect((picker as HTMLSelectElement).value).toBe('att_aff5_2'), WAIT)
    expect(document.querySelector('.ag-logs-body')?.getAttribute('aria-label')).toMatch(/stderr/i)
    expect(query().get('agent.stream')).toBe('stderr')
    expect(query().get('agent.attempt')).toBe('2')
    expect(notices()).toEqual([])
  })

  it('5. ckpt.open opens the checkpoint; choosing a file pushes ckpt.file; Back closes the file', async () => {
    await open(`/agents/live/${RUNNING}/checkpoints?ckpt.open=att_aff5_3/ckpt_0002`)
    const files = await screen.findByRole('region', { name: 'Checkpoint ckpt_0002 files' }, WAIT)
    const file = await waitFor(() => {
      const el = files.querySelector<HTMLButtonElement>('button[data-path="progress/step-0001.md"]')
      expect(el, 'progress/step-0001.md is not listed').not.toBeNull()
      return el!
    }, WAIT)
    const push = vi.spyOn(window.history, 'pushState')
    fireEvent.click(file)
    await waitFor(() => expect(query().get('ckpt.file')).toBe('progress/step-0001.md'))
    expect(push).toHaveBeenCalledTimes(1)
    expect(query().get('ckpt.open')).toBe('att_aff5_3/ckpt_0002')
    await back()
    await waitFor(() => expect(query().get('ckpt.file')).toBeNull())
    expect(query().get('ckpt.open')).toBe('att_aff5_3/ckpt_0002')
    expect(screen.getByRole('region', { name: 'Checkpoint ckpt_0002 files' })).toBeTruthy()
  })

  it('6. diff.view=split draws the Changes pane split', async () => {
    await open(`/agents/recent/${FINISHED}/changes?diff.view=split`)
    await waitFor(() => expect(document.querySelector('.diff-rows')?.getAttribute('data-mode')).toBe('split'), WAIT)
    expect(query().get('diff.view')).toBe('split')
  })

  it("7. /artifacts/nope says 'Artifact in this link not found.' once and the bar is the pane's", async () => {
    await open(`/agents/recent/${FINISHED}/artifacts/nope`)
    await waitFor(() => expect(notices()).toEqual(['Artifact in this link not found.']), WAIT)
    expect(bar()).toBe(`/agents/recent/${FINISHED}/artifacts`)
  })

  it("8. /changes/nope says 'File in this link not found.' once and the bar is the pane's", async () => {
    await open(`/agents/recent/${FINISHED}/changes/nope`)
    await waitFor(() => expect(notices()).toEqual(['File in this link not found.']), WAIT)
    expect(bar()).toBe(`/agents/recent/${FINISHED}/changes`)
  })

  it('9. theater=1 and wf survive the list following the agent, and a remount opens the theater again', async () => {
    // Opened under Recent: the agent is running, so the list follows it to
    // Live (onGroup), a route write that must keep the theater and its wf.
    const page = await open(`/agents/recent/${BROWSER}/browser?theater=1&wf=${WF}`)
    await waitFor(() => expect(window.location.pathname).toBe(`/agents/live/${BROWSER}/browser`), WAIT)
    await waitFor(() => expect(document.querySelector('[data-theater]')).not.toBeNull(), WAIT)
    expect(query().get('theater')).toBe('1')
    expect(query().get('wf')).toBe(WF)
    // A reload: the same address, mounted afresh, opens the theater again.
    const at = window.location.pathname + window.location.search
    page.unmount()
    window.history.replaceState(null, '', at)
    render(<App />)
    await screenLoaded()
    await waitFor(() => expect(document.querySelector('[data-theater]')).not.toBeNull(), WAIT)
    expect(window.location.pathname).toBe(`/agents/live/${BROWSER}/browser`)
    expect(query().get('theater')).toBe('1')
    expect(query().get('wf')).toBe(WF)
  })

  it('10. /#home-work keeps the address and scrolls Your work into view', async () => {
    await open('/#home-work')
    await waitFor(() => expect(scrolled.some((el) => el.id === 'home-work')).toBe(true), WAIT)
    expect(window.location.pathname + window.location.hash).toBe('/#home-work')
  })
})
