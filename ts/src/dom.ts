/**
 * A DOM for Node, from domino. mumulib/node imports this before the library,
 * because the library reads `document` when it loads.
 *
 * It sets `document` on globalThis, and the element classes that the library
 * checks with instanceof. It sets each one only if it's missing, so an
 * existing DOM, such as jsdom in your tests, is left alone. Importing mumulib
 * sets nothing; only importing mumulib/node does.
 */

import domino from 'domino'

// The classes that the library checks with instanceof.
const CLASSES = [
  'Node',
  'Element',
  'HTMLElement',
  'HTMLInputElement',
  'HTMLSelectElement',
  'HTMLTextAreaElement',
  'HTMLFormElement',
  'HTMLDialogElement',
] as const

if (typeof document === 'undefined') {
  const window = domino.createWindow('')
  const global = globalThis as Record<string, unknown>
  global.document = window.document
  for (const name of CLASSES) {
    global[name] ??= window[name]
  }
}

// This export makes the file a module, though it exports nothing. Without it,
// the bundler treats the file as CommonJS and runs it lazily, after the
// library instead of before it.
export {}
