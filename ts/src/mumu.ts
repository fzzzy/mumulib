/**
 * Pure components, used as delegates. A component is a plain class that
 * reads its state, says how to show it, and asks for changes by emitting
 * events. It isn't an element, and it doesn't touch the DOM. A hidden
 * element class in this module stands in front of it and handles the
 * element protocol for it.
 *
 *     <template>
 *       <button data-slot="label" data-attr="class=classes">Open</button>
 *     </template>
 *     <script>
 *       export default class Opener extends Mumu<{ open: boolean }> {
 *         static template = template
 *         static state = { open: false }
 *
 *         get label(): string {
 *           return this.state.open ? 'Close' : 'Open'
 *         }
 *         get classes(): string {
 *           return this.state.open ? 'open' : ''
 *         }
 *         onClick(): void {
 *           this.emit('toggle')
 *         }
 *       }
 *     </script>
 *
 * `mumuElement(Component)` makes the element class that stands in front of
 * a component, for customElements.define. The element's `delegate` is the
 * component. A class that's already an element is returned unchanged. That's
 * the way out for a component that needs the element itself, such as one
 * that draws on a canvas.
 *
 * State. `static state` names the element's properties and gives their
 * defaults. Setting one, as in `el.open = true`, replaces the state with a
 * new frozen object and renders. Setting a property to the value it already
 * has does neither. The component reads the state as `this.state`, and
 * can't change it: a setter in a component is an error.
 *
 * Render. Every `data-slot`, and every slot that a `data-attr` names, is
 * filled with the state property of that name. If there's no such state
 * property, it's filled with the component's property of that name, usually
 * a getter that works out what to show. A boolean adds or removes the
 * attribute it fills, as `disabled` needs. `data-prop` sets an element's
 * properties instead, as in `data-prop="value=level"`. That's also how one
 * component passes state to another inside it.
 *
 * A slot with a row inside it takes a list. The row is an element marked
 * `data-pat="foreach"`, or a `<template>` marked that way, which holds the
 * row and stays inert until it's copied. Each item in the list is an object
 * of slot values, and fills a copy of the row, including its `data-prop`
 * properties, so a row can be another component. Any slot can have one row,
 * and only one. A list of objects for a slot with no row is an error, and so
 * is a second row in one slot. Rows are kept from one list to the next. Each
 * is matched to an item by the item's `key`, or by position if it has no
 * key, and is filled again only when its item's values change.
 *
 * A slot is only filled when its value isn't identical to the one it had
 * last time, so a render only writes what changed.
 *
 * Events. A component method named `on` plus a DOM event name, in any case,
 * such as `onClick(event)`, `onKeyDown` or `onPointerCancel`, is called for
 * that event anywhere in the shadow root, whether or not the event bubbles.
 * A method named for an event that no element has is an error.
 * `emit(name, detail)` dispatches a custom event from the element, for the
 * state's owner. It bubbles out of every component it's nested in, up to
 * wherever the state is kept.
 *
 * Focus. The element passes focus to what's inside it. An element marked
 * `autofocus` in the template gets the focus when the component appears.
 *
 * Its own elements. `data-ref="name"` puts an element in `this.refs`. A
 * component can do what it likes with its own elements; only the state is
 * off limits. Lifecycle methods are declared on `Mumu` and overridden as
 * needed: `onMount()` runs when the component appears (and may return a
 * cleanup function to run on unmount), `onUnmount()` runs when it leaves
 * the page, `onRender()` runs after every render, and `onUpdate(prevState)`
 * runs after each render caused by a state change.
 *
 * Define the elements before anything creates one. If an element is created
 * and its state set before customElements.define, those values would hide
 * its state properties.
 *
 *     import Opener from './opener.sfc.html'
 *     customElements.define('my-opener', mumuElement(Opener))
 */
import * as patslot from './patslot.js'
import type { Pattern } from './patslot.js'
import { show, read, isControl, form_args, claimed } from './controls.js'
import type { FormArgs } from './controls.js'

/**
 * Return the interaction timer, if the page installed one as
 * `globalThis.__mumuPerf`. It's told each step from an event to the render
 * that the event causes.
 */
function perf():
  { step(what: string): void; handled(event: string): void } | undefined {
  return (globalThis as { __mumuPerf?: ReturnType<typeof perf> }).__mumuPerf
}

/** The rows in a slot, by key, each with the item it was filled from. */
type Rows = Map<unknown, { row: Element; item: Record<string, unknown> }>

/**
 * Move a kept row to where it now belongs, keeping the focus and a field's
 * selection inside it. Moving a row takes it out of the page and puts it
 * back, which takes the focus away from whatever in it had it. That would
 * lose the user's place when someone else's change reorders the list. Where
 * the browser has moveBefore, the row keeps the focus as it moves.
 * Elsewhere, the focus is restored afterwards.
 */
