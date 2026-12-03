import { spawnSync } from 'node:child_process'
import * as fs from 'node:fs'
import * as os from 'node:os'
import * as path from 'node:path'
import { test, expect } from '@playwright/test'

const ROOT = path.join(import.meta.dirname, '..', '..')
const FIXTURES = path.join(import.meta.dirname, 'test_fixtures')

function check(...paths: string[]) {
  const run = spawnSync('node', ['src/vite/sfc-check.mjs', ...paths], {
    cwd: ROOT,
    encoding: 'utf-8',
  })
  const errors = [...run.stdout.matchAll(/:(\d+):(\d+) - error TS(\d+):/g)].map(
    ([, line, column, code]) => ({
      line: Number(line),
      column: Number(column),
      code: Number(code),
    }),
  )
  return { status: run.status, stdout: run.stdout, errors }
}

test.describe('Mumulib single-file component type checking', () => {
  test('the fixtures have no type errs', () => {
    const run = check('--project', 'tsconfig.fixtures.json', 'fixtures')
    expect(run.stdout).toContain(
      "10 components and tsconfig.fixtures.json's files, no type errs.",
    )
    expect(run.status).toBe(0)
  })

  test('errs are reported at their place in the .sfc.html', () => {
    const run = check(path.join(FIXTURES, 'broken.sfc.html'))
    expect(run.errors).toEqual([
      { line: 8, column: 11, code: 2322 },
      { line: 9, column: 10, code: 2339 },
    ])
    expect(run.stdout).toContain('src/vite/test_fixtures/broken.sfc.html:8:11')
    expect(run.status).toBe(1)
  })

  test('an err on the <script> line has its column there', () => {
    const run = check(path.join(FIXTURES, 'inline.sfc.html'))
    expect(run.errors).toEqual([{ line: 2, column: 15, code: 2322 }])
  })

  test('a component need use neither template nor defineComponent', () => {
    const unused = path.join(FIXTURES, 'unused')
    const run = check('--project', path.join(unused, 'tsconfig.json'), unused)
    expect(run.errors).toEqual([])
    expect(run.status).toBe(0)
  })

  test("an importer sees a component's own class", () => {
    const typed = path.join(FIXTURES, 'typed')
    const run = check('--project', path.join(typed, 'tsconfig.json'), typed)
    expect(run.errors).toEqual([{ line: 5, column: 1, code: 2322 }])
    expect(run.stdout).toContain('src/vite/test_fixtures/typed/use.ts:5:1')
    expect(run.status).toBe(1)
  })

  test('--declarations writes what tsc reads for a component', () => {
    const typed = fs.mkdtempSync(path.join(os.tmpdir(), 'sfc-typed-'))
    for (const name of ['tally.sfc.html', 'use.ts']) {
      fs.copyFileSync(
        path.join(FIXTURES, 'typed', name),
        path.join(typed, name),
      )
    }
    const tsconfig = path.join(typed, 'tsconfig.json')
    const config = JSON.parse(
      fs.readFileSync(path.join(FIXTURES, 'typed', 'tsconfig.json'), 'utf-8'),
    )
    config.include = ['*.ts', path.join(import.meta.dirname, 'sfc-client.d.ts')]
    fs.writeFileSync(tsconfig, JSON.stringify(config))
    try {
      const run = check('--project', tsconfig, '--declarations', typed)
      expect(run.stdout).toContain('Wrote 1 declaration')
      expect(
        fs.readFileSync(path.join(typed, 'tally.sfc.html.d.ts'), 'utf-8'),
      ).toContain('export default class Tally extends HTMLElement')
      const tsc = spawnSync(
        'npx',
        ['tsc', '--pretty', 'false', '-p', tsconfig],
        { cwd: ROOT, encoding: 'utf-8' },
      )
      expect(tsc.stdout).toContain(
        "use.ts(5,1): error TS2322: Type 'string' is not assignable to type 'number'.",
      )
    } finally {
      fs.rmSync(typed, { recursive: true, force: true })
    }
  })
})
