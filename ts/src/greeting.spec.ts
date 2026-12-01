import { test, expect } from './coverage.fixture'

// Tests the greeting example from the README, py/fixtures/greeting.py. The
// greeting is a Persist, and every open page shows changes to it live. Each
// browser gets its own servers, so one browser's changes don't show up in
// the other's pages. The tests run once in development and once against a
// production build.
const SERVERS: Record<string, Record<string, string>> = {
  development: {
    chromium: 'http://127.0.0.1:5766',
    webkit: 'http://127.0.0.1:5767',
  },
  production: {
    chromium: 'http://127.0.0.1:5768',
    webkit: 'http://127.0.0.1:5769',
  },
}

for (const mode of Object.keys(SERVERS)) {
  test(`a change in one page shows in another, in ${mode}`, async ({
    page,
    context,
  }, info) => {
    const server = SERVERS[mode]![info.project.name]!
    const other = await context.newPage()
    await page.goto(`${server}/`)
    await other.goto(`${server}/`)
    const heading = (p: typeof page) => p.getByRole('heading', { level: 1 })
    await expect(heading(page)).toHaveText('Hello, world')

    const text = `Hello from ${info.project.name} at ${Date.now()}`
    await page.getByRole('textbox', { name: 'New greeting' }).fill(text)
    await page.getByRole('button', { name: 'Change' }).click()
    await expect(heading(page)).toHaveText(text)
    await expect(heading(other)).toHaveText(text)

    // A change from outside the page, as with curl, shows up too
    await page.request.put(`${server}/greeting/text.json`, {
      data: JSON.stringify('Hello, world'),
      headers: { 'content-type': 'application/json' },
    })
    await expect(heading(page)).toHaveText('Hello, world')
    await expect(heading(other)).toHaveText('Hello, world')
  })
}