function moveRow(holder: Element, row: Element, before: Element | null): void {
  const moving = holder as Element & {
    moveBefore?: (node: Node, child: Node | null) => void
  }
  if (typeof moving.moveBefore === 'function') {
    try {
      moving.moveBefore(row, before)
      return
    } catch {
      // It can't be moved that way, for example because it's in another
      // document, so insert it the usual way.
    }
  }
  // Find what has the focus, going down into each component's shadow root.
  const root = holder.getRootNode() as Document | ShadowRoot
  let focused: Element | null = root.activeElement
  if (!focused || !row.contains(focused)) {
    holder.insertBefore(row, before)
    return
  }
  while (focused.shadowRoot?.activeElement) {
    focused = focused.shadowRoot.activeElement
  }
  const field =
    focused instanceof HTMLInputElement ||
    focused instanceof HTMLTextAreaElement
      ? focused
      : null
  const selection = field
    ? ([field.selectionStart, field.selectionEnd] as const)
    : null
  holder.insertBefore(row, before)
  ;(focused as HTMLElement).focus({ preventScroll: true })
  if (field && selection && selection[0] !== null) {
    field.setSelectionRange(selection[0], selection[1])
  }
}

/** Whether two items have identical values. */
function sameValues(
  a: Record<string, unknown>,
  b: Record<string, unknown>,
): boolean {
  const keys = Object.keys(a)
  return (
    keys.length === Object.keys(b).length &&
    keys.every((k) => k in b && a[k] === b[k])
  )
}

// The fill in progress for each element, if any.
const filling = new WeakMap<Element, Promise<void>>()

/**
 * Fill an element's slots after any fill of it that's still in progress.
 * patslot's fill is asynchronous: it waits between slots, because a slot
 * can be a promise. So two fills in a row, such as from setting two
 * properties, would interleave, and the first fill's later slots would
 * overwrite the second's. When every render filled every slot, the last
 * render fixed that. Now that a render only fills the slots that changed,
 * fills have to run one after another. A fill with nothing ahead of it
 * starts right away.
 */
function fillInOrder(el: Element, values: Record<string, Pattern>): void {
  const ahead = filling.get(el)
  // patslot's types say HTMLElement, but it fills any element, including SVG.
  const fill = () => patslot.fill(el as HTMLElement, values)
  const done: Promise<void> = ahead ? ahead.then(fill) : fill()
  filling.set(el, done)
  void done.finally(() => {
    if (filling.get(el) === done) filling.delete(el)
  })
}

/** An empty list of rows, shared so that "still empty" is identical to last time. */
const NONE: Record<string, unknown>[] = []

/**
 * Every event a component can handle with a method named `on` plus the
 * event's name, in any case, such as `onClick`, `onKeyDown` or
 * `onPointerCancel`. These are the element events in the HTML standard (its
 * GlobalEventHandlers), and in the related standards: UI Events' focus and
 * composition events, Pointer Events, Touch Events, CSS Animations and
 * Transitions, and the Clipboard and Fullscreen APIs. Chromium and WebKit
 * agree on all of them except two groups. Browsers only offer touch events
 * on a touch screen. Chromium fires focusin and focusout but has no handler
 * properties for them. Vendor-prefixed events, and events that only one
 * engine has, are left out.
 */
const EVENTS = new Set([
  // Mouse events, and the clicks that any pointer makes
  'auxclick',
  'click',
  'contextmenu',
  'dblclick',
  'mousedown',
  'mouseenter',
  'mouseleave',
  'mousemove',
  'mouseout',
  'mouseover',
  'mouseup',
  'wheel',
  // Pointer Events
  'gotpointercapture',
  'lostpointercapture',
  'pointercancel',
  'pointerdown',
  'pointerenter',
  'pointerleave',
  'pointermove',
  'pointerout',
  'pointerover',
  'pointerup',
  // Touch Events
  'touchcancel',
  'touchend',
  'touchmove',
  'touchstart',
  // Keyboard, and typing with an input method
  'keydown',
  'keypress',
  'keyup',
  'compositionend',
  'compositionstart',
  'compositionupdate',
  // Focus
  'blur',
  'focus',
  'focusin',
  'focusout',
  // Forms and editing
  'beforeinput',
  'change',
  'formdata',
  'input',
  'invalid',
  'reset',
  'select',
  'selectionchange',
  'selectstart',
  'submit',
  // Clipboard
  'copy',
  'cut',
  'paste',
  // Drag and drop
  'drag',
  'dragend',
  'dragenter',
  'dragleave',
  'dragover',
  'dragstart',
  'drop',
  // Dialogs, popovers, <details>, and invoker commands
  'beforetoggle',
  'cancel',
  'close',
  'command',
  'toggle',
  // Scrolling and size
  'resize',
  'scroll',
  'scrollend',
  // CSS Animations and Transitions
  'animationcancel',
  'animationend',
  'animationiteration',
  'animationstart',
  'transitioncancel',
  'transitionend',
  'transitionrun',
  'transitionstart',
  // Loading: images, scripts, iframes, media
  'abort',
  'error',
  'load',
  'loadeddata',
  'loadedmetadata',
  'loadstart',
  'progress',
  // Media playback
  'canplay',
  'canplaythrough',
  'cuechange',
  'durationchange',
  'emptied',
  'ended',
  'pause',
  'play',
  'playing',
  'ratechange',
  'seeked',
  'seeking',
  'stalled',
  'suspend',
  'timeupdate',
  'volumechange',
  'waiting',
  // Fullscreen, content-visibility, find-in-page, and slots
  'beforematch',
  'contentvisibilityautostatechange',
  'fullscreenchange',
  'fullscreenerror',
  'slotchange',
])

