import { test, expect } from './coverage.fixture'

test.describe('Mumulib sync', () => {
  test('a bound path is fetched, and fetched again on its announcement', async ({
    page,
  }) => {
    let version = 1
    await page.route('**/docs/a.json', (route) =>
      route.fulfill({ json: { version } }),
    )
    await page.route('**/docs/missing.json', (route) =>
      route.fulfill({ status: 404, body: 'not here' }),
    )
    await page.route('**/docs/e.json', (route) =>
      route.fulfill({ json: { exact: 1 } }),
    )
    let announce: (urls: string[]) => void = () => {}
    const announced = new Promise<string[]>((resolve) => (announce = resolve))
    await page.route('**/mumulib/events.sse?*', async (route) => {
      const urls = await announced
      await route.fulfill({
        headers: { 'content-type': 'text/event-stream' },
        body:
          'retry: 600000\n\n' +
          urls
            .map(
              (url) =>
                `event: mumulib/changes.sse message\ndata: ${JSON.stringify(url)}\n\n`,
            )
            .join(''),
      })
    })
    await page.goto('fixtures/use_sync/')
    await expect(page.locator('body[data-bound]')).toBeAttached()
    await expect(page.locator('#doc')).toHaveText('{"version":1}')
    await expect(page.locator('#errors')).toHaveText(
      'bind needs a path in the state tree; ' +
        '/docs/ is a slash: bind a resource or a persist; ' +
        '/docs/missing.json answered 404; ',
    )
    version = 2
    announce(['/docs/b', '/docs/a.json'])
    await expect(page.locator('#doc')).toHaveText('{"version":2}')
  })

  test('an announcement matches as a path, or one inside it, unless exact', async ({
    page,
  }) => {
    let fetches = 0
    let exactFetches = 0
    await page.route('**/docs/a.json', (route) =>
      route.fulfill({ json: { version: ++fetches } }),
    )
    await page.route('**/docs/e.json', (route) =>
      route.fulfill({ json: { version: ++exactFetches } }),
    )
    await page.route('**/docs/missing.json', (route) =>
      route.fulfill({ status: 404, body: 'not here' }),
    )
    let bound: () => void = () => {}
    const both = new Promise<void>((resolve) => (bound = resolve))
    await page.route('**/mumulib/events.sse?*', async (route) => {
      await both
      await route.fulfill({
        headers: { 'content-type': 'text/event-stream' },
        body:
          'retry: 600000\n\n' +
          [
            '/docs/ab',
            'a.json',
            '/docs/a.html?x=1#y',
            '/docs/a',
            '/docs/a/',
            '/docs/a/b/c.json',
            '/docs/e/x',
            '/docs/e/',
            '/docs/e',
          ]
            .map(
              (url) =>
                `event: mumulib/changes.sse message\ndata: ${JSON.stringify(url)}\n\n`,
            )
            .join(''),
      })
    })
    await page.goto('fixtures/use_sync/')
    await expect(page.locator('body[data-bound]')).toBeAttached()
    bound()
    await expect(page.locator('#doc')).toHaveText('{"version":5}')
    await expect(page.locator('#exact')).toHaveText('{"version":2}')
    await page.waitForTimeout(300)
    expect([fetches, exactFetches]).toEqual([5, 2])
  })
})
