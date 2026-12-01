"""The smallest mumulib server: a dict whose index is one piece of HTML.

    make server                       # this one; SERVER=<name> for another

The dict is the site, and / serves its "index" entry as HTML. The entry is
Markup, meaning HTML you wrote. A plain string is text, served at .txt and
.json, and never as HTML, so a visitor's string can't become markup.

    /             Hello, world!       text/html

/ is the only URL: an index is reached at its slash, and the root has no
name of its own for data. files.py shows how extensions choose the type.

A published dict can be changed through its URLs: PUT writes an entry and
DELETE removes one. So this one is wrapped in GetOnly, which passes GET on
to the dict and refuses every other method.
"""

from mumulib import consumers, server, tags

app = server.consumers_app(consumers.GetOnly({"index": tags.Markup("Hello, world!")}))