/** Component methods that get called, but don't handle an event. */
const LIFECYCLE = new Set(['onMount', 'onUnmount', 'onRender', 'onUpdate'])

/** What the element gives its delegate: the state, and a way to emit events. */
interface Link {
  state: object
  emit: (name: string, detail?: unknown) => void
  refs: Record<string, Element>
  /**
   * Set when this component owns the state, as an app does. It applies a
   * bound control's change to its state. Any other component passes the
   * change up to its owner, the same way events go.
   */
  commit?: (change: Record<string, unknown>) => void
}

/** The name prefix that binds a control to the state: `this.draft` is the state's draft. */
const BOUND = 'this.'
const BOUND_SELECTOR = '[name^="this."]'
/** The event a component sends up to its owner when a bound control changes. */
const BIND = 'mumu-bind'

interface Bind {
  path: string[]
  value: unknown
}

/** The state path that a control's name binds it to, or null if it isn't bound. */
function boundPath(el: Element): string[] | null {
  const name = el.getAttribute('name')
  return name?.startsWith(BOUND) ? name.slice(BOUND.length).split('.') : null
}

/** Return what's at a path in a value. */
function getIn(value: unknown, path: string[]): unknown {
  for (const key of path) {
    if (value === null || typeof value !== 'object') return undefined
    value = (value as Record<string, unknown>)[key]
  }
  return value
}

/**
 * Return a copy of a value with what's at a path replaced. Each object along
 * the path is copied and frozen. Everything else is shared, so what didn't
 * change is still `===` to what it was.
 */
function setIn(value: unknown, path: string[], to: unknown): unknown {
  if (!path.length) return to
  const [key, ...rest] = path
  const copy = (
    Array.isArray(value) ? [...(value as unknown[])] : { ...(value as object) }
  ) as Record<string, unknown>
  copy[key] = setIn(copy[key], rest, to)
  return Object.freeze(copy)
}

/** The elements under node, including node itself, that match a selector. */
function within(node: ParentNode, selector: string): Element[] {
  const found = Array.from(node.querySelectorAll(selector))
  if (node instanceof Element && node.matches(selector)) found.unshift(node)
  return found
}

const links = new WeakMap<object, Link>()

/** The element's method that state property setters call. A symbol, so no name can collide with it. */
const UPDATE = Symbol('update')

export class Mumu<
  S extends object,
  R extends object = Record<string, HTMLElement>,
> {
  /** The component's `<template>`, as its .sfc.html script sees it. */
  static template: HTMLTemplateElement
  /** The element's state properties, with their defaults. */
  static state: object = {}

  /** The state, as its owner last set it. It's read-only and frozen. */
  protected get state(): Readonly<S> {
    return links.get(this)!.state as Readonly<S>
  }

  /** Ask for a change by sending a custom event from the element to the state's owner. */
  protected emit(name: string, detail?: unknown): void {
    links.get(this)!.emit(name, detail)
  }

  /**
   * The template's elements marked `data-ref="name"`, by name. These are the
   * elements the component works with directly. A component can do what it
   * likes with its own elements, such as read a form, open a dialog, or draw
   * on a canvas. It can only read the state, though. refs is filled when the
   * component first appears. Elements inside a row pattern aren't included,
   * because there's one per row.
   */
  protected get refs(): R {
    return links.get(this)!.refs as R
  }

  /** Called when the component appears in the page. May return a cleanup function. */
  onMount(): void | (() => void) {}

  /** Called when the component leaves the page. */
  onUnmount(): void {}

  /** Called after every render, including the initial mount render. */
  onRender(): void {}

  /** Called after a render caused by a state change, with the previous frozen state. */
  onUpdate(_prevState: Readonly<S>): void {}
}

type Delegate = typeof Mumu<object, object>

/**
 * Return the slot names a template fills, from data-slot and data-attr, and
 * the row pattern inside each slot, if any. Separately, return the slots
 * that its data-prop properties are set from. Anything inside a pattern
 * belongs to the pattern, is filled once per row, and isn't counted for the
 * template.
 */
function slotsOf(
  markup: ParentNode,
  name: string,
): {
  slots: string[]
  rows: Map<string, Element>
  props: string[]
} {
  const names = new Set<string>()
  const props = new Set<string>()
  const rows = new Map<string, Element>()
  const own = (el: Element) => !el.closest('[data-pat]')
  for (const el of Array.from(markup.querySelectorAll('[data-slot]')).filter(
    own,
  )) {
    const slot = el.getAttribute('data-slot')!
    names.add(slot)
    // The slot's own row, not one inside another pattern in the slot.
    const found = Array.from(
      el.querySelectorAll('[data-pat="foreach"]'),
    ).filter((row) => !row.parentElement!.closest('[data-pat]'))
    if (found.length > 1) {
      throw new Error(
        `${name}'s slot ${slot} has ${found.length} data-pat="foreach" rows; a list has one`,
      )
    }
    if (found.length) rows.set(slot, rowOf(found[0], name, slot))
  }
  for (const el of Array.from(markup.querySelectorAll('[data-attr]')).filter(
    own,
  )) {
    for (const [, slot] of pairs(el, 'data-attr')) names.add(slot)
  }
  for (const el of Array.from(markup.querySelectorAll('[data-prop]')).filter(
    own,
  )) {
    for (const [, slot] of pairs(el, 'data-prop')) props.add(slot)
  }
  return { slots: [...names], rows, props: [...props] }
}

