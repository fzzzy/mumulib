/**
 * Makes the HTML that Vite's dev server writes name the dev server by its
 * full origin. This is for a page that another server, such as mumulib's
 * Python server, serves from its own origin.
 *
 *     // vite.config.ts
 *     import { originPlugin } from 'mumulib/vite-plugin-origin'
 *     export default defineConfig({
 *       base: '/mumulib-vite/',
 *       plugins: [originPlugin('http://127.0.0.1:5757')],
 *       server: { host: '127.0.0.1', port: 5757, strictPort: true },
 *     })
 *
 * In development, Vite writes the URLs in an HTML entry as root-relative,
 * such as `/mumulib-vite/notes/main.ts`, whatever `base` or `server.origin`
 * say. When the page is served from another origin, the browser would ask
 * that server for them. After Vite's own transform, this plugin puts the dev
 * server's origin in front of each one, wherever the base appears in quotes,
 * as in `"/mumulib-vite/`. A base that distinctive doesn't appear anywhere
 * else on a page, so the plugin doesn't need to parse the HTML or match
 * patterns to find the URLs.
 *
 * That's why it needs a base of its own. With Vite's default, `/`, every
 * quoted root-relative URL would be rewritten, including the page's links to
 * its own server's pages, so the dev server refuses to start. With the
 * rewrite, the browser fetches Vite's client, the page's modules and its
 * stylesheets from Vite, and the client opens its hot reload websocket to
 * Vite, the host it was loaded from. The plugin also sets `server.origin`,
 * so the asset URLs that Vite writes into modules and CSS name Vite too.
 *
 * An entry's own URLs are root-relative, as in
 * `<script src="/notes/main.ts">`, which Vite rewrites under the base. Vite
 * leaves a relative URL like `src="./main.ts"` unchanged, and it would
 * resolve against the other server's page. So a relative `src`, or a
 * relative `href` on a `<link>`, is an error, in development and in builds.
 * The error names the entry and the URL. Links to other pages, `<a href>`,
 * belong to the page, and are left alone.
 *
 * Nothing else needs changing. Imports inside the modules are root-relative
 * and resolve against the module's own URL, and by default Vite allows CORS
 * from a page on another localhost port. mumulib's Python server names the
 * dev server on the same host the page was requested from, so a page opened
 * from another machine loads from there. For that to work, Vite has to
 * listen beyond localhost (server.host) and allow CORS from that origin
 * (server.cors). The plugin changes nothing in a build, whose files the
 * other server serves itself, under the base.
 *
 * This file is plain JavaScript typed with JSDoc, so it ships as it is.
 */

