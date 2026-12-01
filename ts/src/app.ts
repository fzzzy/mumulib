/**
 * The app is the one component on a page that has its own state, and its
 * template is the page itself. mountApp(Page) uses the body's markup as the
 * app's template, exactly as the page has it, sample content included, and
 * draws the app there from then on. For an app in only part of a page, pass
 * another element: mountApp(Page, root). There's no shadow root, so the
 * page's own styles apply.
 *
 * The app passes its state to the components inside it with `data-prop`,
 * the same way a component passes state to its children. The components ask
 * for changes with events, which reach the app's methods through `data-on`.
 * The app then changes its state, which redraws the page.
 *
 *     <body>
 *       <my-opener data-prop="open=open" data-on="toggle=toggle"></my-opener>
 *       <div data-slot="panels">
 *         <my-panel data-pat="foreach" data-on="close=close"></my-panel>
 *       </div>
 *     </body>
 *
 *     class Page extends App<{ open: boolean }> {
 *       static state = { open: false }
 *       // Something that comes and goes is a list of zero or one items.
 *       get panels() {
 *         return this.state.open ? [{ key: 'panel' }] : []
 *       }
 *       toggle(): void {
 *         this.update({ open: !this.state.open })
 *       }
 *       close(): void {
 *         this.update({ open: false })
 *       }
 *     }
 *     mountApp(Page)
 *
 * An app has everything a Mumu component has: slots, data-attr, data-prop,
 * foreach lists, `on<Event>` methods, refs, onMount and onRender. It also
 * has the following:
 *
 * - `this.update(change)` changes the state. mumulib's state merges the
 *   change in, and the page is redrawn once for the whole change.
 * - `data-on="close=closeDialog,retry=retry"` on any element of the page,
 *   including a foreach row, calls the named method when the named event
 *   reaches that element. This works for browser events, and for components'
 *   own events, which `emit` sends out through every component around it.
 * - The state is frozen: the state object, and each value in it, one level
 *   down. A change has to be a new value, because a component only sees a
 *   new value as a change. Because the state is frozen, pushing onto an
 *   array or assigning to an object in it throws right there, instead of
 *   silently showing nothing.
 * - A page has one app. Mounting a second one while the first is on the
 *   page throws.
 * - Define the page's custom elements before mounting the app, because the
 *   app sets their properties when it first draws.
 */
import { Mumu, mumuView } from './mumu.js'
import * as mumuState from './state.js'

// The arguments a dialog's method is called with: its form's values, by name.
export type { FormArgs } from './controls.js'

/** Freeze a value if it's an object. Its own values aren't frozen. */
function frozen<T>(value: T): T {
  return value !== null && typeof value === 'object'
    ? Object.freeze(value)
    : value
}

/** Return a change with each of its values frozen. */
function freezeValues<S extends object>(change: Partial<S>): Partial<S> {
  const out: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(change)) out[key] = frozen(value)
  return Object.freeze(out) as Partial<S>
}

export class App<
  S extends object,
  R extends object = Record<string, HTMLElement>,
> extends Mumu<S, R> {
  /** Change the state: merge in the change, freeze each value, and redraw. */
  protected update(change: Partial<S>): void {
    void mumuState.set_state(freezeValues(change))
  }
}

type AppClass = typeof App<object, object>

/** Return the `event=method` pairs of an element's data-on. */
function handlersOf(el: Element): Map<string, string> {
  const found = new Map<string, string>()
  for (const pair of (el.getAttribute('data-on') ?? '').split(',')) {
    const eq = pair.indexOf('=')
    const event = pair.slice(0, eq).trim()
    const method = pair.slice(eq + 1).trim()
    if (eq !== -1 && event && method) found.set(event, method)
  }
  return found
}

/** Return the elements with a data-on under node, including in its templates. */
function withDataOn(node: ParentNode): Element[] {
  const found = Array.from(node.querySelectorAll('[data-on]'))
  for (const template of Array.from(node.querySelectorAll('template'))) {
    found.push(...withDataOn(template.content))
  }
  return found
}

/**
 * Return every event named by a data-on in the page. Check each against the
 * app's methods, because a data-on that names a missing method would never
 * be called.
 */
function dataOnEvents(cls: AppClass, root: Element): Set<string> {
  const events = new Set<string>()
  for (const el of withDataOn(root)) {
    for (const [event, method] of handlersOf(el)) {
      if (
        typeof (cls.prototype as unknown as Record<string, unknown>)[method] !==
        'function'
      ) {
        throw new Error(
          `${cls.name} has no method ${method}, which data-on="${event}=${method}" calls`,
        )
      }
      events.add(event)
    }
  }
  return events
}

// The element the page's app is drawn in, while there is one.
let current: Element | null = null
// Whether the first app to mount has put its initial state in the state.
let seeded = false

/**
 * Draw the app in root, from the state, from now on. root is the body unless
 * another element is given, and its markup is the app's template. So put the
 * page's scripts in the head, which is fine because module scripts are
 * deferred anyway: everything in the body belongs to the app. The first app
 * mounted starts the state from its `static state`. An app mounted again,
 * after the first has left the page, draws the state as it is.
 */
export function mountApp(cls: AppClass, root: Element = document.body): void {
  if (current?.isConnected) {
    throw new Error('There is one app on a page, and one is mounted already')
  }
  if (!(cls.prototype instanceof App))
    throw new Error(`${cls.name} is not an App`)
  current = root

  // Read data-on before the first render adds rows. Listen for each event
  // once, at root, in the capture phase, so that events that don't bubble
  // are heard too. Each event goes to the method named by the nearest
  // element on its path.
  const events = dataOnEvents(cls, root)
  // A change to a bound control changes the app's state, through update().
  // An app can override update() to go through something else, such as a
  // store.
  const view = mumuView<Record<string, unknown>>(cls, root, (change) =>
    (view.delegate as unknown as App<object>)['update'](change),
  )
  const delegate = view.delegate as unknown as Record<
    string,
    (event: Event) => void
  >
  for (const event of events) {
    root.addEventListener(
      event,
      (e) => {
        for (const node of e.composedPath()) {
          if (node === root) return
          // Only the page's own elements, not those inside a component.
          if (
            !(node instanceof Element) ||
            node.getRootNode() !== root.getRootNode()
          )
            continue
          const method = handlersOf(node).get(event)
          if (method) {
            delegate[method].call(delegate, e)
            return
          }
        }
      },
      true,
    )
  }

  const keys = Object.keys(cls.state)
  void mumuState.onstate(async (s: Record<string, unknown>) => {
    // An app that has left the page draws nothing. mumulib's state can't
    // remove a callback yet.
    if (current !== root) return
    const change: Record<string, unknown> = {}
    for (const key of keys) if (key in s) change[key] = frozen(s[key])
    view.set(change)
  })
  if (!seeded) {
    seeded = true
    void mumuState.set_state(freezeValues(cls.state as Partial<object>))
  } else {
    void mumuState.set_state(null)
  }
}