/**
 * Return a slot's row: the marked element, or, if that's a `<template>`, the
 * one element inside it. A row in a template is inert until it's copied in:
 * components in it aren't created and do nothing. That's what a page needs
 * when its markup is an app's template, because its rows are already in the
 * page as it loads.
 */
function rowOf(marked: Element, name: string, slot: string): Element {
  if (!(marked instanceof HTMLTemplateElement)) return marked
  const elements = marked.content.children
  if (elements.length !== 1) {
    throw new Error(
      `${name}'s slot ${slot} has a data-pat="foreach" template with ${elements.length} elements in it; a row is one`,
    )
  }
  // Mark it as a row, like one written without a template. Filling the
  // component's own elements skips its rows, because rows are filled from
  // their items.
  const row = elements[0].cloneNode(true) as Element
  row.setAttribute('data-pat', 'foreach')
  return row
}

/** Return an element's `name=slot` pairs, from data-attr or data-prop. */
function pairs(el: Element, attribute: string): [string, string][] {
  const found: [string, string][] = []
  for (const pair of (el.getAttribute(attribute) ?? '').split(',')) {
    const eq = pair.indexOf('=')
    const name = pair.slice(0, eq).trim()
    const slot = pair.slice(eq + 1).trim()
    if (eq !== -1 && name && slot) found.push([name, slot])
  }
  return found
}

/** The component's own properties, from its class down to Mumu, nearest first. */
function propertiesOf(cls: Delegate): Map<string, PropertyDescriptor> {
  const found = new Map<string, PropertyDescriptor>()
  let proto = cls.prototype as object | null
  while (proto && proto !== Mumu.prototype) {
    for (const [key, d] of Object.entries(
      Object.getOwnPropertyDescriptors(proto),
    )) {
      if (key !== 'constructor' && !found.has(key)) found.set(key, d)
    }
    proto = Object.getPrototypeOf(proto) as object | null
  }
  return found
}

/** A component's description, worked out once from its class and markup. */
interface Shape {
  name: string
  defaults: object
  keys: string[]
  slots: string[]
  rows: Map<string, Element>
  props: string[]
  handlers: [string, string][]
  onMount: (() => void | (() => void)) | undefined
  onUnmount: (() => void) | undefined
  onRender: (() => void) | undefined
  onUpdate: ((prevState: Readonly<object>) => void) | undefined
}

/**
 * Work out a component's shape: its state, the slots its markup fills, and
 * its event and lifecycle methods. Throw if the component would change its
 * state, or has a method named for an event that doesn't exist.
 */
function shapeOf(component: Delegate, markup: ParentNode): Shape {
  const name = component.name
  const defaults = component.state
  const keys = Object.keys(defaults)
  const properties = propertiesOf(component)
  const { slots, rows, props } = slotsOf(markup, name)

  for (const [key, d] of properties) {
    if (d.set) {
      throw new Error(
        `${name} defines a setter for ${key}: a component only reads its state, ` +
          'and asks for changes with emit()',
      )
    }
  }
  for (const key of keys) {
    if (properties.has(key))
      throw new Error(`${name} defines ${key}, which is a state property`)
  }
  // Each `on` method and the event it handles. A method named for an event
  // that doesn't exist, like `onClik`, would never be called, so it's an
  // error here instead.
  const handlers: [string, string][] = []
  for (const [method, d] of properties) {
    if (!/^on[A-Z]/.test(method) || LIFECYCLE.has(method)) continue
    if (typeof d.value !== 'function') continue
    const event = method.slice(2).toLowerCase()
    if (!EVENTS.has(event)) {
      throw new Error(
        `${name}.${method} is named for no event: "${event}" is not one an element has`,
      )
    }
    handlers.push([event, method])
  }
  checkBindings(name, markup, rows, keys, properties)
  return {
    name,
    defaults,
    keys,
    slots,
    rows,
    props,
    handlers,
    onMount: properties.get('onMount')?.value as
      (() => void | (() => void)) | undefined,
    onUnmount: properties.get('onUnmount')?.value as (() => void) | undefined,
    onRender: properties.get('onRender')?.value as (() => void) | undefined,
    onUpdate: properties.get('onUpdate')?.value as
      ((prevState: Readonly<object>) => void) | undefined,
  }
}

/**
 * Check, when the component is defined, what binds to the state and what
 * dialogs call. A bound control's path must start with a state property, not
 * a getter, because a getter only presents the state and has nothing to
 * write to. A control in a row binds through the row's item, so the row's
 * list must be a state property. Controls in a dialog can't bind: what's
 * typed in a dialog is a draft, passed to the method its form names when
 * it's submitted.
 */
