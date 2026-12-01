// The notes page: an App, whose template is the page's body, and a
// component for each note, note-row.sfc.html. mumulib's Python server,
// py/fixtures/notes.py, serves it as Vite built it.
//
// Two things are bound into the app's state with sync.bind, and fetched
// again whenever anyone's write to them is announced. One is the notes, a
// Persist at /notes, where each note has an ID, its text and its order. The
// other is who's here, the Presence at /presence. The app never changes
// either one itself. It sends a request, and its own change comes back like
// anyone else's.
//
//   PUT    /notes/<id>.json         Add a note.
//   PUT    /notes/<id>/text.json    Edit a note's text.
//   PUT    /notes/<id>/order.json   Move a note: set its order between its
//                                   new neighbors', touching no other note.
//   DELETE /notes/<id>.json         Remove a note, by dragging it to the trash.
//   PUT    /presence/<me>.json      Say this player is here, and where: when
//                                   the focus moves, and every thirty
//                                   seconds, with this tab's key.
//   DELETE /presence/<me>.json      Say this player is gone, when the tab
//                                   closes.
//
// You can focus a note, drag it with a mouse, finger, pen or Voice Control,
// because pointer events cover all of them, or use the keyboard. ↑ and ↓
// move the focus, ⌥↑ and ⌥↓ move the note, Enter edits the note and then
// saves it, Escape cancels, and Delete removes it. Each player is shown as
// a thin outline in their color on the note they're at, and is named in the
// key.
//
// If someone else changes a note while it's being edited here, that's a
// conflict. It's detected by comparing, not stored: the text the note had
// when editing began no longer matches the server's. The note's field is
// locked, shakes and buzzes, and the Mine and Theirs buttons choose which
// text to keep.
import { App, mountApp, mumuElement, sync } from 'mumulib'
import NoteRow from './note-row.sfc.html'
import { placed, sorted } from './order'
import { heraldic, randomId } from './names'
import './style.css'

// Define the page's component first, because the app sets its properties as
// it draws.
customElements.define('note-row', mumuElement(NoteRow))

type Note = { text: string; order: string }
type Player = {
  name: string
  color: string
  focus: string | null
  seen: number
}
// The note being edited, with its text and position when editing began.
type Editing = { note: string; baseline: string; order: string }

type State = {
  notes: Record<string, Note>
  presence: Record<string, Player>
  draft: string
  editing: Editing | null
}

type NoteElement = HTMLElement & { note: string }

const json = { 'content-type': 'application/json' }

// --- Who this tab is --------------------------------------------------------

// Kept for the tab's lifetime, so reloading the tab keeps the same player.
type Me = { id: string; key: string; name: string; color: string }

function remembered(): Me {
  try {
    const kept = sessionStorage.getItem('notes-player')
    if (kept) return JSON.parse(kept) as Me
  } catch {
    // No storage, so there's a new player on each load.
  }
  return newPlayer()
}

function newPlayer(): Me {
  const made = { id: randomId(), key: randomId(24), ...heraldic() }
  try {
    sessionStorage.setItem('notes-player', JSON.stringify(made))
  } catch {
    // Keep it in memory only.
  }
  document.documentElement.style.setProperty('--me', made.color)
  return made
}

let me = remembered()
document.documentElement.style.setProperty('--me', me.color)

const playerUrl = () => `/presence/${me.id}.json`
const authorization = () => ({ authorization: `Bearer ${me.key}` })

/** The note focused here: its row, or something in it, has the focus. */
function focused(): string | null {
  const active = document.activeElement
  return active?.tagName === 'NOTE-ROW' ? (active as NoteElement).note : null
}

let heartbeatQueued = false
// Whether the page is closing. No heartbeats then: the blur as a page closes
// would queue one, and it could arrive after the page's goodbye and put the
// player back.
let leaving = false

