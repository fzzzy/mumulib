"""Resources: objects that define their own children and how they respond.

A Resource subclass declares its children as attributes named
child_<name>. A request that ends at a resource is handled by
render(request), which calls handle_<METHOD>(request). The default
handle_GET renders the template as HTML and the state as JSON. Every other
method is refused unless the subclass defines a handler for it. The state
is a dict passed to the constructor.

    class Profile(Resource):
        template = "<h1>Ada</h1>"
        child_name = "Ada"

    class Site(Resource):
        child_index = Markup("<h1>Home</h1>")
        child_profile = Profile()

    app = consumers_app(Site())      # /, /profile.html, /profile/name.txt

A resource isn't a container. It's addressed like a file, as
/profile.html or /profile.json, and render can respond to each type however
it likes. The request's "content_type" and "extension" say which type was
asked for. Its children are reached like anything else, and each can be
anything publishable, including another Resource.
"""

import inspect
import json
from collections.abc import AsyncIterator, Iterator
from typing import Any, NoReturn, cast

from mumulib.consumers import (
    Located,
    add_consumer,
    consume,
    plain,
    read_file,
    write_file,
)
from mumulib.mumutypes import Chunk, NotFoundResponse, Send, SpecialResponse, State
from mumulib.producers import (
    add_producer,
    can_produce,
    custom_serializer,
    produce,
)
from mumulib.tags import Markup, Stan, attr_slots
from mumulib.xml_producer import XmlOf

# The public API: the class to subclass, and the form helper.
__all__ = ["Resource", "Form"]

# The methods a Resource can handle. Each is refused unless the subclass
# defines a handler for it.
METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE")


class Form:
    """The fields a form posted, by name. Make one with
    Resource.form(request)."""

    def __init__(self, fields: dict[str, Any]) -> None:
        self.fields = fields

    def text(self, name: str) -> str:
        """Return one field, stripped of whitespace, or "" if it wasn't sent
        or isn't text."""
        value = self.fields.get(name, "")
        return value.strip() if isinstance(value, str) else ""

    def texts(self, name: str) -> list[str]:
        """Return every value sent under a name, as a <select multiple> or a
        group of checkboxes sends them, under name[] or name. Returns [] if
        none were sent."""
        value = self.fields.get(f"{name}[]", self.fields.get(name, []))
        values = cast(list[Any], value) if isinstance(value, list) else [value]
        return [v for v in values if isinstance(v, str)]