function checkBindings(
  name: string,
  markup: ParentNode,
  rows: Map<string, Element>,
  keys: string[],
  properties: Map<string, PropertyDescriptor>,
): void {
  const own = within(markup, BOUND_SELECTOR).filter(
    (el) => !el.closest('[data-pat]'),
  )
  const scopes: [Element[], string | null][] = [[own, null]]
  for (const [slot, row] of rows)
    scopes.push([within(row, BOUND_SELECTOR), slot])
  for (const [bound, slot] of scopes) {
    for (const el of bound) {
      const what = el.getAttribute('name')!
      if (el.closest('dialog')) {
        throw new Error(
          `${name} binds ${what} in a dialog: a dialog's form is a draft, ` +
            'given to its method as it is submitted',
        )
      }
      const top = slot ?? boundPath(el)![0]
      if (!keys.includes(top)) {
        throw new Error(
          slot
            ? `${name}'s ${slot} rows bind ${what}, but ${slot} is not in its state: ` +
                'a getter only presents the state, and cannot be written to'
            : `${name} binds ${what}, but ${top} is not in its state: ` +
                'a getter only presents the state, and cannot be written to',
        )
      }
    }
  }
  const forms = [markup, ...rows.values()].flatMap((node) =>
    within(node, 'dialog form input[name="method"]'),
  )
  for (const input of forms) {
    const method = (input as HTMLInputElement).value
    if (typeof properties.get(method)?.value !== 'function') {
      throw new Error(
        `${name} has no method ${method}, which its dialog's form calls`,
      )
    }
  }
}

/**
 * A component drawn into a root, which is either a component element's
 * shadow root or markup already in a page. It remembers what it last drew
 * there, so that a render only writes what changed.
 */
class View {
  readonly shape: Shape
  readonly delegate: Mumu<object, object>
  readonly link: Link
  #root: Element | ShadowRoot | null = null
  #mounted = false
  #cleanup: (() => void) | undefined
  // The value each data-prop property was last set to, per element.
  #set = new WeakMap<Element, Map<string, unknown>>()
  // The value each slot was last filled with.
  #filled = new Map<string, unknown>()
  // The list each row slot was last filled from.
  #rowsShown = new Map<string, unknown>()
  // The rows in each slot, by key, each with the item it was filled from.
  #rows = new WeakMap<Element, Rows>()
  // The value each bound control last showed.
  #shown = new WeakMap<Element, unknown>()

  constructor(shape: Shape, delegate: Mumu<object, object>, link: Link) {
    this.shape = shape
    this.delegate = delegate
    this.link = link
  }

  get attached(): boolean {
    return this.#root !== null
  }

