/**
 * Patslot
 *
 * Fills HTML templates: patterns to clone, and slots to fill.
 *
 * Types:
 * - Pattern: An HTMLElement, an array of patterns, a generator of patterns, a string, or a Promise of any of these.
 *
 * Functions:
 * - fill_body(slots: { [key: string]: Pattern }): void
 *   Fills the slots in the document body.
 *
 * - fill_slots(node: HTMLElement, slotname: string, pat: Pattern): void
 *   Fills the slots with the given name in node with a pattern.
 *
 * - append_to_slots(node: HTMLElement, slotname: string, pat: Pattern): void
 *   Appends a pattern to the slots with the given name in node.
 *
 * - clone_pat(patname: string, slots: { [key: string]: Pattern }): Promise<HTMLElement>
 *   Clones a pattern, fills its slots, and returns the clone.
 *
 * - template(url: string): Promise<Template>
 *   Returns the template at url: another page, whose patterns its clone_pat
 *   clones.
 */

import morphdomModule from 'morphdom'
// morphdom is CommonJS, but its types say it has an ES default export, so
// to TypeScript under NodeNext the default import is its whole module. It is
// the function itself, both bundled and in Node.
const morphdom = morphdomModule as unknown as typeof morphdomModule.default

const TEMPLATE = document.body.cloneNode(true) as HTMLElement

type SyncPattern =
  | HTMLElement
  // An array's elements can also be promises, like the ones clone_pat
  // returns. Each is awaited when the slot is filled.
  | (
      | HTMLElement
      | Promise<HTMLElement | string>
      | Generator<Pattern>
      | AsyncGenerator<Pattern>
      | string
    )[]
  | Generator<Pattern>
  | AsyncGenerator<Pattern>
  | string
  | number

type Pattern = Promise<SyncPattern> | SyncPattern

// What a pattern resolves to: elements and text.
type Part = Element | string

// Yield a pattern's parts in order, however deeply nested. Promises are
// awaited, and arrays and generators, sync or async, are expanded in place.
// The parts that filled a slot also count as a pattern.
async function* parts(pat: Pattern | Part | Part[]): AsyncGenerator<Part> {
  pat = await pat
  if (pat instanceof Element) {
    yield pat
  } else if (
    pat instanceof Array ||
    (typeof pat === 'object' && 'next' in pat && 'throw' in pat)
  ) {
    for await (const p of pat) {
      yield* parts(p)
    }
  } else {
    yield pat.toString()
  }
}

// The elements under node whose attribute equals value. It compares text
// rather than building a selector, so any name is matched exactly as written.
function having(node: Element, attribute: string, value: string): Element[] {
  return Array.from(node.querySelectorAll(`[${attribute}]`)).filter(
    (el) => el.getAttribute(attribute) === value,
  )
}

// Parse an element's data-attr into attribute slots: "id=row_id,title=hint"
// gives [["id", "row_id"], ["title", "hint"]]. This is the only parser for
// data-attr in TypeScript, as tags.attr_slots is in Python. A pair without
// both a name and a slot is skipped, and only the first = splits a pair.
function attr_slots(el: Element): [string, string][] {
  const slots: [string, string][] = []
  for (const pair of (el.getAttribute('data-attr') || '').split(',')) {
    const eq = pair.indexOf('=')
    const name = pair.slice(0, eq)
    const slot = pair.slice(eq + 1)
    if (eq !== -1 && name && slot) {
      slots.push([name, slot])
    }
  }
  return slots
}

// The elements a fill of node reaches, node first: the elements that match.
// It doesn't look inside a pattern, whether that's its prototype in the page
// or a clone already filled into a slot, because a pattern's slots and
// attributes are its own. With stop, it doesn't look inside a match either,
// because the match's content is being replaced.
function reach(
  node: Element,
  matches: (el: Element) => boolean,
  stop: boolean,
): Element[] {
  const found: Element[] = []
  const visit = (el: Element) => {
    const matched = matches(el)
    if (matched) {
      found.push(el)
    }
    if (matched && stop) {
      return
    }
    if (el !== node && el.hasAttribute('data-pat')) {
      return
    }
    for (const child of Array.from(el.children)) {
      visit(child)
    }
  }
  visit(node)
  return found
}

class Template {
  url: string

  constructor(url: string) {
    this.url = url
  }

  async clone_pat(
    patname: string,
    slots: { [key: string]: Pattern },
  ): Promise<HTMLElement> {
    let template
    if (this.url === '') {
      template = TEMPLATE
    } else {
      const response = await fetch(this.url)
      const text = await response.text()
      const parser = new DOMParser()
      const doc = parser.parseFromString(text, 'text/html')
      template = doc.body
    }

    const [pat] = having(template, 'data-pat', patname)
    if (!pat) {
      throw new Error(`No pat named ${patname}`)
    }
    const clone = pat.cloneNode(true) as HTMLElement
    for (const [slotname, pat2] of Object.entries(slots)) {
      await fill_slots(clone, slotname, pat2)
    }
    return clone
  }
}

