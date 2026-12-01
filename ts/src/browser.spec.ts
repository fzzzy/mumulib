import { test, expect } from './coverage.fixture'

const SITE = 'http://127.0.0.1:5765'

test('a page served by Python imports the library from it', async ({
  page,
}) => {
  const modules: string[] = []
  page.on('request', (request) => {
    if (request.resourceType() === 'script') modules.push(request.url())
  })
  await page.goto(`${SITE}/`)
  await page.getByPlaceholder('Your name').fill('Ada')
  await expect(page.locator('[data-slot="greeting"]')).toHaveText('Ada')
  expect(modules).toContain(`${SITE}/mumulib/browser/mumulib.mjs`)
  for (const url of modules) {
    expect(url.startsWith(`${SITE}/mumulib/browser/`), url).toBe(true)
  }
})