  /**
   * Start drawing into root, which holds the component's markup. Find its
   * refs, listen for its events, render, and tell the component it has
   * appeared.
   */
  attach(root: Element | ShadowRoot): void {
    const { name, handlers } = this.shape
    this.#root = root
    for (const el of Array.from(root.querySelectorAll('[data-ref]'))) {
      if (!el.closest('[data-pat]'))
        this.link.refs[el.getAttribute('data-ref')!] = el
    }
    const delegate = this.delegate as unknown as Record<
      string,
      (event: Event) => void
    >
    // Listen in the capture phase, so that events that don't bubble, such as
    // a dialog's close, are heard too.
    for (const [event, method] of handlers) {
      root.addEventListener(
        event,
        (e) => {
          if (event === 'click') perf()?.step(`${name}.${method}`)
          delegate[method].call(delegate, e)
        },
        true,
      )
    }
    // Bound controls work both ways: renders show the state in them, and
    // what's typed goes to the state's owner. Listen in the bubble phase, so
    // the innermost component hears its own controls first.
    root.addEventListener('input', (e) => this.#input(e))
    root.addEventListener(BIND, (e) => this.#bind(e as CustomEvent<Bind>))
    root.addEventListener('submit', (e) => this.#submit(e as SubmitEvent))
    // For markup in the page, the state module leaves its this.* controls alone.
    if (root instanceof Element) claimed.add(root)
    this.render()
    this.mount()
    // An element marked autofocus in the template gets the focus when the
    // component first appears. This works through a child component too,
    // which passes the focus on to its own element.
    const autofocus = root.querySelector('[autofocus]')
    if (autofocus instanceof HTMLElement) autofocus.focus()
  }

  /**
   * Tell the component it is in the page, if it isn't mounted already. Runs
   * before autofocus on first attach (so it can open a dialog that autofocus
   * reaches into), and again if a disconnected element is re-connected later.
   */
  mount(): void {
    if (this.#mounted) return
    this.#mounted = true
    const { onMount } = this.shape
    if (typeof onMount === 'function') {
      const cleanup = onMount.call(this.delegate)
      if (typeof cleanup === 'function') this.#cleanup = cleanup
    }
  }

  /**
   * Tell the component it has left the page, running any cleanup function
   * returned by `onMount()` and then `onUnmount()`. Safe to call more than once.
   */
  unmount(): void {
    if (!this.#mounted) return
    this.#mounted = false
    const cleanup = this.#cleanup
    this.#cleanup = undefined
    try {
      cleanup?.()
    } finally {
      const { onUnmount } = this.shape
      if (typeof onUnmount === 'function') onUnmount.call(this.delegate)
    }
  }

  /**
   * Apply the whole change to the state at once, and render once. Values
   * identical to the ones the state already has change nothing, and if
   * nothing changes, nothing renders. So an owner can set its whole state
   * again without checking what changed.
   */
  set(change: Record<string, unknown>): void {
    const state = this.link.state as Record<string, unknown>
    if (Object.keys(change).every((key) => state[key] === change[key])) return
    const prevState = this.link.state
    this.link.state = Object.freeze({ ...state, ...change })
    this.render(prevState)
  }

  render(prevState?: Readonly<object>): void {
    const root = this.#root
    if (!root) return
    const { name, slots, rows, props, onRender, onUpdate } = this.shape
    const state = this.link.state as Record<string, Pattern>
    const delegate = this.delegate as unknown as Record<string, Pattern>
    const values: Record<string, Pattern> = {}
    for (const slot of slots) {
      const value = slot in state ? state[slot] : delegate[slot]
      // A slot whose value is identical to the one it was last filled with
      // is already showing it. Its text and attributes aren't written again,
      // so a render only touches what changed.
      if (this.#filled.has(slot) && this.#filled.get(slot) === value) continue
      this.#filled.set(slot, value)
      // A boolean adds or removes an attribute, such as `disabled`. patslot
      // can't do that: it always writes a value, and a boolean attribute with
      // any value, even "false", means true.
      if (typeof value === 'boolean') {
        this.#toggle(slot, value)
        continue
      }
      // A slot with a row pattern takes a list: one copy of the row for each
      // item, filled with the item's slot values.
      const pattern = rows.get(slot)
      if (pattern) {
        const items = Array.isArray(value)
          ? (value as unknown as Record<string, unknown>[])
          : NONE
        this.#fillRows(slot, pattern, items)
        continue
      }
      // A list of objects needs a row, and this slot has none. patslot would
      // show each object as "[object Object]".
      if (
        Array.isArray(value) &&
        value.some((v) => typeof v === 'object' && v && !(v instanceof Node))
      ) {
        throw new Error(
          `${name}'s ${slot} is a list of objects, but its slot has no data-pat="foreach" row`,
        )
      }
      values[slot] = value
    }
    if (Object.keys(values).length) {
      for (const element of Array.from(root.children)) {
        if (
          element instanceof HTMLElement &&
          !(element instanceof HTMLStyleElement)
        ) {
          fillInOrder(element, values)
        }
      }
    }
    if (props.length) this.#setProps(root)
    this.#showBound(root)
    // Let the component update its own elements after each render, for
    // example to redraw a canvas. Rows that are still being filled might not
    // be in place yet.
    if (typeof onRender === 'function') onRender.call(this.delegate)
    if (
      prevState !== undefined &&
      this.#mounted &&
      typeof onUpdate === 'function'
    ) {
      onUpdate.call(this.delegate, prevState)
    }
  }

  /**
   * Set each data-prop property from its slot, such as an input's `value` or
   * a child component's state. Only set it when the slot's value has changed
   * since it was last set here. A range input that the user is dragging
   * holds its own value until its owner responds. Setting the old value
   * again on every render in between would snap it back under the pointer.
   */
  #setProps(root: Element | ShadowRoot): void {
    const state = this.link.state as Record<string, unknown>
    const delegate = this.delegate as unknown as Record<string, unknown>
    for (const el of Array.from(root.querySelectorAll('[data-prop]'))) {
      if (el.closest('[data-pat]')) continue
      let set = this.#set.get(el)
      if (!set) this.#set.set(el, (set = new Map()))
      for (const [name, slot] of pairs(el, 'data-prop')) {
        const value = slot in state ? state[slot] : delegate[slot]
        if (set.has(name) && set.get(name) === value) continue
        ;(el as unknown as Record<string, unknown>)[name] = value
        set.set(name, value)
      }
    }
  }

  /**
   * Show the state in each bound control whose value has changed since it
   * was last shown. A control that's being typed in already shows what the
   * state has, because that's what was typed. If the state changes under it,
   * for example when a draft is cleared after it's added, the control shows
   * the change.
   */
  #showBound(root: Element | ShadowRoot): void {
    const state = this.link.state
    for (const el of Array.from(root.querySelectorAll(BOUND_SELECTOR))) {
      if (el.closest('[data-pat]') || !isControl(el)) continue
      const value = getIn(state, boundPath(el)!)
      if (this.#shown.has(el) && this.#shown.get(el) === value) continue
      this.#shown.set(el, value)
      show(el, value)
    }
  }

  /** The state path of an element's row: the row's list, and its index. */
  #scopeOf(el: Element): string[] {
    const row = el.closest('[data-pat="foreach"]')
    if (!row) return []
    const holder = row.parentElement!
    const slot = holder.getAttribute('data-slot')!
    if (!this.shape.keys.includes(slot)) {
      throw new Error(
        `${this.shape.name}'s ${slot} rows bind, but ${slot} is not in its state: ` +
          'a getter only presents the state, and cannot be written to',
      )
    }
    const items = this.#rowsShown.get(slot) as unknown[]
    for (const { row: shown, item } of this.#rows.get(holder)?.values() ?? []) {
      if (shown === row) return [slot, String(items.indexOf(item))]
    }
    throw new Error(`${this.shape.name}'s ${slot} has a row it did not draw`)
  }

  /** Handle a change to one of this component's bound controls. */
  #input(e: Event): void {
    const el = e.target
    if (!isControl(el)) return
    const path = boundPath(el)
    if (!path || el.closest('dialog')) return
    this.#commit([...this.#scopeOf(el), ...path], read(el))
  }

  /**
   * Handle a bound change from a component inside this one. The child's
   * state came from this component through data-prop, so the change goes to
   * the state it came from.
   */
  #bind(e: CustomEvent<Bind>): void {
    e.stopPropagation()
    const host = e.target as Element
    const [key, ...rest] = e.detail.path
    const from = pairs(host, 'data-prop').find(([name]) => name === key)?.[1]
    if (!from) {
      throw new Error(
        `<${host.localName}> binds its ${key}, which ${this.shape.name} does not give it by data-prop`,
      )
    }
    const scope = this.#scopeOf(host)
    if (!scope.length && !this.shape.keys.includes(from)) {
      throw new Error(
        `<${host.localName}> binds its ${key}, which ${this.shape.name} gives it from ${from}: ` +
          'a getter only presents the state, and cannot be written to',
      )
    }
    this.#commit([...scope, from, ...rest], e.detail.value)
  }

  /** Change the state at a path: in the app's own state, or else through its owner. */
  #commit(path: string[], value: unknown): void {
    const state = this.link.state as Record<string, unknown>
    if (getIn(state, path) === value) return
    if (this.link.commit) {
      const [key, ...rest] = path
      this.link.commit({ [key]: setIn(state[key], rest, value) })
    } else {
      this.link.emit(BIND, { path, value } satisfies Bind)
    }
  }

  /**
   * Handle a dialog form's submit. Call the method named by the form's
   * `method` input with the form's values, and close the dialog. A submit
   * button whose value is `cancel` closes the dialog without calling
   * anything, like Escape.
   */
  #submit(e: SubmitEvent): void {
    const form = e.target
    if (!(form instanceof HTMLFormElement)) return
    const dialog = form.closest('dialog')
    const named = form.querySelector<HTMLInputElement>('input[name="method"]')
    if (!dialog || !named) return
    e.preventDefault()
    const button = e.submitter
    const returnValue =
      button instanceof HTMLButtonElement || button instanceof HTMLInputElement
        ? button.value
        : ''
    if (returnValue !== 'cancel') {
      const args: FormArgs = form_args(form)
      delete args['method']
      const delegate = this.delegate as unknown as Record<
        string,
        (args: FormArgs) => void
      >
      delegate[named.value].call(delegate, args)
    }
    dialog.close(returnValue)
  }

