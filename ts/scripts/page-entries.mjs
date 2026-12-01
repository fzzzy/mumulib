// The entries for the pages Python serves: every index.html under root, at
// any depth. An entry is always a directory's index, served at its slash.
// Each is named for its directory, which is how rolldown names its chunks:
// notes, notes/settings for notes/settings/index.html, and index for the
// root's own index.html.
import * as fs from 'node:fs'
import * as path from 'node:path'

/**
 * @param {string} root
 * @returns {Record<string, string>}
 */
export function pageEntries(root) {
  return Object.fromEntries(
    fs
      .readdirSync(root, { recursive: true, encoding: 'utf8' })
      .filter((file) => path.basename(file) === 'index.html')
      .map((file) => [
        // The root's own index, pages/index.html, is named index.
        path.dirname(file) === '.'
          ? 'index'
          : path.dirname(file).split(path.sep).join('/'),
        path.join(root, file),
      ])
      .sort(([a], [b]) => (a < b ? -1 : 1)),
  )
}