/** Say where this player is, once per task however often it's called. */
function heartbeat(): void {
  if (heartbeatQueued || leaving) return
  heartbeatQueued = true
  queueMicrotask(async () => {
    heartbeatQueued = false
    if (leaving) return
    const body = JSON.stringify({
      name: me.name,
      color: me.color,
      focus: focused(),
    })
    const put = () =>
      fetch(playerUrl(), {
        method: 'PUT',
        headers: { ...json, ...authorization() },
        body,
      })
    // Another page has this ID, so this one becomes a new player.
    if ((await put()).status === 403) {
      me = newPlayer()
      await put()
    }
  })
}

setInterval(heartbeat, 30_000)
// Say goodbye when the tab closes, with a request that outlives the page.
addEventListener('pagehide', () => {
  leaving = true
  void fetch(playerUrl(), {
    method: 'DELETE',
    headers: authorization(),
    keepalive: true,
  })
})
// Come back if the browser kept the page and shows it again.
addEventListener('pageshow', (event) => {
  leaving = false
  if (event.persisted) heartbeat()
})

// --- Writes -----------------------------------------------------------------

async function put(url: string, value: unknown): Promise<void> {
  await fetch(url, {
    method: 'PUT',
    headers: json,
    body: JSON.stringify(value),
  })
}

async function remove(id: string): Promise<void> {
  await fetch(`/notes/${id}.json`, { method: 'DELETE' })
}

/** Move a note to position index among the others. */
async function move(
  notes: Record<string, Note>,
  id: string,
  index: number,
): Promise<void> {
  const ids = sorted(notes)
  const others = ids.filter((other) => other !== id)
  if (ids.indexOf(id) === index || !(id in notes)) return
  const low = index > 0 ? notes[others[index - 1]!]!.order : null
  const high = index < others.length ? notes[others[index]!]!.order : null
  // Two notes dropped into the same gap at once share an order, and are
  // sorted by ID. Nothing fits between them, so the note goes after both.
  const order =
    low !== null && high !== null && !(low < high)
      ? placed(low, null)
      : placed(low, high)
  await put(`/notes/${id}/order.json`, order)
}

let audio: AudioContext | undefined

/** Play a short, low buzz when something needs a decision. */
function buzz(): void {
  try {
    audio ??= new AudioContext()
    const now = audio.currentTime
    const tone = audio.createOscillator()
    const volume = audio.createGain()
    tone.type = 'sawtooth'
    tone.frequency.value = 90
    volume.gain.setValueAtTime(0.0001, now)
    volume.gain.exponentialRampToValueAtTime(0.25, now + 0.02)
    volume.gain.exponentialRampToValueAtTime(0.0001, now + 0.35)
    tone.connect(volume).connect(audio.destination)
    tone.start(now)
    tone.stop(now + 0.4)
  } catch {
    // No sound, but the shake still shows it.
  }
}

// --- Dragging ---------------------------------------------------------------

// The one part that changes the page directly. Where a dragged note is, as
// the pointer moves, is for the browser to draw, not the state.
type Drag = {
  row: NoteElement
  x: number
  y: number
  moved: boolean
  // Where it would land: an index among the other notes, or the trash.
  to: number | 'trash' | null
}

function inside(element: Element, event: PointerEvent): boolean {
  const box = element.getBoundingClientRect()
  return (
    event.clientX >= box.left &&
    event.clientX <= box.right &&
    event.clientY >= box.top &&
    event.clientY <= box.bottom
  )
}

/** The note an event happened in, and the element inside it where it began. */
function rowOf(event: Event): { row: NoteElement; inner: unknown } | null {
  const path = event.composedPath()
  const row = path.find(
    (el) => el instanceof HTMLElement && el.tagName === 'NOTE-ROW',
  )
  return row ? { row: row as NoteElement, inner: path[0] } : null
}

// --- The app ----------------------------------------------------------------

class Notes extends App<State> {
  static state: State = { notes: {}, presence: {}, draft: '', editing: null }

  #drag: Drag | null = null
  // The note that was focused when the trash was pressed, not dropped on.
  #lastNote: string | null = null
  // Conflicts already buzzed for, so each buzzes only once.
  #buzzed = new Set<string>()

