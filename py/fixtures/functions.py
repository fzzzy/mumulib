"""A function in the tree, called for each request that ends at it.

    make server SERVER=functions

A function published in the tree is its own producer. When a URL ends at
it, it's called as f(state), where state holds the request: "method",
"url", "extension", "content_type", and "parsed_body" if there's a body.
Any kind of function works. What an async generator or generator yields is
the response. What a coroutine or plain function returns is produced as if
it had been published there, in the type the URL names: a string as text,
and a dict as JSON.

    GET  /greet.txt                     Hello, world!
    GET  /greet.json                    {"greeting": "Hello, world!"}
    POST /greet.json  {"name": "Ada"}   {"greeting": "Hello, Ada!"}
    POST /greet.html  name=Ada          <p>Hello, Ada!</p>  (the form at /)

A function is a leaf: nothing is below it, and it has no slash. Its
parent would handle a PUT or DELETE at its name, replacing or removing the
function. So the dict here is a MappingProxyType, a read-only view of a
dict, which refuses both with 405 and passes GET and POST to the function.
"""

import collections.abc
import html
import json
import types
import typing

from mumulib import mumutypes, server, tags

INDEX = tags.Markup("""<!doctype html>
<title>Functions</title>
<form method="post" action="/greet.html">
  <label>Name <input name="name" value="Ada" /></label>
  <button>Greet</button>
</form>
""")


async def greet(state: mumutypes.State) -> collections.abc.AsyncIterator[str]:
    # A JSON object or a form: either way, a dict of the fields sent
    body = state.get("parsed_body")
    fields = typing.cast(dict[str, typing.Any], body) if isinstance(body, dict) else {}
    name = str(fields.get("name", "world"))
    greeting = f"Hello, {name}!"
    if state["extension"] == "json":
        yield json.dumps({"greeting": greeting})
    elif state["extension"] == "html":
        # The name comes from the visitor, so escape it, like anything they
        # send
        yield f"<p>{html.escape(greeting)}</p>"
    else:
        yield greeting


app = server.consumers_app(types.MappingProxyType({"index": INDEX, "greet": greet}))
