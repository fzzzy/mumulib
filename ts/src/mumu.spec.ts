import { test, expect } from './coverage.fixture'

test.describe('Mumulib Mumu components', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('fixtures/use_mumu/')
  })

  test('a component renders its state, and asks for changes', async ({
    page,
  }) => {
    const button = page.locator('my-opener button')
    const panel = page.locator('my-opener .panel')
    await expect(button).toHaveText('Open')
    await expect(panel).toBeHidden()

    await button.click()
    await expect(button).toHaveText('Close')
    await expect(button).toHaveClass('open')
    await expect(panel).toBeVisible()

    await button.click()
    await expect(button).toHaveText('Open')
    await expect(panel).toBeHidden()
  })

  test('a component hands state to the components inside it', async ({
    page,
  }) => {
    await expect(page.locator('my-lights .main .light')).toHaveText('○')
    await expect(
      page.locator('my-lights [data-pat="foreach"] .light'),
    ).toHaveText(['●', '○', '●'])
    await page.locator('my-opener button').click()
    await expect(page.locator('my-lights .main .light')).toHaveText('●')
  })

  test('a method named for an event, in any case, handles it', async ({
    page,
  }) => {
    const heard = await page.evaluate(() => {
      type Api = typeof import('./index')
      const { Mumu, mumuElement } = (window as unknown as { mumu: Api }).mumu
      const template = document.createElement('template')
      template.innerHTML = '<input />'
      const heard: string[] = []
      customElements.define(
        'my-hearing',
        mumuElement(
          class Hearing extends Mumu<object> {
            static template = template
            onFocus(): void {
              heard.push('focus')
            }
            onKeydown(event: KeyboardEvent): void {
              heard.push(`keydown ${event.key}`)
            }
            onPointerCancel(): void {
              heard.push('pointercancel')
            }
          },
        ),
      )
      const el = document.createElement('my-hearing')
      document.body.append(el)
      const input = el.shadowRoot!.querySelector('input')!
      input.focus()
      input.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'a', bubbles: true }),
      )
      input.dispatchEvent(new PointerEvent('pointercancel', { bubbles: true }))
      return heard
    })
    expect(heard).toEqual(['focus', 'keydown a', 'pointercancel'])
  })

  test('a view draws a component into markup already in the page', async ({
    page,
  }) => {
    const seen = await page.evaluate(async () => {
      const settle = () => new Promise((r) => setTimeout(r, 50))
      type Api = typeof import('./index')
      const { Mumu, mumuView } = (window as unknown as { mumu: Api }).mumu
      const root = document.createElement('div')
      root.innerHTML =
        '<p data-slot="label">sample</p>' +
        '<ul data-slot="rows"><li data-pat="foreach" data-slot="text">row</li></ul>' +
        '<button data-attr="disabled=done">Go</button>'
      document.body.append(root)
      let renders = 0
      class Counter extends Mumu<{ count: number }> {
        static state = { count: 0 }
        get label(): string {
          renders++
          return `Count ${this.state.count}`
        }
        get rows(): { text: string }[] {
          return Array.from({ length: this.state.count }, (_, i) => ({
            text: `row ${i}`,
          }))
        }
        get done(): boolean {
          return this.state.count >= 2
        }
        onClick(): void {
          this.emit('go', this.state.count)
        }
      }
      const asked: unknown[] = []
      root.addEventListener('go', (e) => asked.push((e as CustomEvent).detail))
      const view = mumuView<{ count: number }>(Counter, root)
      await settle()
      const first = root.querySelector('p')!.textContent
      root.querySelector('button')!.click()
      view.set({ count: 2 })
      const once = renders
      view.set({ count: 2 })
      await settle()
      return {
        first,
        label: root.querySelector('p')!.textContent,
        rows: [...root.querySelectorAll('li')].map((li) => li.textContent),
        disabled: root.querySelector('button')!.disabled,
        sameRendersNothing: renders === once,
        asked,
      }
    })
    expect(seen).toEqual({
      first: 'Count 0',
      label: 'Count 2',
      rows: ['row 0', 'row 1'],
      disabled: true,
      sameRendersNothing: true,
      asked: [0],
    })
  })

  test('a row in a template is inert until it is copied in', async ({
    page,
  }) => {
    const seen = await page.evaluate(async () => {
      const settle = () => new Promise((r) => setTimeout(r, 50))
      type Api = typeof import('./index')
      const { Mumu, mumuView } = (window as unknown as { mumu: Api }).mumu
      const root = document.createElement('div')
      root.innerHTML =
        '<div data-slot="row"><template data-pat="foreach">' +
        '<my-light data-prop="connected=on"></my-light>' +
        '</template><p>Loading</p></div>' +
        '<my-light class="own" data-prop="connected=lit"></my-light>'
      document.body.append(root)
      const before = root.querySelectorAll('[data-slot] my-light').length
      class Lit extends Mumu<{ on: boolean[] }> {
        static state = { on: [true, false] }
        get row(): { on: boolean }[] {
          return this.state.on.map((on) => ({ on }))
        }
        get lit(): boolean {
          return false
        }
      }
      mumuView(Lit, root)
      await settle()
      const lights = [...root.querySelectorAll('[data-slot] my-light')]
      const own = root.querySelector('my-light.own')!
      return {
        before,
        own: own.shadowRoot!.querySelector('.light')!.textContent,
        faces: lights.map(
          (l) => l.shadowRoot!.querySelector('.light')!.textContent,
        ),
        left: root.querySelectorAll('template, p').length,
      }
    })
    expect(seen).toEqual({
      before: 0,
      own: '○',
      faces: ['●', '○'],
      left: 0,
    })
  })

  test('rows are kept from one list to the next', async ({ page }) => {
    const kept = await page.evaluate(async () => {
      const settle = () => new Promise((r) => setTimeout(r, 50))
      type Props = HTMLElement & Record<string, unknown>
      const rows = (el: Element, sel: string) => [
        ...el.shadowRoot!.querySelectorAll(sel),
      ]

      const lines = document.createElement('my-lines') as Props
      document.body.append(lines)
      lines.lines = ['one', 'two']
      await settle()
      const [one, two] = rows(lines, '.line')
      lines.lines = ['one', 'two', 'three']
      await settle()
      const grown = rows(lines, '.line')
      const grownTexts = grown.map((r) => r.textContent!.trim())
      lines.lines = ['one', 'TWO', 'three']
      await settle()
      const changed = rows(lines, '.line')

      const chat = document.createElement('my-messages') as Props
      document.body.append(chat)
      chat.messages = [
        { id: 1, text: 'a' },
        { id: 2, text: 'b' },
        { id: 3, text: 'c' },
      ]
      await settle()
      const [, b, c] = rows(chat, '.message')
      chat.messages = [
        { id: 2, text: 'b' },
        { id: 3, text: 'c' },
      ]
      await settle()
      const left = rows(chat, '.message')
      return {
        grownKept: grown[0] === one && grown[1] === two,
        grownTexts,
        changedSameRow: changed[1] === two,
        changedText: changed[1].textContent!.trim(),
        chatKept: left[0] === b && left[1] === c,
        chatTexts: left.map((r) => r.textContent!.trim()),
      }
    })
    expect(kept).toEqual({
      grownKept: true,
      grownTexts: ['one', 'two', 'three'],
      changedSameRow: true,
      changedText: 'TWO',
      chatKept: true,
      chatTexts: ['b', 'c'],
    })
  })

  test('a row moved keeps the focus it had', async ({ page }) => {
    const kept = await page.evaluate(async () => {
      const settle = () => new Promise((r) => setTimeout(r, 50))
      const chat = document.createElement('my-messages') as HTMLElement &
        Record<string, unknown>
      document.body.append(chat)
      chat.messages = [
        { id: 1, text: 'a' },
        { id: 2, text: 'b' },
        { id: 3, text: 'c' },
      ]
      await settle()
      const root = chat.shadowRoot!
      const c = root.querySelectorAll<HTMLElement>('.message')[2]
      c.tabIndex = -1
      c.focus()
      const before = root.activeElement === c
      chat.messages = [
        { id: 3, text: 'c' },
        { id: 1, text: 'a' },
        { id: 2, text: 'b' },
      ]
      await settle()
      return {
        before,
        moved: root.querySelectorAll('.message')[0] === c,
        focused: root.activeElement === c,
      }
    })
    expect(kept).toEqual({ before: true, moved: true, focused: true })
  })

  test('lifecycle hooks run on mount, render, update, move, unmount, and remount', async ({
    page,
  }) => {
    const log = await page.evaluate(async () => {
      const tick = () => Promise.resolve()
      type Api = typeof import('./index')
      const { Mumu, mumuElement, mumuView } = (
        window as unknown as { mumu: Api }
      ).mumu

      const events: string[] = []
      const tpl = document.createElement('template')
      tpl.innerHTML = '<span data-slot="count">0</span>'

      customElements.define(
        'my-life',
        mumuElement(
          class Life extends Mumu<{ count: number }> {
            static template = tpl
            static state = { count: 0 }

            onMount(): () => void {
              events.push(`mount:${this.state.count}`)
              return () => events.push(`cleanup:${this.state.count}`)
            }

            onRender(): void {
              events.push(`render:${this.state.count}`)
            }

            onUpdate(prev: Readonly<{ count: number }>): void {
              events.push(`update:${prev.count}->${this.state.count}`)
            }

            onUnmount(): void {
              events.push(`unmount:${this.state.count}`)
            }
          },
        ),
      )

      const a = document.createElement('div')
      const b = document.createElement('div')
      document.body.append(a, b)

      const el = document.createElement('my-life') as HTMLElement & {
        count: number
      }
      a.append(el)
      el.count = 1
      // Setting same value triggers neither render nor update
      el.count = 1

      // Moving synchronously between containers must not unmount/remount
      b.append(el)
      await tick()

      // Removing for real runs cleanup then onUnmount
      el.remove()
      await tick()

      // Reconnecting after a true unmount remounts cleanly
      a.append(el)
      await tick()
      el.count = 2
      el.remove()
      await tick()

      // Base Mumu default lifecycle bodies are callable and mumuView.unmount() works
      const viewEvents: string[] = []
      const viewRoot = document.createElement('div')
      viewRoot.innerHTML = '<p data-slot="n">0</p>'
      document.body.append(viewRoot)
      class Plain extends Mumu<{ n: number }> {
        static state = { n: 0 }
        onMount(): () => void {
          super.onMount()
          viewEvents.push('view:mount')
          return () => viewEvents.push('view:cleanup')
        }
        onRender(): void {
          super.onRender()
          viewEvents.push(`view:render:${this.state.n}`)
        }
        onUpdate(prev: Readonly<{ n: number }>): void {
          super.onUpdate(prev)
          viewEvents.push(`view:update:${prev.n}->${this.state.n}`)
        }
        onUnmount(): void {
          super.onUnmount()
          viewEvents.push('view:unmount')
        }
      }
      const view = mumuView<{ n: number }>(Plain, viewRoot)
      view.set({ n: 5 })
      view.unmount()
      // Second unmount is a no-op
      view.unmount()

      return { events, viewEvents }
    })

    expect(log.events).toEqual([
      'render:0',
      'mount:0',
      'render:1',
      'update:0->1',
      'render:1',
      'cleanup:1',
      'unmount:1',
      'render:1',
      'mount:1',
      'render:2',
      'update:1->2',
      'cleanup:2',
      'unmount:2',
    ])
    expect(log.viewEvents).toEqual([
      'view:render:0',
      'view:mount',
      'view:render:5',
      'view:update:0->5',
      'view:cleanup',
      'view:unmount',
    ])
  })

  test('a render writes only what changed', async ({ page }) => {
    const written = await page.evaluate(async () => {
      const settle = () => new Promise((r) => setTimeout(r, 50))
      const light = document.createElement('my-light') as HTMLElement &
        Record<string, unknown>
      document.body.append(light)
      light.connected = true
      await settle()
      const changes: string[] = []
      const watch = new MutationObserver((records) => {
        for (const r of records) {
          changes.push(r.type === 'attributes' ? r.attributeName! : r.type)
        }
      })
      watch.observe(light.shadowRoot!, {
        subtree: true,
        childList: true,
        characterData: true,
        attributes: true,
      })
      light.holder = 'wizard'
      await settle()
      watch.disconnect()
      return [...new Set(changes)]
    })
    expect(written).toEqual(['title'])
  })

  test('setting the same value renders nothing', async ({ page }) => {
    const renders = await page.evaluate(() => {
      const light = document.createElement('my-light') as HTMLElement &
        Record<string, unknown>
      document.body.append(light)
      let count = 0
      const delegate = light.delegate as object
      const face = Object.getOwnPropertyDescriptor(
        Object.getPrototypeOf(delegate),
        'face',
      )!.get!
      Object.defineProperty(delegate, 'face', {
        get() {
          count++
          return face.call(this)
        },
      })
      light.connected = true
      const once = count
      light.connected = true
      return [once, count]
    })
    expect(renders).toEqual([1, 1])
  })

  test('properties set together all show', async ({ page }) => {
    const shown = await page.evaluate(async () => {
      const room = document.createElement('my-room') as HTMLElement &
        Record<string, unknown>
      document.body.append(room)
      room.number = '1 1'
      room.person = { name: 'Coolio' }
      await new Promise((r) => setTimeout(r, 50))
      const div = room.shadowRoot!.querySelector('div')!
      return [div.className, div.textContent!.replace(/\s+/g, ' ').trim()]
    })
    expect(shown).toEqual(['room occupied', '101 Coolio'])
  })

  test('a component that is defined, or given a list, wrongly is refused', async ({
    page,
  }) => {
    const refused = await page.evaluate(() => {
      type Api = typeof import('./index')
      const { Mumu, mumuElement } = (window as unknown as { mumu: Api }).mumu
      const template = document.createElement('template')
      const error = (make: () => unknown) => {
        try {
          make()
          return ''
        } catch (e) {
          return (e as Error).message
        }
      }
      return [
        error(() =>
          mumuElement(
            class Setter extends Mumu<{ open: boolean }> {
              static template = template
              static state = { open: false }
              set open(_: boolean) {}
            },
          ),
        ),
        error(() =>
          mumuElement(
            class Titled extends Mumu<{ title: string }> {
              static template = template
              static state = { title: '' }
            },
          ),
        ),
        error(() => {
          const two = document.createElement('template')
          two.innerHTML =
            '<ul data-slot="rows"><li data-pat="foreach"></li><li data-pat="foreach"></li></ul>'
          mumuElement(
            class Two extends Mumu<{ rows: object[] }> {
              static template = two
              static state = { rows: [] }
            },
          )
        }),
        error(() => {
          const two = document.createElement('template')
          two.innerHTML =
            '<ul data-slot="rows"><template data-pat="foreach"><li></li><li></li></template></ul>'
          mumuElement(
            class TwoInOne extends Mumu<{ rows: object[] }> {
              static template = two
              static state = { rows: [] }
            },
          )
        }),
        error(() => {
          const none = document.createElement('template')
          none.innerHTML = '<ul data-slot="rows"></ul>'
          customElements.define(
            'my-rowless',
            mumuElement(
              class Rowless extends Mumu<{ rows: object[] }> {
                static template = none
                static state = { rows: [] }
              },
            ),
          )
          const el = document.createElement('my-rowless') as HTMLElement &
            Record<string, unknown>
          document.body.append(el)
          el.rows = [{ name: 'Ada' }]
        }),
        error(() =>
          mumuElement(
            class Typo extends Mumu<object> {
              static template = template
              onClik(): void {}
            },
          ),
        ),
        error(() => {
          if (mumuElement(HTMLElement) !== HTMLElement)
            throw new Error('changed')
        }),
      ]
    })
    expect(refused[0]).toContain('Setter defines a setter for open')
    expect(refused[1]).toContain('already a property of every element')
    expect(refused[2]).toContain(
      'Two\'s slot rows has 2 data-pat="foreach" rows',
    )
    expect(refused[3]).toContain(
      'TwoInOne\'s slot rows has a data-pat="foreach" template with 2 elements in it; a row is one',
    )
    expect(refused[4]).toContain(
      'Rowless\'s rows is a list of objects, but its slot has no data-pat="foreach" row',
    )
    expect(refused[5]).toContain(
      'Typo.onClik is named for no event: "clik" is not one an element has',
    )
    expect(refused[6]).toBe('')
  })
})
