import { defineConfig } from 'vite'
import { resolve } from 'node:path'
import {
  LIBRARY_PARTS,
  rootRelativePlugin,
  serverLibraryPlugin,
} from './src/vite/origin.mjs'
import { sfcPlugin } from './src/vite/sfc.mjs'
import { pageEntries } from './scripts/page-entries.mjs'

// The pages that mumulib's Python server serves. Each index.html under
// pages/, at any depth, is an entry, such as Page("notes/index.html") or
// Page("notes/settings/index.html") in Python. Everything is under
// /mumulib-vite/, Vite's base, which Python reserves for it.
//
// `vite --config vite.pages.config.mts` is the dev server, always on port
// 5757, and only on this machine. With MUMULIB_DEVELOPMENT=1, Python asks it
// for each page, and proxies everything under /mumulib-vite/ to it,
// including modules and the hot reload websocket. So a page has one origin,
// Python's, and reaches Vite over whatever protocol Python uses, such as
// HTTP/2 over TLS. `vite build --config vite.pages.config.mts` bundles and
// code-splits the pages into build/pages, which Python serves under
// /mumulib-vite/ in production.
//
// The library's own fixtures and build use vite.config.mts.
const root = resolve(import.meta.dirname, 'pages')
const PORT = 5757

const entries = pageEntries(root)

export default defineConfig({
  root,
  base: '/mumulib-vite/',
  appType: 'mpa',
  // Use a separate cache. If this server shared node_modules/.vite with
  // vite.config.mts's server, each would re-optimize the other's
  // dependencies out from under it.
  cacheDir: resolve(import.meta.dirname, 'node_modules/.vite-pages'),
  plugins: [sfcPlugin(), rootRelativePlugin(), serverLibraryPlugin()],
  resolve: {
    // Resolve mumulib, and each of its parts such as `mumulib/mumu`, from
    // source.
    alias: [
      {
        find: /^mumulib$/,
        replacement: resolve(import.meta.dirname, 'src/index.ts'),
      },
      {
        find: new RegExp(`^mumulib/(${LIBRARY_PARTS.join('|')})$`),
        replacement: resolve(import.meta.dirname, 'src/$1.ts'),
      },
    ],
  },
  server: {
    host: '127.0.0.1',
    port: PORT,
    strictPort: true,
    // As in vite.config.mts, copy the page's console to the server's output.
    forwardConsole: {
      unhandledErrors: true,
      logLevels: ['error', 'warn', 'info', 'log', 'debug'],
    },
  },
  build: {
    outDir: resolve(import.meta.dirname, 'build/pages'),
    emptyOutDir: true,
    rolldownOptions: { input: entries },
  },
})
