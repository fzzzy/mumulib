/**
 * Sync
 *
 * Binds a path in the state tree to a URL on mumulib's Python server, and
 * keeps the two the same. See design/state-sync.md, part one.
 *
 * Functions:
 * - bind(path: string, url: string, options?: { exact?: boolean })
 *   Fetches <url>.json, which is a resource's state or a persist's document,
 *   and puts it at path with state.set_path. Fetches it again whenever the
 *   change stream, /mumulib/changes.sse, announces url or a URL inside it.
 *   For example, a change to /presence/p7 is a change to /presence. With
 *   exact, only url itself counts. URLs are compared as paths on this
 *   origin, without the extension, query, or fragment, but a trailing slash
 *   is kept. Resolves once the first fetch is in place.
 *
 * The client never changes a bound path itself. It writes with a PUT, a
 * DELETE, or a request that a resource's handler answers. Its own change
 * comes back like anyone else's: announced, fetched, and put in place. A
 * page has one change stream, which its first bind opens.
 */

import { source, type Source } from './events.js'
import { set_path } from './state.js'

const CHANGES = '/mumulib/changes.sse'

type Binding = { path: string; url: string; exact: boolean; fetches: number }

type BindOptions = {
  // Fetch again only when url itself is announced, not a URL inside it.
  exact?: boolean
}

const bindings: Binding[] = []
let stream: Source | undefined

// Whether an announced URL, normalized by watched, changes a binding. It does
// if it's the binding's URL or a URL inside it. For /presence, that includes
// /presence/p7 and /presence/, but not /presences.
function changes(binding: Binding, changed: string): boolean {
  if (changed === binding.url) return true
  return !binding.exact && changed.startsWith(`${binding.url}/`)
}

// Normalize a URL the way the change stream compares them.
function watched(url: string): string {
  const path = new URL(url, location.href).pathname
  if (path.endsWith('/')) return path
  const slash = path.lastIndexOf('/')
  const dot = path.lastIndexOf('.')
  return dot > slash + 1 ? path.slice(0, dot) : path
}

async function refresh(binding: Binding): Promise<void> {
  // Number each fetch, and drop a fetch that a later one overtook, so older
  // state never replaces newer state.
  const fetch_number = ++binding.fetches
  const response = await fetch(`${binding.url}.json`)
  if (!response.ok) {
    throw new Error(`${binding.url}.json answered ${response.status}`)
  }
  const document: unknown = await response.json()
  if (fetch_number === binding.fetches) {
    await set_path(binding.path, document)
  }
}

function listen(): void {
  // Listen on the page's one shared stream, which other code may use too.
  stream = source(CHANGES)
  stream.onmessage = (event: MessageEvent<string>) => {
    const changed = watched(JSON.parse(event.data) as string)
    for (const binding of bindings) {
      if (changes(binding, changed)) {
        refresh(binding).catch((error: unknown) => console.error(error))
      }
    }
  }
}

async function bind(
  path: string,
  url: string,
  options: BindOptions = {},
): Promise<void> {
  if (!path) throw new Error('bind needs a path in the state tree')
  const binding = {
    path,
    url: watched(url),
    exact: options.exact ?? false,
    fetches: 0,
  }
  if (binding.url.endsWith('/')) {
    throw new Error(`${url} is a slash: bind a resource or a persist`)
  }
  bindings.push(binding)
  if (stream === undefined) listen()
  await refresh(binding)
}

export { bind }
export type { BindOptions }