  /** The notes in order, each with its status and who's at it. The note
   * being edited is included until the conflict is decided, even if it was
   * removed. */
  get rows() {
    const { notes, editing, presence } = this.state
    const ids = sorted(notes)
    if (editing && !(editing.note in notes)) {
      const at = ids.findIndex((id) => notes[id]!.order > editing.order)
      ids.splice(at === -1 ? ids.length : at, 0, editing.note)
    }
    // Who's at each note, except this player, whose focus already shows.
    const at = new Map<string, string[]>()
    for (const [id, player] of Object.entries(presence)) {
      if (id === me.id || player.focus === null) continue
      at.set(player.focus, [...(at.get(player.focus) ?? []), player.color])
    }
    return ids.map((id) => {
      const mine = editing?.note === id
      const now = notes[id]?.text ?? null
      const colors = at.get(id) ?? []
      return {
        key: id,
        text: now ?? editing!.baseline,
        editing: mine,
        clashed: mine && now !== editing!.baseline,
        outline: colors.length
          ? `box-shadow: ${colors.map((c, n) => `0 0 0 ${2 * (n + 1)}px ${c}`).join(', ')}`
          : '',
        here: colors.length ? `${colors.length} here` : '',
      }
    })
  }

  /** Who's here, sorted by name, with this player marked. */
  get players() {
    return Object.entries(this.state.presence)
      .sort(([, a], [, b]) => a.name.localeCompare(b.name))
      .map(([id, player]) => ({
        key: id,
        name: id === me.id ? `${player.name} (you)` : player.name,
        whose: id === me.id ? 'you' : '',
        swatch: `--color: ${player.color}`,
      }))
  }

