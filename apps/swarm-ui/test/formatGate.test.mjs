// The format gate, exercised rather than read (part of #78).
//
// CI's `format check` step runs `npm run format:check`, which is
// `prettier --check .` with .prettierrc.json and .prettierignore. The gate is
// worth something only if a misformatted file fails it, `prettier --write`
// brings that file to the style the tree uses, and the files the ignore list
// names are skipped. So each test writes a throwaway file, runs the real
// Prettier CLI with the real config over it and reads the exit code and the
// text; nothing here reads the config as text. The mutation each test catches:
//
//   - fails --check: a script that ran `--write` or `--list-different || true`
//     in CI, or a config Prettier could not find, would let it through.
//   - --write then --check: a config with `semi: true` or double quotes would
//     leave semicolons or double quotes in the rewritten file.
//   - src/generated/ skipped: an ignore file Prettier did not read would fail
//     the check on the generated API types, which no hand may reformat.

import test from 'node:test'
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { readFileSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const PACKAGE_DIR = fileURLToPath(new URL('..', import.meta.url))
const PRETTIER_BIN = join(PACKAGE_DIR, 'node_modules', 'prettier', 'bin', 'prettier.cjs')

// Semicolons, double quotes and cramped spacing: every option the config sets
// is wrong here.
const MISFORMATTED = 'const greeting = "hello";\nexport function probe(): string {return greeting + "!";}\n'

// One file per test, named at runtime so parallel runs never share it. The
// name starts with a dot because test/no-company-name.test.mjs, which runs
// beside this file, lists every non-dot file under the package once and reads
// each later: a probe that came and went in between would fail it with ENOENT.
// Prettier checks a dotfile it is given by name -- the first test below shows
// it -- so the src/generated/ test is skipped by .prettierignore, not by the dot.
function withProbe(dir, body) {
  const name = `${dir}/.format-probe-${randomBytes(6).toString('hex')}.ts`
  writeFileSync(join(PACKAGE_DIR, name), MISFORMATTED)
  try {
    return body(name)
  } finally {
    rmSync(join(PACKAGE_DIR, name), { force: true })
  }
}

function prettier(...args) {
  return spawnSync(process.execPath, [PRETTIER_BIN, ...args], { cwd: PACKAGE_DIR, encoding: 'utf8' })
}

function output(run) {
  return `exit ${run.status}\n${run.stdout}${run.stderr}`
}

test('a misformatted file fails the format check', () => {
  withProbe('test', (name) => {
    const run = prettier('--check', name)
    assert.notEqual(run.status, 0, output(run))
    assert.match(run.stdout + run.stderr, /format-probe-/)
  })
})

test('the same file passes once prettier --write has applied the config', () => {
  withProbe('test', (name) => {
    const write = prettier('--write', name)
    assert.equal(write.status, 0, output(write))
    const check = prettier('--check', name)
    assert.equal(check.status, 0, output(check))
    const text = readFileSync(join(PACKAGE_DIR, name), 'utf8')
    assert.doesNotMatch(text, /;\s*$/m, text)
    assert.doesNotMatch(text, /"/, text)
    assert.match(text, /'hello'/, text)
  })
})

test('a misformatted file under src/generated/ is skipped by .prettierignore', () => {
  withProbe('src/generated', (name) => {
    const run = prettier('--check', name)
    assert.equal(run.status, 0, output(run))
  })
})
