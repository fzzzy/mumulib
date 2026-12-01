/**
 * State
 *
 * Holds the application state, and redraws the page when it changes.
 *
 * Types:
 * - State: The application state as an object with string keys and any values.
 * - OnStateChange: A callback that's called with the new state whenever the state changes.
 *
 * Functions:
 * - onstate(onstatechange: OnStateChange)
 *   Registers a callback to call when the state changes.
 *
 * - set_state(newstate: State)
 *   Updates the state and calls the registered callbacks. The new top-level keys are merged into the old ones.
 *
 * - debug(mode: boolean)
 *   Turns debugging on or off. While it's on, each change logs the state and
 *   writes it to the body's data-state, and what changes the state and what
 *   dialogs do are logged too.
 *
 * The state itself isn't exported. Read it from the callback you give to
 * onstate.
 *
 */

import { set, get } from 'object-path'
import { tree as state } from './tree.js'
import { show, drafted, checkable, read, inClaimed } from './controls.js'
import type { Control } from './controls.js'
import { set_debugging, debugging, log } from './debugging.js'

// The caller's own data, in any shape. The published type allows anything,
// because narrowing it would break code that reads its state its own way.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type State = { [key: string]: any } | any
type OnStateChange = (state: State) => Promise<void>

const initialValues: { [key: string]: string } = {}
const obs: OnStateChange[] = []
let loaded = false
let setting = 0
let dirty = false

function debug(mode: boolean) {
  set_debugging(mode)
}

async function onstate(onstatechange: OnStateChange) {
  start()
  if (loaded) {
    await onstatechange(state)
  }
  obs.push(onstatechange)
}

async function _set_state(
  root: State,
  path: string,
  nstate: State,
): Promise<void> {
  start()
  let changed = false
  if (nstate === null) {
    changed = true
  } else {
    if (!path) {
      for (const [k, v] of Object.entries(nstate)) {
        if (root[k] !== v) {
          if (v === undefined) {
            delete root[k]
          } else {
            root[k] = v
          }
          changed = true
        }
      }
    } else {
      const old = get(root, path)
      if (old !== nstate) {
        set(root, path, nstate)
        changed = true
      }
    }
  }
  if (!changed) {
    return
  }
  setting++
  try {
    if (setting === 1) {
      update_dom_state(state)
      if (debugging()) {
        document.body.setAttribute('data-state', JSON.stringify(state))
        log('onstatechange', state)
      }
      for (const onstatechange of obs) {
        await onstatechange(state)
      }
    } else {
      dirty = true
    }
  } finally {
    // Do this even when a callback throws. Otherwise every later change
    // would count as nested in this one, and nothing would render again.
    setting--
    if (setting === 0 && dirty) {
      dirty = false
      // The next frame in a browser, or the next task in Node, which has no
      // frames.
      const later =
        globalThis.requestAnimationFrame ??
        ((then: () => void) => setTimeout(then, 0))
      later(() => set_state(null))
    }
  }
}

async function set_state(nstate: State): Promise<void> {
  await _set_state(state, '', nstate)
}

async function _set_path(
  root: State,
  path: string,
  nstate: State,
): Promise<void> {
  await _set_state(root, path, nstate)
}

async function set_path(path: string, nstate: State): Promise<void> {
  await _set_path(state, path, nstate)
}

function possibly_changed(target: Control) {
  // An empty value means the field was cleared, and is handled like any other.
  if (!target.name || drafted(target) || inClaimed(target)) {
    return
  }
  const name = target.name
  const value = read(target)
  // Compare a text field with what it held when it got the focus. Checkboxes,
  // radio buttons and selects only fire a change event when they change.
  if (
    name !== 'selected' &&
    !checkable(target) &&
    initialValues[name] === value
  ) {
    // Unchanged. Renders skip a field while it's being typed in, so show
    // whatever the state became in the meantime now.
    const [bound, now] = bound_value(state, name)
    if (bound) {
      show(target, now)
    }
    return
  }
  if (name.substring(0, 5) === 'this.') {
    set(state, name.substring(5), value)
    log(`${name} = ${JSON.stringify(value)}`)
    set_state(null)
  } else if (name.substring(0, 9) === 'selected.') {
    // selected is a top-level state key, without "this.". A dialog sets it,
    // but the dialog's own selected.* controls never reach this code.
    const selected = get(state, state['selected'])
    set(selected, name.substring(9), value)
    log(`${name} = ${JSON.stringify(value)}`)
    set_state(null)
  } else if (name === 'selected') {
    set(state, 'selected', value)
    set_state(null)
  }
}

