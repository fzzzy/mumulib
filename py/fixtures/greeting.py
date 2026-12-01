"""A greeting that anyone can change. Every open page shows changes live.

To run it in development, then open http://127.0.0.1:5758/:

    make run SERVER=greeting

To run it from a production build, without Vite:

    make production SERVER=greeting

The README walks through this example. If you change one, change the other.
"""

import pathlib

from mumulib import persist, server, static

# The folder that Vite builds the pages into: ts/build/pages
PAGES = pathlib.Path(__file__).resolve().parents[2] / "ts" / "build" / "pages"

greeting = persist.Persist({"text": "Hello, world"})

root = {
    "index": static.Page("greeting/index.html"),
    "greeting": greeting,
}

app = server.consumers_app(root, changes=server.EventSource(), vite=PAGES)
