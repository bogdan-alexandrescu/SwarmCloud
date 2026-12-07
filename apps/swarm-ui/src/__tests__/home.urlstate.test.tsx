/* eslint-disable testing-library/no-node-access -- the sections are found by their ids and the jump links by their markup, as home.worklists.test.tsx reads them */
// HOME KEEPS ITS #SECTION (issue 522, row 31).
//
// WHAT EACH CASE HOLDS:
//   * the app opened at /#home-work keeps that address (the normalise effect
//     no longer rewrites it to /) and scrolls the Your work section into view,
//     once, after the page's reads have drawn it;
//   * a fragment that is an old hash address is still resolved as one, never
//     kept on Home;
//   * each jump link in Home's head is an anchor with href="#<section id>", and
//     a click writes that fragment with replaceState, never a pushState.
//
// The whole App runs on the fixture build, as home.test.tsx's routed cases do.
// No network, no credentials.

import { act, fireEvent, render, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../App'
import { HOME_JUMPS } from '../Home'
import { screenLoaded } from './screenLoaded'

/** Every element scrollIntoView was called on, in order (jsdom draws no layout). */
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
})

afterEach(() => {
  vi.restoreAllMocks()
  window.history.replaceState(null, '', '/')
})

const bar = () => window.location.pathname + window.location.hash

/** Past the fixture reads (30-220 ms each) and a few renders after them. */
async function aWhile(ms = 600): Promise<void> {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, ms))
  })
}

describe('Home keeps #<section> on / and scrolls to it', () => {
  it('opened at /#home-work keeps the address and scrolls Your work into view once', async () => {
    window.history.replaceState(null, '', '/#home-work')
    render(<App />)
    await screenLoaded()
    await waitFor(() => expect(scrolled.some((el) => el.id === 'home-work'), 'Your work was never scrolled to').toBe(true), { timeout: 5_000 })
    expect(bar()).toBe('/#home-work')
    // Once: a later read or render does not pull the reader back.
    await aWhile()
    expect(scrolled.filter((el) => el.id === 'home-work')).toHaveLength(1)
    expect(bar()).toBe('/#home-work')
    // Scrolled after the section's reads drew it, not at the empty first frame.
    expect(document.getElementById('home-work')?.textContent).not.toContain('not read yet')
  })

  it.each(HOME_JUMPS.map((j) => j.id))('/#%s is kept and scrolled to', async (id) => {
    window.history.replaceState(null, '', `/#${id}`)
    render(<App />)
    await screenLoaded()
    await waitFor(() => expect(scrolled.some((el) => el.id === id)).toBe(true), { timeout: 5_000 })
    expect(bar()).toBe(`/#${id}`)
  })

  it('an old hash address on / is still resolved as one, not kept as a section', async () => {
    window.history.replaceState(null, '', '/#work/running/recent')
    render(<App />)
    await screenLoaded()
    await waitFor(() => expect(window.location.pathname).toBe('/agents/recent'))
    expect(window.location.hash).toBe('')
  })
})

describe("Home's jump links write the fragment in place", () => {
  it('each is an anchor with href="#<section id>"; a click replaces the fragment, never pushes', async () => {
    window.history.replaceState(null, '', '/')
    render(<App />)
    await screenLoaded()
    const head = await waitFor(() => {
      const el = document.querySelector<HTMLElement>('.hm-headchips')
      expect(el).not.toBeNull()
      return el!
    })
    const links = [...head.querySelectorAll<HTMLAnchorElement>('a.hm-hc')]
    expect(links.length).toBeGreaterThan(0)
    for (const a of links) {
      const href = a.getAttribute('href') ?? ''
      expect(href).toMatch(/^#home-/)
      expect(document.getElementById(href.slice(1)), `${href} names no section`).not.toBeNull()
    }
    const push = vi.spyOn(window.history, 'pushState')
    const replace = vi.spyOn(window.history, 'replaceState')
    for (const a of links) {
      scrolled = []
      replace.mockClear()
      fireEvent.click(a)
      const id = a.getAttribute('href')!.slice(1)
      expect(window.location.hash).toBe(`#${id}`)
      expect(window.location.pathname).toBe('/')
      expect(replace).toHaveBeenCalled()
      expect(scrolled.map((el) => el.id)).toContain(id)
    }
    await aWhile(200)
    expect(push).not.toHaveBeenCalled()
    expect(bar()).toBe('/#home-work')
  })
})