  onRender(): void {
    // Buzz once for each new conflict.
    const clashed = new Set(
      this.rows.filter((r) => r.clashed).map((r) => r.key),
    )
    for (const id of clashed) if (!this.#buzzed.has(id)) buzz()
    this.#buzzed = clashed
  }

  // --- Methods the page calls through data-on

  add(event: SubmitEvent): void {
    event.preventDefault()
    const text = this.state.draft.trim()
    if (!text) return
    const last = sorted(this.state.notes).at(-1)
    const order = placed(
      last === undefined ? null : this.state.notes[last]!.order,
      null,
    )
    this.update({ draft: '' })
    void put(`/notes/${randomId()}.json`, { text, order })
  }

  save(event: CustomEvent<{ note: string; text: string }>): void {
    const editing = this.state.editing
    if (editing?.note !== event.detail.note) return
    this.update({ editing: null })
    const text = event.detail.text.trim()
    if (text && text !== editing.baseline)
      void put(`/notes/${editing.note}/text.json`, text)
  }

  cancel(): void {
    this.update({ editing: null })
  }

  resolve(
    event: CustomEvent<{ note: string; keep: 'mine' | 'theirs'; text: string }>,
  ): void {
    const editing = this.state.editing
    if (editing?.note !== event.detail.note) return
    this.update({ editing: null })
    if (event.detail.keep === 'theirs') return
    const text = event.detail.text.trim() || editing.baseline
    // They removed it, so keeping mine puts it back where it was.
    if (editing.note in this.state.notes)
      void put(`/notes/${editing.note}/text.json`, text)
    else void put(`/notes/${editing.note}.json`, { text, order: editing.order })
  }

  trashFocused(): void {
    if (this.#lastNote !== null) void remove(this.#lastNote)
    this.#lastNote = null
  }

  // --- The keyboard, on a note's row but not in its field

  onKeyDown(event: KeyboardEvent): void {
    const at = rowOf(event)
    if (
      !at ||
      !(at.inner instanceof HTMLElement) ||
      !at.inner.classList.contains('note')
    ) {
      return
    }
    const id = at.row.note
    const ids = sorted(this.state.notes)
    const index = ids.indexOf(id)
    const step =
      event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0
    if (step && event.altKey) {
      event.preventDefault()
      if (index + step >= 0 && index + step < ids.length) {
        void move(this.state.notes, id, index + step)
      }
    } else if (step) {
      event.preventDefault()
      this.#row(ids[index + step])?.focus()
    } else if (event.key === 'Enter') {
      event.preventDefault()
      this.#edit(id)
    } else if (event.key === 'Delete' || event.key === 'Backspace') {
      event.preventDefault()
      this.#row(ids[index + 1] ?? ids[index - 1])?.focus()
      void remove(id)
    }
  }

  onDblClick(event: MouseEvent): void {
    const at = rowOf(event)
    if (at && !this.state.editing) this.#edit(at.row.note)
  }

  // --- Telling everyone where this player is

  onFocusIn(): void {
    heartbeat()
  }

  onFocusOut(event: FocusEvent): void {
    // Tabbing from a note to the trash makes that note the trash's target.
    if (event.relatedTarget === this.refs.trash) this.#lastNote = focused()
    setTimeout(heartbeat)
  }

  // --- Dragging

  onPointerDown(event: PointerEvent): void {
    if (event.target === this.refs.trash) {
      // Record the note now, before the press moves the focus away from it.
      this.#lastNote = focused()
      return
    }
    const at = rowOf(event)
    if (event.button !== 0 || this.state.editing || !at) return
    // A drag or a tap, not a text selection or a touch screen scroll.
    event.preventDefault()
    this.#drag = {
      row: at.row,
      x: event.clientX,
      y: event.clientY,
      moved: false,
      to: null,
    }
  }

  onPointerMove(event: PointerEvent): void {
    const drag = this.#drag
    if (!drag) return
    const dx = event.clientX - drag.x
    const dy = event.clientY - drag.y
    if (!drag.moved && Math.hypot(dx, dy) < 4) return
    drag.moved = true
    drag.row.classList.add('dragging')
    drag.row.style.transform = `translate(${dx}px, ${dy}px)`
    const trash = this.refs.trash!
    const others = this.#rows().filter((row) => row !== drag.row)
    for (const other of others)
      other.classList.remove('drop-before', 'drop-after')
    if (inside(trash, event)) {
      drag.to = 'trash'
      trash.classList.add('over')
      return
    }
    trash.classList.remove('over')
    // The first other note whose middle is below the pointer.
    const index = others.findIndex((other) => {
      const box = other.getBoundingClientRect()
      return event.clientY < box.top + box.height / 2
    })
    drag.to = index === -1 ? others.length : index
    if (index === -1) others.at(-1)?.classList.add('drop-after')
    else others[index]!.classList.add('drop-before')
  }

  onPointerUp(): void {
    const ended = this.#endDrag()
    if (!ended) return
    // Not moved, so it's a tap or click, which focuses the note.
    if (!ended.moved) ended.row.focus()
    else if (ended.to === 'trash') void remove(ended.row.note)
    else if (ended.to !== null)
      void move(this.state.notes, ended.row.note, ended.to)
  }

  onPointerCancel(): void {
    this.#endDrag()
  }

  #endDrag(): Drag | null {
    const ended = this.#drag
    this.#drag = null
    if (!ended) return null
    ended.row.classList.remove('dragging')
    ended.row.style.transform = ''
    this.refs.trash!.classList.remove('over')
    for (const row of this.#rows())
      row.classList.remove('drop-before', 'drop-after')
    return ended
  }

  // --- The page's own elements

  #rows(): NoteElement[] {
    return [...this.refs.list!.querySelectorAll<NoteElement>('note-row')]
  }

  #row(id: string | undefined): NoteElement | undefined {
    return this.#rows().find((row) => row.note === id)
  }

  #edit(id: string): void {
    const note = this.state.notes[id]
    if (!note || this.state.editing) return
    this.update({
      editing: { note: id, baseline: note.text, order: note.order },
    })
  }
}

mountApp(Notes)
await sync.bind('notes', '/notes')
await sync.bind('presence', '/presence')
document.body.dataset.loaded = 'true'
heartbeat()
