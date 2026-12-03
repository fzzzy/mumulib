import { test as base } from '@playwright/test'
import * as fs from 'node:fs'
import * as path from 'node:path'

// Where each test saves its page's coverage for nyc. The dev server that the
// tests start instruments src/, so the pages collect istanbul's counters.
const COVERAGE_DIR = path.join(import.meta.dirname, '..', '.nyc_output')

// Playwright's `test`, extended to save each page's coverage after the test.
export const test = base.extend<{ saveCoverage: void }>({
  saveCoverage: [
    async ({ page }, use, testInfo) => {
      await use()
      const coverage: unknown = await page.evaluate(
        () =>
          (window as unknown as { __coverage__?: unknown }).__coverage__ ??
          null,
      )
      if (coverage) {
        fs.mkdirSync(COVERAGE_DIR, { recursive: true })
        // A readable name, made unique with the test's ID. Without the ID,
        // titles that differ only in replaced characters would overwrite each
        // other.
        const name = `${testInfo.project.name}-${testInfo.titlePath.join('-')}`
          .replace(/[^A-Za-z0-9_.-]+/g, '_')
          .concat(`-${testInfo.testId}`)
        fs.writeFileSync(
          path.join(COVERAGE_DIR, `${name}.json`),
          JSON.stringify(coverage),
        )
      }
    },
    { auto: true },
  ],
})

export { expect } from '@playwright/test'
