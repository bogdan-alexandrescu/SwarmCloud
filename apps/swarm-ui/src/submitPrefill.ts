/**
 * A TASK HANDED TO SUBMIT BY ANOTHER SCREEN (GT-GUIDE: the Git tokens page's
 * "Run a test task"; an agent's "Run again"). The handing screen calls
 * `prefillTask` and navigates to `taskPrefillAddress(...)`; the task form
 * opens with the runner chosen, the prompt and the repository filled in, and
 * the person still reads it and presses Submit. Nothing is sent from here.
 *
 * WHAT IS IN THE URL AND WHAT IS NOT (issue 523). The runner profile, by
 * name, and the repository URL ride on the address
 * (`/submit/task?profile=<name>&repo=<url>`), so a reload or a copied link
 * opens the form with them chosen again. THE PROMPT NEVER DOES: it is held in
 * this module only, because a prompt in the URL is a prompt in the history,
 * the referrer and every link a person copies. A reload loses the prompt and
 * keeps the runner and the repository.
 *
 * Read with `peekTaskPrefill` and cleared with `clearTaskPrefill` in an
 * effect, not taken in a state initialiser: strict mode runs an initialiser
 * twice, and a take-and-clear there would hand the second run nothing.
 *
 * It names a runner profile BY NAME, as every caller does (invariant 10):
 * never an image, a command or a resource spec.
 */
export interface TaskPrefill {
  profile: string
  prompt: string
  repositoryUrl: string
}

let pending: TaskPrefill | null = null

export function prefillTask(p: TaskPrefill): void {
  pending = { ...p }
}

export function peekTaskPrefill(): TaskPrefill | null {
  return pending
}

export function clearTaskPrefill(): void {
  pending = null
}

/**
 * The task form's address carrying what may ride in the URL: the profile's
 * name and the repository, each only when non-empty. Never the prompt.
 */
export function taskPrefillAddress(p: Pick<TaskPrefill, 'profile' | 'repositoryUrl'>): string {
  const q = new URLSearchParams()
  if (p.profile !== '') q.set('profile', p.profile)
  if (p.repositoryUrl !== '') q.set('repo', p.repositoryUrl)
  const query = q.toString()
  return query === '' ? 'work/new' : `work/new?${query}`
}
