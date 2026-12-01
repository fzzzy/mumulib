import { defineConfig, devices } from '@playwright/test'

/**
 * Read environment variables from file.
 * https://github.com/motdotla/dotenv
 */
// import dotenv from 'dotenv';
// import path from 'path';
// dotenv.config({ path: path.resolve(__dirname, '.env') });

/**
 * See https://playwright.dev/docs/test-configuration.
 */
// The notes example, py/fixtures/notes.py, a Vite page. It runs once in
// development, from the pages' Vite dev server on 5757, and once in
// production, built.
const NOTES_DEVELOPMENT_PORT = '5762'
const NOTES_PRODUCTION_PORT = '5763'
// The live example, py/fixtures/live.py. Each browser gets its own server,
// because every open page sees a change to its one page.
const LIVE_PORTS = {
  chromium: '5761',
  webkit: '5764',
}

// The greeting example from the README, py/fixtures/greeting.py. Each
// browser and mode gets its own server, because every open page sees a
// change to the greeting.
const GREETING_PORTS = {
  development: { chromium: '5766', webkit: '5767' },
  production: { chromium: '5768', webkit: '5769' },
}

// Run a Python example in its own directory, emptied first. It keeps its
// objects in var/data there, and each run starts with none.
const pythonExample = (name: string, directory: string, port: string) =>
  `rm -rf ../var/e2e/${directory} && mkdir -p ../var/e2e/${directory} && cd ../var/e2e/${directory} && uv run --project ../../../py --extra dev --locked uvicorn --app-dir ../../../py fixtures.${name}:app --host 127.0.0.1 --port ${port}`

export default defineConfig({
  // Each spec is next to the module it tests.
  testDir: './src',
  /* Run tests in files in parallel */
  fullyParallel: true,
  workers: process.env.CI ? 1 : undefined,
  /* Fail the build on CI if you accidentally left test.only in the source code. */
  forbidOnly: !!process.env.CI,
  /* Retry on CI only */
  retries: process.env.CI ? 2 : 0,
  /* Opt out of parallel tests on CI. */
  /* Reporter to use. See https://playwright.dev/docs/test-reporters */
  reporter: 'html',
  /* Shared settings for all the projects below. See https://playwright.dev/docs/api/class-testoptions. */
  use: {
    /* Base URL to use in actions like `await page.goto('/')`. */
    baseURL: `http://127.0.0.1:${process.env.PLAYWRIGHT_PORT || '5760'}`,

    /* Collect trace when retrying the failed test. See https://playwright.dev/docs/trace-viewer */
    trace: 'on-first-retry',
  },

  /* Configure projects for major browsers */
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },

    // No Firefox. Playwright 1.63.0 ships Firefox 155 as revision 1543,
    // and that build can't start on macOS 26: every launch fails with
    // "Could not find profile folder." before any test runs. The build is
    // the problem, not the install. A forced re-download reproduces it, so
    // does launching the binary by hand outside Playwright, and no profile
    // path or MOZ_* variable makes any difference. Revision 1538, which
    // Playwright 1.62.1 ships, starts fine on the same machine with the
    // same arguments.
    //
    // Linux is very likely unaffected, so CI was probably getting this
    // coverage. It's dropped anyway rather than left failing locally,
    // where 12 permanent failures train you to ignore the result. Put the
    // block back when a Playwright release ships a Firefox newer than 1543.
    {
      name: 'webkit',
      use: { ...devices['Desktop Safari'] },
    },

    /* Test against mobile viewports. */
    // {
    //   name: 'Mobile Chrome',
    //   use: { ...devices['Pixel 5'] },
    // },
    // {
    //   name: 'Mobile Safari',
    //   use: { ...devices['iPhone 12'] },
    // },

    /* Test against branded browsers. */
    // {
    //   name: 'Microsoft Edge',
    //   use: { ...devices['Desktop Edge'], channel: 'msedge' },
    // },
    // {
    //   name: 'Google Chrome',
    //   use: { ...devices['Desktop Chrome'], channel: 'chrome' },
    // },
  ],

  webServer: [
    {
      command: 'npx vite',
      url: `http://127.0.0.1:${process.env.PLAYWRIGHT_PORT || '5760'}`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      env: {
        PORT: process.env.PLAYWRIGHT_PORT || '5760',
        VITE_COVERAGE: 'true',
      },
    },
    {
      // The pages' Vite dev server, always on 5757, as make run starts it.
      command: 'npx vite --config vite.pages.config.mts',
      url: 'http://127.0.0.1:5757/mumulib-vite/notes/index.html',
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      // The browser fixture: the library's build as Python serves it. make
      // dist copies the build into the package first.
      command: pythonExample('browser', 'browser', '5765'),
      url: 'http://127.0.0.1:5765/',
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    ...Object.entries(LIVE_PORTS).map(([project, port]) => ({
      command: pythonExample('live', `live-${project}`, port),
      url: `http://127.0.0.1:${port}/`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    })),
    {
      command: pythonExample(
        'notes',
        'notes-development',
        NOTES_DEVELOPMENT_PORT,
      ),
      url: `http://127.0.0.1:${NOTES_DEVELOPMENT_PORT}/notes.json`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      env: { MUMULIB_DEVELOPMENT: '1' },
    },
    {
      // Build first, because production serves the pages from ts/build/pages.
      command: `npx vite build --config vite.pages.config.mts && ${pythonExample('notes', 'notes-production', NOTES_PRODUCTION_PORT)}`,
      url: `http://127.0.0.1:${NOTES_PRODUCTION_PORT}/notes.json`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      env: { MUMULIB_DEVELOPMENT: '' },
    },
    // In production, these servers use the build that the notes server's
    // command makes. That works because a server reads a page from
    // ts/build/pages only when it's requested, and no test starts until
    // every server is up.
    ...Object.entries(GREETING_PORTS).flatMap(([mode, ports]) =>
      Object.entries(ports).map(([project, port]) => ({
        command: pythonExample('greeting', `greeting-${mode}-${project}`, port),
        url: `http://127.0.0.1:${port}/greeting.json`,
        reuseExistingServer: !process.env.CI,
        timeout: 120_000,
        env: { MUMULIB_DEVELOPMENT: mode === 'development' ? '1' : '' },
      })),
    ),
  ],
})