class Resource(Located):
    """A published object with its own children and request handlers.

    Every subclass is registered when it's defined, with the consumer and
    producer below. mumulib looks both up by exact type, so registering
    Resource alone wouldn't cover its subclasses. Resource itself is
    registered too.

    The state is a dict passed to the constructor, for example
    Resource({"name": "Ada"}). It's served read-only as the resource's
    JSON, at /<resource>.json, and only the handlers change it. It also
    fills a template's slots when there's no slot_ method for them. The
    request passed to a handler is a different thing, so it's always called
    request here, to keep the two apart.

    A resource is Located. url is where it's published, without an
    extension, for example /people/ada. It's set when the first request
    reaches the resource, and is None until then. This is different from
    the url slot, which is the current request's URL.

    A resource is also persistent. Its file, named after its URL in the
    app's data folder, holds its state as JSON. When the first request
    reaches it, an existing file is loaded into self.state, replacing the
    constructor's state. If there's no file, the constructor's state is kept
    in memory until the first save creates one. A handler that changes the
    state must save it with await self.save(). Nothing else saves it, and
    unsaved changes are lost when the process ends.
    """

    template: Any = ""

    def __init__(self, state: dict[str, Any] | None = None) -> None:
        self.state: dict[str, Any] = {} if state is None else state

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        _register(cls)

    async def load(self) -> None:
        """Load self.state from the file, if there is one. Otherwise keep the
        current state."""
        if self.file is None:
            return
        text = await read_file(self.file)
        if text is not None:
            self.state = json.loads(text)

    async def save(self) -> None:
        """Write the whole of self.state to the file, as its .json serves it.

        The write is atomic: the file holds either the old state or the new
        one, never a mix. A resource that no request has reached yet has no
        file, so saving it is an error.
        """
        if self.file is None:
            raise RuntimeError(
                f"{type(self).__name__} has no file to be saved in: a request "
                "has not reached it, or the app has no data directory"
            )
        plain(self.state, self.url or type(self).__name__)
        # Serialize on the event loop, so the file matches the state as it is
        # now, then write it in a thread
        text = json.dumps(self.state, default=custom_serializer)
        await write_file(self.file, text)

    async def get_child(self, segments: list[str], request: State, send: Send) -> Any:
        """Return the child_ attribute named by the next segment, or None.

        The prefix limits what can be reached to what was meant to be
        published. For example, /__class__.html looks up child___class__,
        which doesn't exist.
        """
        return getattr(self, f"child_{segments[0]}", None)

    def cached_for(self, segments: list[str], state: State) -> bool:
        """Return whether a response can be cached by the file.

        A GET of the .json or .xml, when Resource's own handle_GET serves the
        state, comes from the file and is cached by it. Anything computed, such as
        the page or a subclass's own JSON, isn't.
        """
        return (
            not segments
            and state.get("method") == "GET"
            and state.get("extension") in ("json", "xml")
            and type(self).handle_GET is Resource.handle_GET
        )

    async def render(self, request: State) -> Any:
        """Respond to a request that ends here, using the method's handler.

        The handler's return value is produced as if it had been published
        at that URL, in the URL's type: a string as is, or a dict as JSON at
        .json. A handler can be async or not; its result is awaited if it
        can be.
        """
        method = str(request.get("method", "GET")).upper()
        handler = getattr(self, f"handle_{method}", None)
        if handler is None:
            self.refuse()
        return await _settled(handler(request))

    async def handle_GET(self, request: State) -> Any:
        """Return the state as JSON or XML, or the template as HTML.

        A parsed template is filled from slot_ methods and the state. A
        string template is the resource's own markup, used as is. Any other
        type returns Not Found, because a page isn't text.
        """
        extension = request.get("extension", "html")
        if extension in ("json", "xml"):
            plain(self.state, self.url or type(self).__name__)
            # As XML, the root is named after the class:
            # <Character type="object">
            if extension == "xml":
                return XmlOf(self.state, type(self).__name__)
            return self.state
        if extension != "html":
            raise NotFoundResponse()
        if isinstance(self.template, Stan):
            return await self.fill(self.template, request)
        if isinstance(self.template, str):
            return Markup(self.template)
        return self.template

    async def fill(self, template: Stan, request: State) -> Stan:
        """Return a copy of template with its slots filled.

        Each slot is filled from this resource's slot_<name>, which is
        either a method called with the request, async or not, or a plain
        value. Without a slot_, the slot is filled from the state entry of
        the same name. A slot with neither keeps the template's content, and
        a slot given None is emptied. Slots inside a pattern belong to the
        pattern, and are filled when the pattern is copied, not here.

        Slot values are handled as in fill_slots: text is escaped when it's
        written out, a tree or list of trees is markup, and anything else
        becomes the HTML that its producer makes.
        """
        page = template.copy()
        for name in slot_names(page):
            filler = getattr(self, f"slot_{name}", _MISSING)
            if filler is not _MISSING:
                value = await _settled(filler(request) if callable(filler) else filler)
            elif name in self.state:
                value = self.state[name]
            else:
                continue
            _check_html(name, value)
            if value is None:
                page.clear_slots(name)
            else:
                page.fill_slots(name, value)
        return page

    def slot_url(self, request: State) -> str:
        """Fill the url slot with the current request's URL.

        A form with attr="action=url" posts back to its own page, which
        calls the resource's handle_POST. This isn't used if a subclass
        defines its own slot_url, or if nothing uses the url slot.
        """
        return str(request.get("url", ""))

    def form(self, request: State) -> Form:
        """Return the fields the request's form posted, or its JSON body if
        that's an object, by name. Empty if neither."""
        body = request.get("parsed_body")
        return Form(cast(dict[str, Any], body) if isinstance(body, dict) else {})

    def pattern(self, name: str, /, **slots: Any) -> Stan:
        """Return a copy of the template's pattern with the given data-pat
        name, with its slots filled, for example one item of a list."""
        if not isinstance(self.template, Stan):
            raise TypeError("only a parsed template has patterns")
        copy = self.template.clone_pat(name, **slots)
        if copy is None:
            raise ValueError(f"the template has no pattern {name!r}")
        return copy

    async def handle_POST(self, request: State) -> Any:
        self.refuse()

    async def handle_PUT(self, request: State) -> Any:
        self.refuse()

    async def handle_PATCH(self, request: State) -> Any:
        self.refuse()

    async def handle_DELETE(self, request: State) -> Any:
        self.refuse()

    def allowed(self) -> list[str]:
        """Return the methods this resource handles: GET, HEAD, and any it
        has handlers for. HEAD is handled as GET, so there's no
        handle_HEAD."""
        return [
            method
            for method in METHODS
            if method in ("GET", "HEAD")
            or getattr(type(self), f"handle_{method}")
            is not getattr(Resource, f"handle_{method}")
        ]

    def see_other(self, url: str) -> NoReturn:
        """Redirect with 303 See Other to url.

        Use it after a successful form post, so the browser loads url
        instead of staying on the post, which reloading would submit again.
        """
        raise SpecialResponse(
            {
                "type": "http.response.start",
                "status": 303,
                "headers": [(b"location", url.encode("utf-8"))],
            },
            b"",
        )

    def refuse(self) -> NoReturn:
        """Respond 405 Method Not Allowed, listing the allowed methods."""
        raise SpecialResponse(
            {
                "type": "http.response.start",
                "status": 405,
                "headers": [
                    (b"allow", ", ".join(self.allowed()).encode()),
                    (b"content-type", b"text/plain; charset=UTF-8"),
                ],
            },
            b"Method Not Allowed\n",
        )


