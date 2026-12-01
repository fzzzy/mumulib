import { defineConfig } from 'vite'
import istanbul from 'vite-plugin-istanbul'
import { resolve } from 'node:path'
import { sfcPlugin } from './src/vite/sfc.mjs'
import { LIBRARY_PARTS } from './src/vite/origin.mjs'

const root = import.meta.dirname
const entry = resolve(root, 'src/index.ts')
// Each part of the library can be imported on its own, as well as the whole
// library, `mumulib`. For example, `mumulib/mumu` doesn't bring the state
// with it. Shared code goes in its own chunk, so a class is the same class
// whichever way it's imported.
const PARTS = LIBRARY_PARTS
const entries = {
  index: entry,
  ...Object.fromEntries(
    PARTS.map((part) => [part, resolve(root, `src/${part}.ts`)]),
  ),
}
// The Node build's other entry: domino's DOM, which mumulib/node runs first.
const dom = resolve(root, 'src/dom.ts')

// `vite` serves the fixtures from source, with `mumulib` resolving to src/.
// `vite build` writes the browser bundle, and `vite build --mode node` writes
// the two Node bundles. The paths are the ones package.json exports. The
// .sfc.html plugin is already JavaScript, so the build copies it as it is.
export default defineConfig(({ mode }) => ({
  plugins: [
    // The fixtures' own components go through the plugin as it ships.
    sfcPlugin(),
    // Coverage counters in src/ for the Playwright tests to collect, when
    // the dev server starts with VITE_COVERAGE=true, as the tests start it.
    // This is vite-plugin-istanbul from npm. Its synthetic source map is only
    // for Vue, and a .sfc.html takes the ordinary path. The sfc example is
    // counted too, to prove that a component's script can be.
    istanbul({
      include: [
        'src/**',
        'fixtures/use_sfc/**',
        'fixtures/use_mumu/**',
        'fixtures/use_app_rows/**',
        'fixtures/use_app_field/**',
        'fixtures/small_*/**',
      ],
      extension: ['.ts', '.html'],
      requireEnv: true,
    }),
  ],
  // Resolve mumulib, and each of its parts such as `mumulib/mumu`, from source.
  resolve: {
    alias: [
      { find: /^mumulib$/, replacement: entry },
      {
        find: new RegExp(`^mumulib/(${PARTS.join('|')})$`),
        replacement: resolve(root, 'src/$1.ts'),
      },
    ],
  },
  // Only the pages, not every .html under the root. The sfc checker's
  // fixtures are components, and deliberately broken ones.
  optimizeDeps: {
    entries: ['index.html', 'fixtures/**/index.html'],
  },
  server: {
    host: '127.0.0.1',
    port: Number(process.env.PORT || 5750),
    strictPort: true,
    // Copy the page's console to the server's output, and so to var/log, at
    // every level, with uncaught errors. Vite only turns this on by itself
    // when it thinks an AI agent started it, and then only for warnings and
    // errors.
    forwardConsole: {
      unhandledErrors: true,
      logLevels: ['error', 'warn', 'info', 'log', 'debug'],
    },
  },
  build:
    mode === 'node'
      ? {
          outDir: 'dist',
          emptyOutDir: false,
          sourcemap: true,
          minify: false,
          target: 'node20',
          // The library, and the DOM separately. mumulib/node imports these
          // two in order. scripts/esm-types.mjs writes it instead of the
          // bundler, because a bundler might run a shared chunk before the
          // DOM.
          lib: { entry: { ...entries, dom }, formats: ['es'] },
          rolldownOptions: {
            external: ['domino'],
            output: {
              entryFileNames: 'esm/[name].mjs',
              chunkFileNames: 'esm/[name]-[hash].mjs',
            },
          },
        }
      : {
          outDir: 'dist/browser/src',
          emptyOutDir: false,
          sourcemap: true,
          target: 'es2020',
          lib: { entry: entries, formats: ['es'] },
          rolldownOptions: {
            output: {
              entryFileNames: '[name].mjs',
              chunkFileNames: '[name]-[hash].mjs',
            },
          },
        },
}))
