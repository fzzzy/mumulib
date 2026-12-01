"""A site served from files: an open file and a directory.

    make server SERVER=files

The dict's index is a file object, as returned by open(), so / serves
index.html. Its "static" entry is a pathlib.Path to a directory, so
/static/style.css is the file static/style.css. The URL's extension is part
of the file name, and also sets the type it's served as. Nothing outside the
directory, and nothing hidden in it, can be reached. A directory lists its
contents: /static/ as links, and /static.json as {name: URL}.

Its "data" entry is a dict containing a dict, listed the same way. /data/
links to /data/motto.txt and /data/more/, whose own index links to its
parent, /data/, and to /data/more/list/. /data/page.html is Markup, so it's
served as HTML and linked as .html, while the strings are linked as .txt.
/data.json is all of it, as JSON.

The whole site is wrapped in GetOnly, so only GET is allowed.
"""

import pathlib

from mumulib import consumers, server, tags

SITE = pathlib.Path(__file__).parent / "files"

app = server.consumers_app(
    consumers.GetOnly(
        {
            # Read again from its path on every request, so you can edit it
            # while the server runs
            "index": open(SITE / "index.html", "rb"),
            "static": SITE / "static",
            # Plain nested data. Its slash lists it like a directory, each
            # dict has its own index, and each string or number is its text.
            "data": {
                "motto": "Served from files, and from a dict",
                "answer": 42,
                # HTML written by the program, served only at .html. A plain
                # string is always text, never markup.
                "page": tags.Markup("<h1>A page</h1><p>Markup, in a dict.</p>"),
                "more": {"deeper": "Down a level", "list": ["one", "two"]},
            },
        }
    )
)
