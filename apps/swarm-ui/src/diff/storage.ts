// THE UNIFIED/SPLIT CHOICE IS REMEMBERED, AND THE VIEWER IS CORRECT WITHOUT
// IT. Every read and write is inside try/catch, as Activity.tsx's timeline
// view is: storage throws in a private window and in embedded previews, and
// the viewer then opens unified and keeps the choice for the session only.

export type ViewMode = 'unified' | 'split'

export const VIEW_KEY = 'swarm.diff.view'

export function rememberedViewMode(): ViewMode {
  try {
    return window.localStorage.getItem(VIEW_KEY) === 'split' ? 'split' : 'unified'
  } catch {
    return 'unified'
  }
}

export function rememberViewMode(mode: ViewMode): void {
  try {
    window.localStorage.setItem(VIEW_KEY, mode)
  } catch {
    // Nothing to do: the choice still holds until the viewer unmounts.
  }
}

/**
 * THE MODE IN THE ADDRESS (issue 522): what `diff.view` becomes when the
 * reader chooses `chosen`, given the choice stored before it. Split is always
 * written. Unified is the absence of the key, unless the stored choice was
 * split: a reader whose device remembers split would open a key-less link
 * split, so the link names unified and reproduces what this reader saw.
 */
export function viewParamFor(chosen: ViewMode, storedBefore: ViewMode): ViewMode | null {
  if (chosen === 'split') return 'split'
  return storedBefore === 'split' ? 'unified' : null
}
