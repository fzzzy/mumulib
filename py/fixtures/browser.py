"""The TypeScript library on a page served by Python, without a bundler or
npm.

    make dist, then make server SERVER=browser

Every app serves the library's browser build at /mumulib/browser/. It's a
set of ES modules that make dist copies into the Python package, and the
wheel ships them, so the client always matches the server's version. A
page imports it by URL, like any module, from its own script:

    GET    /                                  the page
    GET    /mumulib/browser/mumulib.mjs       App, mountApp, and the rest
    GET    /mumulib/browser/app.mjs           ...and the modules it imports

The page is the binding example: an App whose state is bound to the input
named this.name, with a getter that fills the greeting's slot.
"""

from mumulib import consumers, server, tags

PAGE = tags.Markup("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>No bundler</title>
<script type="module">
import { App, mountApp } from "/mumulib/browser/mumulib.mjs";

class Page extends App {
  static state = { name: "" };

  get greeting() {
    return this.state.name || "world";
  }
}

mountApp(Page);
</script>
</head>
<body>
<input name="this.name" placeholder="Your name" />
<p>Hello, <span data-slot="greeting">world</span></p>
</body>
</html>
""")

app = server.consumers_app(consumers.GetOnly({"index": PAGE}))