// Nothing listens until the page uses the state. The first call to onstate,
// set_state or set_path starts it. A page that never uses the state, such as
// one that only imports patslot from the library, has no state handlers, and
// a bundler can leave the state module out. If it starts before the page has
// loaded, it draws the page from the state as the page loads. Otherwise it
// draws it right away.
let started = false

// Whether DOMContentLoaded has fired. readyState alone can't tell, because
// it's already "interactive" while module scripts run, before the event. The
// navigation timing records when the event started. Where there's no
// navigation timing, as in Node, a document that isn't loading has loaded.
function contentLoaded(): boolean {
  if (document.readyState === 'complete') {
    return true
  }
  const navigation = globalThis.performance?.getEntriesByType?.(
    'navigation',
  )[0] as PerformanceNavigationTiming | undefined
  if (navigation) {
    return navigation.domContentLoadedEventStart > 0
  }
  return document.readyState !== 'loading'
}

function start() {
  if (started) {
    return
  }
  started = true
  if (!contentLoaded()) {
    document.addEventListener('DOMContentLoaded', async function () {
      loaded = true
      await set_state(null)
    })
  } else {
    loaded = true
    update_dom_state(state)
  }
  document.addEventListener(
    'focus',
    function (e) {
      if (
        (e.target instanceof HTMLInputElement && !checkable(e.target)) ||
        e.target instanceof HTMLTextAreaElement
      ) {
        initialValues[e.target.name] = e.target.value
      }
    },
    true,
  )

  document.addEventListener(
    'focusout',
    function (e: Event) {
      if (
        (e.target instanceof HTMLInputElement && !checkable(e.target)) ||
        e.target instanceof HTMLTextAreaElement
      ) {
        possibly_changed(e.target)
      }
    },
    true,
  )

  document.addEventListener(
    'change',
    function (e: Event) {
      if (
        (e.target instanceof Element && checkable(e.target)) ||
        e.target instanceof HTMLSelectElement
      ) {
        possibly_changed(e.target)
      }
    },
    true,
  )
}

// Whether a control is being typed in: a text field or textarea that has the
// focus. It keeps what's typed until it loses the focus, and only then gives
// it to the state.
function typing(el: Element): boolean {
  return (
    el === document.activeElement &&
    ((el instanceof HTMLInputElement && !checkable(el)) ||
      el instanceof HTMLTextAreaElement)
  )
}

// Whether a control's name binds it to the state, and the state's value for
// that name.
function bound_value(state: State, name: string): [boolean, unknown] {
  if (name.startsWith('this.')) {
    return [true, get(state, name.slice(5))]
  } else if (name.startsWith('selected.')) {
    return [true, get(get(state, state['selected']), name.slice(9))]
  } else if (name === 'selected') {
    return [true, state['selected']]
  }
  return [false, undefined]
}

async function update_dom_state(state: State) {
  const elements = document.querySelectorAll<Control>('input, select, textarea')
  elements.forEach((el) => {
    if (drafted(el) || inClaimed(el)) {
      return
    }
    // Don't overwrite what's being typed. A state change from elsewhere, such
    // as sync applying a change the server announced, would wipe it out.
    if (typing(el)) {
      return
    }
    const [bound, value] = bound_value(state, el.name)
    if (bound) {
      show(el, value)
    }
  })
}

export { onstate, set_state, set_path, debug }
export type { State, OnStateChange }