// Matches each src, and each <link>'s href: what a page loads, not its links.
const LOADS =
  /<(?:link\b[^>]*?\shref|[a-z][\w-]*\b[^>]*?\ssrc)\s*=\s*["']?([^"'\s>]+)/gi

/**
 * Return the URLs that html loads relative to the page. These are URLs that
 * aren't root-relative and have no scheme, such as data: or https:.
 *
 * @param {string} html
 * @returns {string[]}
 */
export function relativeLoads(html) {
  return [...html.matchAll(LOADS)]
    .map((match) => match[1])
    .filter((url) => !url.startsWith('/') && !/^[a-z][a-z0-9+.-]*:/i.test(url))
}

/**
 * Return html with origin added in front of each quoted URL under base.
 *
 * @param {string} html
 * @param {string} base
 * @param {string} origin
 * @returns {string}
 */
export function withOrigin(html, base, origin) {
  // Use split and join, because replaceAll is ES2021 and the library targets
  // ES2020.
  return ['"', "'"].reduce(
    (text, quote) =>
      text.split(`${quote}${base}`).join(`${quote}${origin}${base}`),
    html,
  )
}

/**
 * Only the check that an entry loads nothing by a relative URL, which would
 * resolve against the page's own path instead of Vite's base. Use this when
 * a server serves the page at its own path and proxies the base to Vite, as
 * mumulib's Python server does in development. Then everything is on one
 * origin, and originPlugin has nothing to add.
 *
 * @returns {import('vite').Plugin}
 */
export function rootRelativePlugin() {
  return {
    name: 'mumulib-origin:root-relative',
    // Run before Vite's transform, on the entry as it was written.
    transformIndexHtml: {
      order: 'pre',
      handler(html, { filename }) {
        const relative = relativeLoads(html)
        if (relative.length) {
          throw new Error(
            `${filename} loads ${relative.join(', ')} by a relative URL: ` +
              'write it root-relative, /<page>/<file>, which Vite puts ' +
              'under the base',
          )
        }
        return html
      },
    },
  }
}

/**
 * @param {string} origin The dev server's origin, as the browser reaches it.
 * @returns {import('vite').Plugin[]}
 */
export function originPlugin(origin = 'http://127.0.0.1:5757') {
  let base = '/'
  return [
    rootRelativePlugin(),
    {
      name: 'mumulib-origin',
      apply: 'serve',
      config: () => ({ server: { origin } }),
      configResolved(config) {
        base = config.base
        if (base === '/') {
          throw new Error(
            'originPlugin needs a base of its own, such as /mumulib-vite/: ' +
              'it puts the dev server in front of every quoted URL under ' +
              'the base, and under /, that is every root-relative URL on ' +
              "the page, its links to the other server's pages too",
          )
        }
      },
      // Run after Vite's transform, which has put the URLs under the base.
      transformIndexHtml: {
        order: 'post',
        handler: (html) =>
          base.startsWith('/') ? withOrigin(html, base, origin) : html,
      },
    },
  ]
}

// Where mumulib's Python server serves the library's browser build, which
// its wheel includes: the whole library, and a module for each part.
export const SERVER_LIBRARY = '/mumulib/browser/'

// The parts of the library, each importable on its own, such as
// `mumulib/mumu`, as well as the whole library, `mumulib`. This is the only
// list: the library's build, the pages' build and this plugin all read it
// here. package.json's exports must name each part, and a test checks that.
export const LIBRARY_PARTS = [
  'state',
  'patslot',
  'dialog',
  'events',
  'sync',
  'mumu',
  'app',
]

/**
 * Return the import map that maps each of mumulib's module specifiers,
 * `mumulib` and `mumulib/<part>`, to the URL the server serves it at.
 *
 * @param {string} [at] Where the server serves the browser build.
 * @returns {{ imports: Record<string, string> }}
 */
export function libraryImportMap(at = SERVER_LIBRARY) {
  return {
    imports: Object.fromEntries([
      ['mumulib', `${at}mumulib.mjs`],
      ...LIBRARY_PARTS.map((part) => [`mumulib/${part}`, `${at}${part}.mjs`]),
    ]),
  }
}

/**
 * Whether id is one of mumulib's module specifiers, as a page imports it.
 *
 * @param {string} id
 * @returns {boolean}
 */
export function isLibrary(id) {
  return (
    id === 'mumulib' || LIBRARY_PARTS.some((part) => id === `mumulib/${part}`)
  )
}

/**
 * In a build, leave the library out of the pages and load it from mumulib's
 * Python server instead. The server serves its browser build, the same
 * version as itself, at /mumulib/browser/. Each page gets an import map that
 * points there, so every page shares one copy, cached once. In development
 * this changes nothing, and Vite resolves the library as usual.
 *
 * @returns {import('vite').Plugin}
 */
export function serverLibraryPlugin() {
  return {
    name: 'mumulib-origin:server-library',
    apply: 'build',
    config: () => ({
      build: { rolldownOptions: { external: isLibrary } },
    }),
    transformIndexHtml: () => [
      {
        tag: 'script',
        attrs: { type: 'importmap' },
        children: JSON.stringify(libraryImportMap()),
        injectTo: 'head-prepend',
      },
    ],
  }
}
