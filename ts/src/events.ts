/**
 * Events
 *
 * Carries all of a page's event streams over one connection, to mumulib's
 * hub at /mumulib/events.sse. The hub subscribes to each stream the page
 * asks for, called a topic, and forwards all of them on one stream. Each
 * event is named for its topic and its own name. See design/multiplex.md.
 *
 * Functions:
 * - source(url: string): Source
 *   Listens to the event stream at url, like `new EventSource(url)`, and
 *   returns an object with the same interface: onmessage, onopen, onerror,
 *   addEventListener, close, readyState and url. Every source on a page
 *   shares the hub's one EventSource. It reopens with the current topics
 *   whenever one is added or closed, once for any number of changes made
 *   together.
 * - at(prefix: string)
 *   Sets where the hub is: the prefix the app is mounted at, '/' by default.
 *   Call it before the first source. A page mounted under a prefix, such as
 *   /cb/, must call it.
 *
 * A URL on the page's origin, under the prefix, is one of the app's own
 * topics, named relative to the prefix. Any other URL is another server's,
 * named by its whole URL, and the app must allow it for the hub to reach it.
 */

const HUB = 'mumulib/events.sse'

// The prefix the hub is under, and the stream to it, if one is open.
let prefix = '/'
let stream: EventSource | undefined
// Each topic, and the sources listening to it.
const topics = new Map<string, Set<Source>>()
// The events the open stream listens for, as "topic name" labels.
const heard = new Set<string>()
// Whether the stream will reopen when the current task is done.
let reopening = false

type Listener = (event: Event) => void

// The events a source has handler properties for, like an EventSource.
const HANDLED = ['open', 'message', 'error'] as const

/** One event stream, received through the hub, with EventSource's interface. */
class Source extends EventTarget {
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSED = 2
  readonly CONNECTING = 0
  readonly OPEN = 1
  readonly CLOSED = 2

  readyState = 0
  readonly withCredentials = false
  // The event names it listens for, besides its handler properties. The
  // stream listens for them again each time it reopens.
  readonly names = new Set<string>()
  onopen: Listener | null = null
  onmessage: ((event: MessageEvent<string>) => void) | null = null
  onerror: Listener | null = null

  constructor(
    readonly url: string,
    readonly topic: string,
  ) {
    super()
  }

  // Like an EventSource, a listener for a named event gets a MessageEvent.
  addEventListener(
    type: string,
    listener: (this: Source, event: MessageEvent<string>) => unknown,
    options?: boolean | AddEventListenerOptions,
  ): void
  addEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject | null,
    options?: boolean | AddEventListenerOptions,
  ): void
  addEventListener(
    type: string,
    listener:
      | ((this: Source, event: MessageEvent<string>) => unknown)
      | EventListenerOrEventListenerObject
      | null,
    options?: boolean | AddEventListenerOptions,
  ): void {
    super.addEventListener(type, listener as EventListener | null, options)
    this.names.add(type)
    listen(this.topic, type)
  }

  close(): void {
    if (this.readyState === Source.CLOSED) return
    this.readyState = Source.CLOSED
    const sources = topics.get(this.topic)
    sources?.delete(this)
    if (sources?.size === 0) {
      topics.delete(this.topic)
      reopen()
    }
  }

  // Dispatch an event for this source's topic, the way an EventSource would.
  hear(event: Event): void {
    this.dispatchEvent(event)
    if (event.type === 'open') this.onopen?.call(this, event)
    else if (event.type === 'error') this.onerror?.call(this, event)
    else if (event.type === 'message') {
      this.onmessage?.call(this, event as MessageEvent<string>)
    }
  }
}

// The topic for a URL: relative to the prefix if it's the app's own, or the
// whole URL if it's another server's.
function topicOf(url: string): string {
  const found = new URL(url, location.href)
  const below = new URL(prefix, location.href).pathname
  if (found.origin === location.origin && found.pathname.startsWith(below)) {
    return found.pathname.slice(below.length) + found.search
  }
  return found.href
}

// Deliver an event from the hub to a topic's sources.
function deliver(topic: string, name: string, data: string): void {
  for (const source of [...(topics.get(topic) ?? [])]) {
    if (name === 'open') {
      source.readyState = Source.OPEN
      source.hear(new Event('open'))
    } else if (name === 'error') {
      // The topic isn't a stream. Like an EventSource given a 404, close and
      // don't retry.
      source.readyState = Source.CLOSED
      topics.get(topic)?.delete(source)
      source.hear(new Event('error'))
    } else {
      source.hear(new MessageEvent(name, { data, origin: location.origin }))
    }
  }
  if (name === 'error') topics.delete(topic)
}

// Make the open stream listen for a topic's event with a given name.
function listen(topic: string, name: string): void {
  const label = `${topic} ${name}`
  if (stream === undefined || heard.has(label)) return
  heard.add(label)
  stream.addEventListener(label, (event) => {
    deliver(topic, name, (event as MessageEvent<string>).data)
  })
}

// Reopen the stream with the current topics, once the current task is done.
function reopen(): void {
  if (reopening) return
  reopening = true
  setTimeout(() => {
    reopening = false
    stream?.close()
    stream = undefined
    heard.clear()
    if (topics.size === 0) return
    const query = [...topics.keys()]
      .map((topic) => `topic=${encodeURIComponent(topic)}`)
      .join('&')
    const opened = new EventSource(
      `${new URL(prefix, location.href).pathname}${HUB}?${query}`,
    )
    stream = opened
    // If the connection to the hub is lost, each source waits to reconnect,
    // as its own EventSource would. If the hub refused, because it isn't
    // there, answered 404, or isn't an event stream, the browser gives up.
    // Then each source closes, as its own EventSource would, and its topic
    // is removed, so that a source made later tries again.
    opened.onerror = () => {
      const refused = opened.readyState === EventSource.CLOSED
      if (refused) {
        stream = undefined
        heard.clear()
      }
      for (const [topic, sources] of [...topics]) {
        if (refused) topics.delete(topic)
        for (const source of [...sources]) {
          source.readyState = refused ? Source.CLOSED : Source.CONNECTING
          source.hear(new Event('error'))
        }
      }
    }
    for (const [topic, sources] of topics) {
      for (const name of HANDLED) listen(topic, name)
      for (const source of sources) {
        for (const name of source.names) listen(topic, name)
      }
    }
  }, 0)
}

function source(url: string): Source {
  const topic = topicOf(url)
  const made = new Source(url, topic)
  const sources = topics.get(topic) ?? new Set<Source>()
  const known = topics.has(topic)
  sources.add(made)
  topics.set(topic, sources)
  if (!known) reopen()
  return made
}

function at(where: string): void {
  prefix = where.endsWith('/') ? where : `${where}/`
}

export { source, at, Source }
