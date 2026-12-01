"""Live elements: parts of a server-built page that update themselves.

    make server SERVER=live

A function here builds the page each time it's requested. With changes
set, consumers_app announces the URL of whatever each write changed, and
serves live.js, which tags.page(..., live=True) links to. An element with
an id and data-live watches one URL. When that URL is announced, live.js
fetches the page again and replaces the old element with the new one that
has the same id. Nothing else on the page changes.

    GET    /                              the page
    GET    /counters/apples.json          {"count": 0}
    PUT    /counters/apples/count.json    4: announced as /counters/apples
    PUT    /title.json                    "Fruit": announced as /
    GET    /mumulib/changes.sse           each URL, as it is announced
    GET    /mumulib/live.js               the script that follows them

Each counter is a Persist, which knows its own URL, so a write anywhere in
it announces that URL. The counter's row watches it, with
data-live="/counters/apples", and it's the only thing replaced. The title is
a plain entry in the root, with nothing above it that knows its URL, so a
write to it announces /. The heading has data-live with no value, which
watches the page's own URL, and the page is at /.

The page reads each counter the way any client would, with a GET of its
URL, sent to the app directly rather than over a socket. Reaching a Persist
is what loads its file, so the page never shows a counter's starting value
before its file has been read, for example after a restart when no request
has reached it yet. The title belongs to the root, isn't saved to a file,
and is read as is.

The page's own script only sends PUTs: a button sends its next count, and
the form sends its title. The page then waits to hear about the change,
like every other open page. The form is outside every live element, so
text you're typing in it is never replaced.

The counters are kept in var/data/counters/. Delete it to start again.
"""

import json
from typing import Any

from mumulib import mumutypes, persist, server, tags

every = tags.every

SCRIPT = tags.Markup("""
// A button PUTs its value, and the form PUTs the title. Neither changes the
// page: live.js updates it when the change is announced.
const put = (url, value) =>
  fetch(url, {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(value),
  });
document.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-url]");
  if (button) put(button.dataset.url, Number(button.dataset.value));
});
document.addEventListener("submit", (event) => {
  event.preventDefault();
  put("/title.json", new FormData(event.target).get("title"));
});
""")


async def get(path: str) -> Any:
    """Return the JSON response to a GET of path, sent to the app itself."""
    sent: list[mumutypes.Message] = []

    async def receive() -> mumutypes.Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: mumutypes.Message) -> None:
        sent.append(message)

    scope: mumutypes.Scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": [],
    }
    await app({**scope, "state": {}}, receive, send)
    return json.loads(b"".join(m.get("body", b"") for m in sent[1:]))


def row(name: str, count: int) -> tags.Stan:
    """Build one counter's row, which watches its own URL and has a button
    to add one."""
    return every.li(id=name, live=f"/counters/{name}")[
        name,
        ": ",
        every.output[str(count)],
        " ",
        every.button(
            **{"data-url": f"/counters/{name}/count.json", "data-value": count + 1}
        )["+1"],
    ]


async def page(state: mumutypes.State) -> tags.Stan:
    """Build the page from the current title and counters."""
    rows = [
        row(name, (await get(f"/counters/{name}.json"))["count"]) for name in counters
    ]
    return tags.page(
        root["title"],
        # data-live with no value watches the page's own URL, /
        every.h1(id="title", live=True)[root["title"]],
        every.ul[rows],
        every.form[
            every.label["Title ", every.input(name="title", value=root["title"])],
            every.button["Rename"],
        ],
        every.script[SCRIPT],
        live=True,
    )


counters = {
    name: persist.Persist({"count": 0}) for name in ("apples", "pears", "plums")
}

root: dict[str, Any] = {"index": page, "title": "Fruit", "counters": counters}

changes = server.EventSource()

app = server.consumers_app(root, changes=changes)
