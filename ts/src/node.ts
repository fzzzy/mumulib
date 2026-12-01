/**
 * mumulib for Node: the library, with domino's DOM installed first.
 *
 *   import { state, patslot } from 'mumulib/node'
 *
 * The library reads `document` when it loads, so the DOM has to be set up
 * first. That's why these are two modules: each import runs before the next.
 * If you already have a DOM, such as jsdom, import 'mumulib' instead. It
 * doesn't set anything.
 */

import './dom.js'

export * from './index.js'
