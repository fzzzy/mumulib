// Finish what vite build and tsc leave undone for the package: mark the
// declarations as ESM, copy the files that ship as they are, and write
// mumulib/node's entry.
import * as fs from 'node:fs/promises'

// sfc-client.d.ts is already a declaration file, which tsc checks but
// doesn't copy to its output. The Vite plugins and the checker ship as they
// are.
await fs.copyFile(
  'src/vite/sfc-client.d.ts',
  'dist/esm/types/vite/sfc-client.d.ts',
)
await fs.mkdir('dist/vite', { recursive: true })
await fs.copyFile('src/vite/sfc.mjs', 'dist/vite/sfc.mjs')
await fs.copyFile('src/vite/origin.mjs', 'dist/vite/origin.mjs')
await fs.copyFile('src/vite/sfc-check.mjs', 'dist/vite/sfc-check.mjs')

// Make each command that package.json names executable. A copied file has
// its source's mode, which git keeps as 644. A project that links this
// checkout runs the file here, and npm only sets the executable bit on
// packages it installs from a tarball.
const { bin } = JSON.parse(await fs.readFile('package.json', 'utf-8'))
for (const file of Object.values(bin)) await fs.chmod(file, 0o755)

// mumulib/node: domino's DOM, then the library, which reads `document` when
// it loads. The two imports are written here rather than bundled, so nothing
// can move the library ahead of the DOM. src/node.ts does the same, for its
// types.
await fs.writeFile(
  'dist/esm/node.mjs',
  "import './dom.mjs'\nexport * from './index.mjs'\n",
)

// tsc writes the declarations to dist/esm/types. TypeScript reads them as
// ESM when there's a package.json next to them that says so.
await fs.writeFile('dist/esm/types/package.json', '{"type":"module"}\n')