async def consume_resource(
    parent: Resource, segments: list[str], request: State, send: Send
) -> Any:
    child = await parent.get_child(segments, request, send)
    if child is None:
        return None
    return await consume(child, segments[1:], request, send)


async def produce_resource(thing: Resource, request: State) -> AsyncIterator[Chunk]:
    async for chunk in produce(await thing.render(request), request):
        yield chunk


# Means "this resource has no slot_ with that name"
_MISSING = object()


async def _settled(value: Any) -> Any:
    """Return value, awaited if it's awaitable, since a handler or slot_
    can be async or not."""
    if inspect.isawaitable(value):
        return await value
    return value


def _check_html(name: str, value: Any) -> None:
    """Reject a slot value that has no HTML form, while the response can
    still report the error, before the page starts being written out."""
    values: list[Any] = cast(list[Any], value) if isinstance(value, list) else [value]
    for each in values:
        if each is None or isinstance(each, (str, int, float, Stan)):
            continue
        if isinstance(each, bool) or not can_produce(each, "text/html"):
            raise TypeError(f"slot {name!r}: a {type(each).__name__} has no HTML form")


def slot_names(node: Stan) -> list[str]:
    """Return the slots in a tree, both content and attribute slots, in
    document order and without duplicates. Slots inside a pattern are left
    out, because they belong to the pattern."""
    return list(dict.fromkeys(_slot_names(node)))


def _slot_names(node: Stan) -> Iterator[str]:
    for child in node.children:
        if not isinstance(child, Stan) or "data-pat" in child.attributes:
            continue
        slot = child.attributes.get("data-slot")
        if slot:
            yield slot
        for _, attrslot in attr_slots(child):
            yield attrslot
        yield from _slot_names(child)


def _register(cls: type[Resource]) -> None:
    add_consumer(cls, consume_resource, own_methods=True)
    add_producer(cls, produce_resource)


_register(Resource)