  /**
   * Put one copy of the row in the slot for each item, and fill it from the
   * item. patslot fills its slots and attributes, and this method sets its
   * data-prop properties. The copies are inserted directly, not cloned again
   * as patslot would, so the properties stay. The properties are set once
   * the copies are in the page, where any component in a row has been
   * upgraded to its element class.
   *
   * Rows are kept from one list to the next. Each row is matched to an item
   * by the item's `key`, if it has one, or else by its position in the list.
   * So adding an item to the end of a list adds one row and doesn't touch the
   * others. If items can be added or removed anywhere in a list, such as a
   * chat whose oldest message disappears, give each item a key. A kept row is
   * only filled again if its item's values differ, compared one by one, from
   * the ones the row was last filled from.
   */
  #fillRows(
    slot: string,
    pattern: Element,
    items: Record<string, unknown>[],
  ): void {
    // The same list as last time means the same rows, so a long list that
    // doesn't change, such as a map's countries, isn't even looked through.
    if (this.#rowsShown.get(slot) === items) return
    this.#rowsShown.set(slot, items)
    for (const holder of Array.from(
      this.#root!.querySelectorAll('[data-slot]'),
    )) {
      if (
        holder.getAttribute('data-slot') !== slot ||
        holder.closest('[data-pat]')
      )
        continue
      const before = this.#rows.get(holder)
      const after: Rows = new Map()
      const fill: [Element, Record<string, unknown>][] = []
      const made: Element[] = []
      const wanted = items.map((item, i) => {
        let key: unknown = 'key' in item ? item.key : i
        // Two items with the same key would share a row, so give the second
        // its own.
        if (after.has(key)) key = Symbol('duplicate key')
        const kept = before?.get(key)
        const row = kept?.row ?? (pattern.cloneNode(true) as Element)
        if (!kept) made.push(row)
        after.set(key, { row, item })
        if (!kept || !sameValues(kept.item, item)) fill.push([row, item])
        return row
      })
      this.#rows.set(holder, after)
      if (!before) {
        // The first time, the slot holds the template's own row. Replace it.
        holder.replaceChildren(...wanted)
      } else {
        // Remove rows that are gone first, so that the remaining rows only
        // move if they have to. Moving a row takes it out of the page and
        // puts it back.
        for (const [key, { row }] of before) {
          if (after.get(key)?.row !== row) row.remove()
        }
        wanted.forEach((row, i) => {
          const here = holder.children[i]
          if (here !== row) moveRow(holder, row, here ?? null)
        })
      }
      for (const [row, item] of fill) {
        fillInOrder(row, item as Record<string, Pattern>)
        for (const el of [
          row,
          ...Array.from(row.querySelectorAll('[data-prop]')),
        ]) {
          for (const [name, from] of pairs(el, 'data-prop')) {
            ;(el as unknown as Record<string, unknown>)[name] = item[from]
          }
        }
        for (const el of within(row, BOUND_SELECTOR)) {
          if (isControl(el)) show(el, getIn(item, boundPath(el)!))
        }
      }
      // A dialog that's a row, in a list of zero or one that's there while
      // the state says so, opens as it appears.
      for (const row of made) {
        if (row instanceof HTMLDialogElement && row.isConnected && !row.open) {
          row.showModal()
        }
      }
    }
  }

  /** Add or remove every attribute a `data-attr` fills from this slot. */
  #toggle(slot: string, on: boolean): void {
    for (const el of Array.from(this.#root!.querySelectorAll('[data-attr]'))) {
      for (const [name, from] of pairs(el, 'data-attr')) {
        if (from === slot) el.toggleAttribute(name, on)
      }
    }
  }
}