/**
 * Return the template at url, another page whose patterns can be cloned.
 * It returns a promise so that how the template is loaded can change later,
 * for example by fetching it before resolving, without changing callers. For
 * now it resolves right away, and each clone_pat fetches the page.
 */
async function template(url: string): Promise<Template> {
  return new Template(url)
}

async function fill_body(slots: { [key: string]: Pattern }) {
  const clone = document.body.cloneNode(true) as HTMLElement
  for (const [slotname, pat2] of Object.entries(slots)) {
    await fill_slots(clone, slotname, pat2)
  }
  morphdom(document.body, clone)
}

async function fill(node: HTMLElement, slots: { [key: string]: Pattern }) {
  for (const [slotname, pat2] of Object.entries(slots)) {
    await fill_slots(node, slotname, pat2)
  }
}

async function fill_slots(node: HTMLElement, slotname: string, pat: Pattern) {
  await _fill_or_append_slots(node, slotname, pat, false)
}

async function append_to_slots(
  node: HTMLElement,
  slotname: string,
  pat: Pattern,
) {
  await _fill_or_append_slots(node, slotname, pat, true)
}

async function _fill_or_append_slots(
  node: HTMLElement,
  slotname: string,
  pat: Pattern,
  append: boolean,
) {
  // Read attributes rather than dataset, which domino, the DOM in Node,
  // doesn't have. A pattern's own data-slot is found, because a slot filled
  // with an element gives it the slot's name, but nothing inside it is.
  const slots = reach(
    node,
    (el) => el.getAttribute('data-slot') === slotname,
    true,
  )
  const calculated_slot: Part[] = []
  if (pat instanceof Promise) {
    pat = await pat
  }
  for (const slot of slots) {
    if (pat instanceof Element) {
      if (append) {
        slot.appendChild(pat.cloneNode(true) as Element)
      } else {
        pat.setAttribute('data-slot', slotname)
        slot.replaceWith(pat.cloneNode(true) as Element)
      }
    } else if (
      pat instanceof Array ||
      (typeof pat === 'object' && 'next' in pat && 'throw' in pat)
    ) {
      if (!append) {
        while (slot.firstChild) {
          slot.removeChild(slot.firstChild)
        }
      }
      if (calculated_slot.length !== 0) {
        for (const p of calculated_slot) {
          if (p instanceof Element) {
            slot.appendChild(p.cloneNode(true) as Element)
          } else {
            slot.appendChild(document.createTextNode(p))
          }
        }
      } else {
        for await (const p of parts(pat)) {
          calculated_slot.push(p)
          if (p instanceof Element) {
            slot.appendChild(p.cloneNode(true) as Element)
          } else {
            slot.appendChild(document.createTextNode(p))
          }
        }
      }
    } else {
      if (append) {
        slot.textContent += pat === undefined ? 'undefined' : pat.toString()
      } else {
        slot.textContent = pat === undefined ? 'undefined' : pat.toString()
      }
    }
  }
  // A pattern's data-attr belongs to the pattern. It's filled when the
  // pattern is cloned, not when the element it was put in is filled.
  const attrslots = reach(
    node,
    (el) =>
      Boolean(el.getAttribute('data-attr')) &&
      (el === node || !el.hasAttribute('data-pat')),
    false,
  )

  // Compute one value, once, for every attribute that uses this slot. An
  // iterator can only be read once, so if the slots already read it, the
  // attributes use what the slots got.
  let value: string | undefined
  for (const attrslot of attrslots) {
    for (const [attribute_name, attribute_slot] of attr_slots(attrslot)) {
      if (attribute_slot === slotname) {
        value ??= await attribute_value(
          calculated_slot.length !== 0 ? calculated_slot : pat,
        )
        attrslot.setAttribute(attribute_name, value)
      }
    }
  }
}

// Turn a pattern into an attribute value by joining its parts. It must not
// contain any elements.
async function attribute_value(pat: Pattern | Part[]): Promise<string> {
  let value = ''
  for await (const p of parts(pat)) {
    if (p instanceof Element) {
      throw new Error("Can't set attr to Element")
    }
    value += p
  }
  return value
}

async function clone_pat(
  patname: string,
  slots: { [key: string]: Pattern },
): Promise<HTMLElement> {
  const template = new Template('')
  return await template.clone_pat(patname, slots)
}

export { clone_pat, fill, fill_slots, fill_body, append_to_slots, template }
// Only the type is exported, not the class. Get a template from template().
export type { Pattern, Template }
