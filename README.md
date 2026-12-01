# mumulib

mumulib is a small full-stack library for live web apps. The Python server
publishes plain Python objects at URLs, and announces every change. The
TypeScript library draws pages from that data, and redraws them as it
changes, in every browser that has the page open.

This README builds one small app, step by step: a greeting that anyone can
change, which updates live for everyone. The full documentation is in
[mumulib-docs](https://github.com/fzzzy/mumulib-docs).

## Before you begin

You need:

- [uv](https://docs.astral.sh/uv/) and Python 3.14 or later.
- Node.js and npm.

## Set up the project

1. Make a folder for the app, and go into it:

   ```sh
   mkdir greeting-app
   cd greeting-app
   ```

2. Install the Python package and an ASGI server to run it:

   ```sh
   uv init --bare
   uv add mumulib uvicorn
   ```

3. Install Vite, and mumulib's TypeScript package from the Python package.
   Vite builds the pages, and mumulib's Vite plugins compile its components:

   ```sh
   npm init -y
   npm install --save-dev --install-links vite "$(uv run python -m mumulib.npm)"
   ```

   The Python package includes the TypeScript package of the same version.
   `python -m mumulib.npm` prints where it is, and npm copies it into
   `node_modules`. Your code imports it as `mumulib`.

When you're done, the app has these files:

```text
greeting-app/
  server.py
  vite.config.mts
  pages/
    greeting/
      index.html
      main.ts
      greeting-editor.sfc.html
```

## Publish the data

Create `server.py`:

```python
from mumulib import persist, server, static

greeting = persist.Persist({"text": "Hello, world"})

root = {
    "index": static.Page("greeting/index.html"),
    "greeting": greeting,
}

app = server.consumers_app(root, changes=server.EventSource(), vite="build")
```

- `greeting` is a `Persist`: a plain dictionary that mumulib saves to a file,
  `var/data/greeting.json`.
- `root` is the whole site. Each key is a URL. `/` serves the page, and
  `/greeting` serves the greeting.
- `server.EventSource()` announces every change, so pages can update.

You can already read and change the greeting:

```sh
uv run uvicorn server:app --port 8000
```

In another terminal:

```sh
curl http://127.0.0.1:8000/greeting.json
curl -X PUT -H 'content-type: application/json' \
  -d '"Hi"' http://127.0.0.1:8000/greeting/text.json
```

The first command prints `{"text": "Hello, world"}`. The second changes the
text to `Hi`. Each key inside a published object has its own URL, so a
`PUT` to `/greeting/text.json` changes only the text.

## Write a component

A component is a single `.sfc.html` file: an HTML template and a class.
Create `pages/greeting/greeting-editor.sfc.html`:

```html
<template>
  <h1 data-slot="text">Hello, world</h1>
  <form>
    <input data-ref="field" aria-label="New greeting" />
    <button>Change</button>
  </form>
</template>

<script>
  import { Mumu } from 'mumulib'

  export default class GreetingEditor extends Mumu<{ text: string }> {
    static template = template
    static state = { text: '' }

    onSubmit(event: SubmitEvent): void {
      event.preventDefault()
      const field = this.refs.field as HTMLInputElement
      this.emit('change', { text: field.value })
      field.value = ''
    }
  }
</script>
```

- `data-slot="text"` shows the component's `text`.
- `data-ref="field"` makes the input available as `this.refs.field`.
- `onSubmit` runs when the form is submitted. Methods named `on` and an
  event name handle that event anywhere in the component.
- The component never changes the greeting itself. It asks its owner, with
  `this.emit('change', ...)`.

The component is a standard web component. `mumuElement` turns the class
into a custom element, and `main.ts` registers it with
`customElements.define`, in the next section. You don't have to use `Mumu`:
a page can use any custom element. `data-prop` sets the element's
properties, and `data-on` listens for its events.

## Write the page

The page is an app. Its `<body>` is the app's template. Create
`pages/greeting/index.html`:

```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <title>Greeting</title>
    <script type="module" src="/greeting/main.ts"></script>
  </head>
  <body>
    <greeting-editor data-prop="text=text" data-on="change=change">
    </greeting-editor>
  </body>
</html>
```

- `data-prop="text=text"` gives the component its `text` from the app's
  `text`.
- `data-on="change=change"` calls the app's `change` method when the
  component emits `change`.

Create `pages/greeting/main.ts`:

```typescript
import { App, mountApp, mumuElement, sync } from 'mumulib'
import GreetingEditor from './greeting-editor.sfc.html'

customElements.define('greeting-editor', mumuElement(GreetingEditor))

class Greeting extends App<{ greeting: { text: string } }> {
  static state = { greeting: { text: '' } }

  get text(): string {
    return this.state.greeting.text
  }

  async change(event: CustomEvent<{ text: string }>): Promise<void> {
    await fetch('/greeting/text.json', {
      method: 'PUT',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(event.detail.text),
    })
  }
}

mountApp(Greeting)
await sync.bind('greeting', '/greeting')
```

- `sync.bind('greeting', '/greeting')` fetches the greeting into the app's
  state. It fetches it again each time the server announces a change.
- `change` sends the new text to the server and does nothing else. The
  server automatically announces the URL of every successful `POST`, `PUT`,
  `PATCH`, or `DELETE` on its event source. `sync.bind` then `GET`s that URL
  again to update the page's state.
- The `text` getter gives the template the greeting's text.

## Configure Vite

Create `vite.config.mts`:

```typescript
import { defineConfig } from 'vite'
import { sfcPlugin } from 'mumulib/vite-plugin-sfc'
import {
  rootRelativePlugin,
  serverLibraryPlugin,
} from 'mumulib/vite-plugin-origin'

export default defineConfig({
  root: 'pages',
  base: '/mumulib-vite/',
  plugins: [sfcPlugin(), rootRelativePlugin(), serverLibraryPlugin()],
  server: { host: '127.0.0.1', port: 5757, strictPort: true },
  build: {
    outDir: '../build',
    emptyOutDir: true,
    rolldownOptions: { input: 'pages/greeting/index.html' },
  },
})
```

- `sfcPlugin()` compiles `.sfc.html` files.
- `serverLibraryPlugin()` leaves mumulib out of the build. The built page
  loads it from the Python server, which includes its own copy.

## Run the app in development

In development, Vite serves the page's code and reloads it as you edit.
All requests go through the Python server, which proxies the page and its
code to Vite.

1. Start Vite:

   ```sh
   npx vite
   ```

2. In another terminal, start the server in development mode:

   ```sh
   MUMULIB_DEVELOPMENT=1 uv run uvicorn server:app --port 8000
   ```

3. Open http://127.0.0.1:8000/ in two browser windows.

Type a new greeting in one window and click **Change**. Both windows show it.
A change made with `curl` shows in both windows too.

## Run the app in production

1. Build the pages into `build/`:

   ```sh
   npx vite build
   ```

2. Start the server:

   ```sh
   uv run uvicorn server:app --port 8000
   ```

Python now serves everything: the built page, its code, and the mumulib
library.

## Next steps

- [mumulib-docs](https://github.com/fzzzy/mumulib-docs) covers each part
  in detail: components, apps, binding, dialogs, and the Python server.
- The notes example, `py/fixtures/notes.py` and `ts/pages/notes/`, is a
  bigger app with presence, dragging, and conflict handling.
- This example is `py/fixtures/greeting.py` and `ts/pages/greeting/`, and
  its tests run with `make check`.
- To work on mumulib itself, see
  [development.md](https://github.com/fzzzy/mumulib-docs/blob/main/development.md).