/** Create a delegate, and the link between it and what draws it. */
function delegateFor(
  shape: Shape,
  component: Delegate,
  emitFrom: () => EventTarget,
  label: () => string,
): { delegate: Mumu<object, object>; link: Link } {
  const delegate = new component()
  const link: Link = {
    state: Object.freeze({ ...shape.defaults }),
    refs: {},
    emit: (event, detail) => {
      perf()?.step(`emit ${event} from ${label()}`)
      // composed, so the event leaves every shadow root it's inside, and a
      // nested component's request reaches the state's owner.
      emitFrom().dispatchEvent(
        new CustomEvent(event, { bubbles: true, composed: true, detail }),
      )
      perf()?.handled(event)
    },
  }
  links.set(delegate, link)
  return { delegate, link }
}

/**
 * Return the element class for a component, ready to define. Anything that
 * isn't a Mumu subclass, which means it's already an element class, is
 * returned unchanged.
 */
export function mumuElement(
  cls: Delegate | CustomElementConstructor,
): CustomElementConstructor {
  if (!(cls.prototype instanceof Mumu)) return cls as CustomElementConstructor
  const component = cls as Delegate
  const shape = shapeOf(component, component.template.content)
  const { name, keys } = shape
  for (const key of keys) {
    // The state is the element's interface, so its names must not already
    // exist on elements. `title` or `role` would hide the element's own.
    if (key in HTMLElement.prototype || key === 'delegate') {
      throw new Error(
        `${name}'s state property ${key} is already a property of every element`,
      )
    }
  }

  class MumuHost extends HTMLElement {
    readonly delegate: Mumu<object, object>
    #view: View

    constructor() {
      super()
      for (const key of keys) {
        // A value set before the element was defined, for example by markup
        // parsed before customElements.define, is an own property of the
        // element, and hides the state property. Define elements first.
        if (Object.prototype.hasOwnProperty.call(this, key)) {
          throw new Error(
            `<${this.localName}>.${key} was set before the element was defined; ` +
              'define custom elements before anything creates them',
          )
        }
      }
      const { delegate, link } = delegateFor(
        shape,
        component,
        () => this,
        () => `<${this.localName}>`,
      )
      this.delegate = delegate
      this.#view = new View(shape, delegate, link)
    }

    /** Called by each state property's setter. */
    [UPDATE](key: string, value: unknown): void {
      this.#view.set({ [key]: value })
    }

    connectedCallback(): void {
      // Attach only once. An element moved in the DOM is connected again, and
      // a shadow root can't be attached twice.
      if (this.#view.attached) {
        this.#view.render()
        this.#view.mount()
        return
      }
      // With delegatesFocus, focusing the element focuses the first focusable
      // thing in it, so an owner can focus a component's input.
      const root = this.attachShadow({ mode: 'open', delegatesFocus: true })
      root.appendChild(component.template.content.cloneNode(true))
      this.#view.attach(root)
    }

    disconnectedCallback(): void {
      // Defer unmount by a microtask so moving an element in the DOM
      // (insertBefore / append) doesn't spuriously unmount and remount it.
      queueMicrotask(() => {
        if (!this.isConnected) this.#view.unmount()
      })
    }
  }

  // Put the state properties on the element's prototype, so `key in el` finds
  // them, as it does for a built-in element's properties.
  for (const key of keys) {
    Object.defineProperty(MumuHost.prototype, key, {
      get(this: MumuHost) {
        return (links.get(this.delegate)!.state as Record<string, unknown>)[key]
      },
      set(this: MumuHost, value: unknown) {
        this[UPDATE](key, value)
      },
      enumerable: true,
      configurable: true,
    })
  }
  return MumuHost
}

/**
 * Draw a component into markup that's already in the page, rather than into
 * an element's shadow root. root's contents are its template, and it renders
 * there. Its events are dispatched from root. `set` applies a whole change
 * to its state at once, and renders once.
 *
 * This is for an app, whose markup is the page itself. A component that
 * goes in a page is an element, made with mumuElement.
 */
export function mumuView<S extends object>(
  cls: Delegate,
  root: Element,
  commit?: (change: Partial<S>) => void,
): {
  delegate: Mumu<S, object>
  set(change: Partial<S>): void
  unmount(): void
} {
  const shape = shapeOf(cls, root)
  const { delegate, link } = delegateFor(
    shape,
    cls,
    () => root,
    () => shape.name,
  )
  link.commit = commit as Link['commit']
  const view = new View(shape, delegate, link)
  view.attach(root)
  return {
    delegate: delegate as Mumu<S, object>,
    set: (change) => view.set(change as Record<string, unknown>),
    unmount: () => view.unmount(),
  }
}
