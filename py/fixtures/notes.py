"""Notes: a Vite page served by Python, and the data it reads and writes.

    make run SERVER=notes          then http://127.0.0.1:5758/
    make production SERVER=notes   the same, built, without Vite running

The page is ts/pages/notes/, a Vite entry. Page("notes/index.html") serves
its HTML exactly as Vite produced it. Python doesn't fill it in: beyond the
HTML, the page is TypeScript, and it requests the data it shows. Only two
plain objects are published: the notes, a dict saved to a file, and who is
here, a dict kept only in memory.

    GET    /                         the page
    GET    /notes.json               the notes, a Persist, as its file is
    PUT    /notes/k3f9.json          {"text": "Milk", "order": "a1"}: adds a
                                     note and saves the file
    PUT    /notes/k3f9/order.json    "a0V": moves it and saves
    PUT    /notes/k3f9/text.json     "Oat milk": edits it and saves
    DELETE /notes/k3f9.json          removes it and saves
    GET    /presence.json            who is here, by player id
    PUT    /presence/p7.json         {"name": ..., "color": ..., "focus":
                                     "k3f9"}, with Authorization: Bearer
                                     <key>: marks the player as here now
    DELETE /presence/p7.json         with the same key: the page closed
    GET    /mumulib/changes.sse      /notes or /presence, after each write
                                     to them

Each note has an id that the page creates, and it never changes. A note's
position is its order, a string, and notes are shown sorted by order and
then by id. Moving a note writes only its order, a string between its new
neighbors' orders, so a write never touches another note, and two people's
writes can only conflict over a single note.

The notes need no code: whatever is written is kept. Presence does need
code. The server must record when it last saw each player, by its own
clock rather than each page's, and forget a player it hasn't seen for a
minute. So presence is a Resource: Presence keeps a plain dict of who is
here as its state, and a Player below it for each id applies the server's
rules and stores the result in that dict. A page makes a key for its player
and sends it with every write, and only writes with the key the player was
first created with are accepted. Anyone can see who is here, but no page
can move or remove another page's player. Neither is ever saved, so who is
here isn't kept across a restart. Each page sends its player when its focus
moves and every thirty seconds, and deletes it when the page closes.

The page binds both objects with mumulib's sync.bind. It fetches each into
its state, and fetches it again whenever it's announced, so every open page
shows everyone's notes and everyone who is here. A write is only a request:
the page doesn't change its own copy, and shows its own write when it's
announced, like anyone else's.

make run sets MUMULIB_DEVELOPMENT=1 and starts the pages' Vite dev server
on 5757. The page is then requested from Vite, and the URLs Vite writes in
it point to Vite, so the browser loads the TypeScript from Vite and reloads
as it changes. make production builds the pages into ts/build/pages, and
Python serves them, along with everything else Vite built, under
/mumulib-vite/.

The notes are kept in var/data/notes.json. Delete it to start again.
"""

import pathlib
import time
from typing import Any

from mumulib import mumutypes, persist, server, static
from mumulib.resource import Resource

# The folder that Vite builds the pages into: ts/build/pages
PAGES = pathlib.Path(__file__).resolve().parents[2] / "ts" / "build" / "pages"

notes = persist.Persist(
    {
        "first": {"text": "Write the Vite example", "order": "a"},
        "second": {"text": "Run it built, in production", "order": "b"},
    }
)

# How long a player counts as here after it was last seen
STALE_MS = 60_000


class Presence(Resource):
    """Who is here: each player by id, as its page last sent it, and when
    the server last heard from it.

    Its state is a plain dict of the players, which GET /presence.json
    returns using Resource's default handler. Each player's key is kept
    separately and never shown.
    """

    def __init__(self) -> None:
        super().__init__()
        self.keys: dict[str, str] = {}

    async def get_child(
        self, segments: list[str], request: dict[str, Any], send: Any
    ) -> Player:
        # /presence/p7.json is player p7, whether or not it's here yet
        return Player(self, segments[0])

    def forget_quiet(self, now: int) -> None:
        """Forget players that haven't been seen for a minute."""
        for player, entry in list(self.state.items()):
            if now - entry["seen"] >= STALE_MS:
                del self.state[player]
                del self.keys[player]


class Player(Resource):
    """One player, which can only be written with the key from its first
    PUT, sent as Authorization: Bearer <key> on every later PUT and
    DELETE."""

    def __init__(self, presence: Presence, player: str) -> None:
        super().__init__(presence.state.get(player, {}))
        self.presence, self.player = presence, player

    def check_key(self, request: dict[str, Any]) -> None:
        """Refuse a request without this player's key, once it has one. The
        first key sent becomes the player's key from then on."""
        auth = request["headers"].get("authorization", "")
        key = auth.removeprefix("Bearer ") if auth.startswith("Bearer ") else ""
        if not key:
            raise mumutypes.HTTPResponse(401, "Send Authorization: Bearer <key>\n")
        if self.presence.keys.setdefault(self.player, key) != key:
            raise mumutypes.HTTPResponse(403, "That is another page's player.\n")

    async def handle_PUT(self, request: dict[str, Any]) -> dict[str, Any]:
        now = int(time.time() * 1000)
        # Forget quiet players first, so their keys become free again
        self.presence.forget_quiet(now)
        form = self.form(request)
        name, color = form.text("name"), form.text("color")
        if not name or not color:
            raise mumutypes.HTTPResponse(400, "A player needs a name and a color.\n")
        self.check_key(request)
        focus = form.fields.get("focus")
        self.state = {
            "name": name[:60],
            "color": color[:32],
            "focus": focus if isinstance(focus, str) else None,
            # Use the server's clock, not the page's
            "seen": now,
        }
        self.presence.state[self.player] = self.state
        return self.state

    async def handle_DELETE(self, request: dict[str, Any]) -> None:
        if self.player not in self.presence.state:
            raise mumutypes.HTTPResponse(404, "No such player.\n")
        self.check_key(request)
        del self.presence.state[self.player]
        del self.presence.keys[self.player]
        raise mumutypes.HTTPResponse(204, "")


presence = Presence()

app_root = {
    "index": static.Page("notes/index.html"),
    "notes": notes,
    "presence": presence,
}

# Every change is announced on this stream. The page binds the notes and the
# presence, and fetches each again when anyone's write to it is announced.
changes = server.EventSource()

app = server.consumers_app(app_root, changes=changes, vite=PAGES)
