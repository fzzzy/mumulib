// Helpers for form controls, used by both the state and dialog modules.
// index.ts doesn't export them.

type Control = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement

// Show a value in a control:
// - A checkbox is checked if the value is truthy. If the value is a list,
//   it's checked if the checkbox's own value is in the list.
// - A radio button is checked if its own value equals the value. Its own
//   value doesn't change, because it's what the button stands for.
// - A multiple select chooses the options whose values are in the list.
// - Any other control shows the value as text.
function show(el: Control, value: unknown) {
  if (el instanceof HTMLInputElement && el.type === 'checkbox') {
    el.checked = Array.isArray(value)
      ? value.includes(el.value)
      : Boolean(value)
  } else if (el instanceof HTMLInputElement && el.type === 'radio') {
    el.checked = el.value === value
  } else if (el instanceof HTMLSelectElement && el.multiple) {
    for (const option of Array.from(el.options)) {
      option.selected = Array.isArray(value) && value.includes(option.value)
    }
  } else {
    // Show null or undefined as an empty field, not the text "undefined"
    const text = value === undefined || value === null ? '' : String(value)
    if (el.value !== text) {
      el.value = text
    }
  }
}

// Whether a control is a dialog draft: a selected.* control in a <dialog>.
// The dialog fills it when it opens and saves it when it's submitted. While
// the dialog is open, the state leaves the control alone.
function drafted(el: Control): boolean {
  return el.name.startsWith('selected.') && el.closest('dialog') !== null
}

// Whether an element is a checkbox or a radio button, whose value is whether
// it's checked.
function checkable(el: Element): el is HTMLInputElement {
  return (
    el instanceof HTMLInputElement &&
    (el.type === 'checkbox' || el.type === 'radio')
  )
}

// Read a control's value the way the state stores it:
// - A checkbox gives whether it's checked.
// - A radio button gives its value. It's only read while it's checked.
// - A multiple select gives the values of its chosen options.
// - Any other control gives its value.
function read(el: Control): string | boolean | string[] {
  if (el instanceof HTMLInputElement && el.type === 'checkbox') {
    return el.checked
  }
  if (el instanceof HTMLSelectElement && el.multiple) {
    return Array.from(el.selectedOptions, (option) => option.value)
  }
  return el.value
}

function isControl(el: unknown): el is Control {
  return (
    el instanceof HTMLInputElement ||
    el instanceof HTMLSelectElement ||
    el instanceof HTMLTextAreaElement
  )
}

// The arguments a form's method is called with: each control's value, by
// name. A name that ends in [] always gives a list, and the brackets are
// dropped. A multiple select with one choice still gives a list, and one with
// no choices gives an empty list. A name that appears twice also gives a
// list.
type FormArgs = { [key: string]: string | string[] }

function form_args(form: HTMLFormElement): FormArgs {
  const args: FormArgs = {}
  // Use FormData rather than the form's <input> elements, so that <textarea>,
  // <select> and form-associated custom elements are included.
  for (const [key, value] of new FormData(form)) {
    if (typeof value !== 'string') {
      continue
    }
    const listed = key.endsWith('[]')
    const name = listed ? key.slice(0, -2) : key
    const before = args[name]
    if (Array.isArray(before)) {
      before.push(value)
    } else if (before !== undefined) {
      args[name] = [before, value]
    } else {
      args[name] = listed ? [value] : value
    }
  }
  // A list with nothing sent, such as no boxes checked or no options chosen,
  // is an empty list, the same as the server's form.texts. A list whose
  // controls are all disabled is left out, because the form doesn't send it.
  for (const control of Array.from(form.elements)) {
    const key = control.getAttribute('name')
    if (key?.endsWith('[]') && !control.matches(':disabled')) {
      args[key.slice(0, -2)] ??= []
    }
  }
  return args
}

// Markup that an app draws. Mumu binds the this.* controls inside it, so the
// state module's own this.* binding skips them.
const claimed = new WeakSet<Node>()

function inClaimed(el: Node): boolean {
  for (let node: Node | null = el; node; node = node.parentNode) {
    if (claimed.has(node)) return true
  }
  return false
}

export {
  show,
  drafted,
  checkable,
  read,
  isControl,
  form_args,
  claimed,
  inClaimed,
}
export type { Control, FormArgs }
