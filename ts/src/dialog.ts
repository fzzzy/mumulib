/**
 * Dialog
 *
 * Opens dialogs that edit part of the state.
 *
 * Functions:
 * - do_dialog(dialog_name: string, path: string, render: (el: HTMLElement, state: object) => HTMLElement): void
 *   Opens a dialog, renders its content, and handles its forms. Submitting
 *   saves a form: the one named by the dialog's returnValue, or else the one
 *   submitted. Closing the dialog any other way, with Escape or a submit
 *   button whose value is "cancel", saves nothing.
 *
 *   Parameters:
 *   - dialog_name: The ID of the dialog element to open.
 *   - path: The path of the state object that the dialog renders.
 *   - render: A function that takes an HTMLElement and a state object, and returns an HTMLElement with the dialog's rendered content.
 *
 *   Return value:
 *   - void
 */

import { set, get } from 'object-path'
import morphdomModule from 'morphdom'
// morphdom is CommonJS, but its types say it has an ES default export, so
// to TypeScript under NodeNext the default import is its whole module. It is
// the function itself, both bundled and in Node.
const morphdom = morphdomModule as unknown as typeof morphdomModule.default
import { set_state } from './state.js'
import { tree as state } from './tree.js'
import { show, form_args } from './controls.js'
import type { Control, FormArgs } from './controls.js'
import { log } from './debugging.js'

// It can fill in the dialog in place and return it. It can also be async,
// because it's awaited.
type RenderFunc = (
  el: HTMLElement,
  state: object,
) => HTMLElement | Promise<HTMLElement>

async function do_dialog(
  dialog_name: string,
  path: string,
  render: RenderFunc,
) {
  set_state({ selected: path })
  const substate = get(state, path.substring(5))
  log('SUBSTATE', state, path, substate)

  const dialog = document.getElementById(dialog_name)
  if (dialog && dialog instanceof HTMLDialogElement) {
    const clone = await render(dialog, substate)
    log('cloned', dialog, clone)
    morphdom(dialog, clone)
    // The selected.* controls are a draft of the selected object. Fill them
    // from it now. They're only saved back by a submit without a method.
    for (const control of Array.from(
      dialog.querySelectorAll<Control>('input, select, textarea'),
    )) {
      if (control.name.startsWith('selected.')) {
        const name = control.name.slice(9)
        show(
          control,
          get(substate, name.endsWith('[]') ? name.slice(0, -2) : name),
        )
      }
    }
    // The form submitted this time. If none is, the dialog was cancelled.
    let submitted: HTMLFormElement | null = null
    for (const d of Array.from(dialog.querySelectorAll('form'))) {
      d.onsubmit = (event) => {
        event.preventDefault()
        submitted = d
        // Do what method="dialog" would do: the button's value becomes the
        // dialog's returnValue, so a Cancel button cancels.
        const button = event.submitter
        dialog.close(
          button instanceof HTMLButtonElement ||
            button instanceof HTMLInputElement
            ? button.value
            : '',
        )
      }
    }
    // A dialog keeps its returnValue from one showing to the next. Without
    // this reset, a Cancel last time would turn this time's Save into a
    // cancel too.
    dialog.returnValue = ''
    dialog.showModal()
    dialog.onclose = async () => {
      log('closing', dialog)
      const returnValue = dialog.returnValue
      // Escape closes the dialog without a submit, and so does calling close().
      if (submitted === null || returnValue === 'cancel') {
        set_state({ selected: undefined })
        return
      }
      // Compare the name as text rather than building a selector, so any
      // returnValue works as a name. Read the attribute, because a control
      // named "name" hides form.name but not the attribute.
      const named = Array.from(dialog.querySelectorAll('form')).find(
        (f) => f.getAttribute('name') === returnValue,
      )
      const form = (returnValue && named) || submitted
      const method = form.querySelector(
        'input[name="method"]',
      ) as HTMLInputElement
      if (method) {
        const args = form_args(form)
        log('calling method', method.value, args)
        const got = get(state, String(args['path']).substring(5))
        log('got', got)
        delete args['method']
        delete args['path']
        const result = got[method.value].call(got, args)
        if (result instanceof Promise) {
          await result
        }
      } else {
        // Read every control the same way a method gets them, including
        // checked radio buttons, selects and textareas. The exception is a
        // checkbox: it gives whether it's checked, as it does when bound to
        // the state. The form data would only give its value, and only when
        // it's checked.
        const values: { [name: string]: string | string[] | boolean } =
          form_args(form)
        for (const box of Array.from(
          form.querySelectorAll<HTMLInputElement>('input[type="checkbox"]'),
        )) {
          if (!box.name.endsWith('[]')) {
            values[box.name] = box.checked
          }
        }
        for (const [name, value] of Object.entries(values)) {
          if (name.startsWith('selected.')) {
            const fullname = `${state['selected']}.${name.substring(9)}`
            log('setting', fullname, value)
            set(state, fullname.substring(5), value)
          }
        }
      }
      set_state({ selected: undefined })
    }
  } else {
    console.error(`Dialog ${dialog_name} not found.`)
  }
}

export { do_dialog }
export type { RenderFunc, FormArgs }
