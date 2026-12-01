import asyncio
import html
from collections.abc import AsyncIterator
from html.parser import HTMLParser
from typing import IO, TYPE_CHECKING, Any, cast

from mumulib import mumutypes, producers
from mumulib.mumutypes import State

# The public API: building HTML, filling templates, and rendering them.
# Every tag is available as tags.every.<name>, and the groups sort them by
# kind. The element lists behind the groups are private to this module.
__all__ = [
    "Stan",
    "Template",
    "parse_template",
    "fill_slots",
    "clear_slots",
    "append_slots",
    "produce_html",
    "Markup",
    "page",
    "main_root",
    "document_metadata",
    "sectioning_root",
    "content_sectioning",
    "text_content",
    "inline_text_semantics",
    "image_and_multimedia",
    "embedded_content",
    "svg_and_mathml",
    "scripting",
    "demarcating_edits",
    "table_content",
    "forms",
    "interactive_elements",
    "web_components",
    "every",
]

# From MDN reference
VOID_ELEMENTS: list[str] = [
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "source",
    "track",
    "wbr",
]


VOID_ELEMENTS_SET: set[str] = set(VOID_ELEMENTS)


MAIN_ROOT: list[str] = ["html"]


DOCUMENT_METADATA: list[str] = ["base", "head", "link", "meta", "style", "title"]


SECTIONING_ROOT: list[str] = ["body"]


CONTENT_SECTIONING: list[str] = [
    "address",
    "article",
    "aside",
    "footer",
    "header",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "hgroup",
    "main",
    "nav",
    "section",
    "search",
]


TEXT_CONTENT: list[str] = [
    "blockquote",
    "dd",
    "div",
    "dl",
    "dt",
    "figcaption",
    "figure",
    "hr",
    "li",
    "menu",
    "ol",
    "p",
    "pre",
    "ul",
]


INLINE_TEXT_SEMANTICS: list[str] = [
    "a",
    "abbr",
    "b",
    "bdi",
    "bdo",
    "br",
    "cite",
    "code",
    "data",
    "dfn",
    "em",
    "i",
    "kbd",
    "mark",
    "q",
    "rp",
    "rt",
    "ruby",
    "s",
    "samp",
    "small",
    "span",
    "strong",
    "sub",
    "sup",
    "time",
    "u",
    "var",
    "wbr",
]


IMAGE_AND_MULTIMEDIA: list[str] = ["area", "audio", "img", "map", "track", "video"]


EMBEDDED_CONTENT: list[str] = [
    "embed",
    "fencedframe",
    "iframe",
    "object",
    "picture",
    "source",
]


SVG_AND_MATHML: list[str] = ["svg", "math"]


SCRIPTING: list[str] = ["canvas", "noscript", "script"]


DEMARCATING_EDITS: list[str] = ["del", "ins"]


TABLE_CONTENT: list[str] = [
    "caption",
    "col",
    "colgroup",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "tr",
]


FORMS: list[str] = [
    "button",
    "datalist",
    "fieldset",
    "form",
    "input",
    "label",
    "legend",
    "meter",
    "optgroup",
    "option",
    "output",
    "progress",
    "select",
    "textarea",
]


# MDN lists menu as text content, so it appears only in that group
INTERACTIVE_ELEMENTS: list[str] = ["details", "dialog", "summary"]


WEB_COMPONENTS: list[str] = ["slot", "template"]


ALL_ELEMENTS: list[str] = MAIN_ROOT + DOCUMENT_METADATA

ALL_ELEMENTS.extend(SECTIONING_ROOT + CONTENT_SECTIONING)

ALL_ELEMENTS.extend(TEXT_CONTENT + INLINE_TEXT_SEMANTICS)

ALL_ELEMENTS.extend(IMAGE_AND_MULTIMEDIA + EMBEDDED_CONTENT)

ALL_ELEMENTS.extend(SVG_AND_MATHML + SCRIPTING)

ALL_ELEMENTS.extend(DEMARCATING_EDITS + TABLE_CONTENT)

ALL_ELEMENTS.extend(FORMS + INTERACTIVE_ELEMENTS + WEB_COMPONENTS)


def attr_slots(node: Stan) -> list[tuple[str, str]]:
    """Return an element's attribute slots, parsed from its data-attr.

    "id=row_id,title=hint" becomes [("id", "row_id"), ("title", "hint")].
    This is the only place data-attr is parsed. A pair without both a name
    and a slot is ignored, and only the first = in a pair splits it.
    """
    mapping = str(node.attributes.get("data-attr", ""))
    pairs = (pair.partition("=") for pair in mapping.split(",") if pair)
    return [(name, slot) for name, eq, slot in pairs if eq and name and slot]


class Stan:
    def __init__(self, tagname: str, *args: Any, **kwargs: Any) -> None:
        self.clone: bool = False
        self.tagname: str = tagname
        self.attributes: dict[str, Any] = dict(kwargs)
        self.children: list[Any] = list(args)

    def __call__(self, **kwargs: Any) -> Stan:
        if self.clone:
            self = self.copy()
        # Short names for mumulib's own attributes. None of them is an HTML
        # attribute, so they don't hide any. pat="row" becomes
        # data-pat="row", and slt="name" becomes data-slot="name", because
        # slot is already HTML's, for shadow DOM. attr="href=url" or
        # attr={"href": "url"} becomes data-attr="href=url", and live=True
        # becomes data-live.
        if "pat" in kwargs:
            kwargs["data-pat"] = kwargs.pop("pat")
        if "slt" in kwargs:
            kwargs["data-slot"] = kwargs.pop("slt")
        # live=True adds data-live, so mumulib's live.js keeps the element up
        # to date
        if "live" in kwargs:
            kwargs["data-live"] = kwargs.pop("live")
        if "attr" in kwargs:
            mapping = kwargs.pop("attr")
            if isinstance(mapping, dict):
                pairs = cast(dict[str, str], mapping).items()
                mapping = ",".join(f"{name}={slot}" for name, slot in pairs)
            kwargs["data-attr"] = mapping
        self.attributes = self.attributes | kwargs
        return self

    def __getitem__(self, item: Any) -> Stan:
        if self.clone:
            self = self.copy()
        # t.p["a", t.b["b"]] has two children, the same as t.p[["a", t.b["b"]]]
        if isinstance(item, (list, tuple)):
            self.children.extend(cast(list[Any] | tuple[Any, ...], item))
        else:
            self.children.append(item)
        return self

    def copy(self) -> Stan:
        children = [getattr(child, "copy", lambda: child)() for child in self.children]
        attributes = {
            k: getattr(v, "copy", lambda: v)() for k, v in self.attributes.items()
        }
        result = Stan(self.tagname, *children, **attributes)
        return result

    def clone_pat(self, patname: str, **slots: Any) -> Stan | None:
        if self.attributes.get("data-pat") == patname:
            copy = self.copy()

            for k, v in slots.items():
                copy.fill_slots(k, v)
            # fill_slots fills only what's inside an element, so the
            # pattern's own attribute slots, from data-attr on the pattern
            # itself, are filled here
            for attrname, slotname in attr_slots(copy):
                if slotname in slots:
                    copy.attributes[attrname] = slots[slotname]
            return copy
        for child in self.children:
            if isinstance(child, Stan):
                result = child.clone_pat(patname, **slots)
                if result:
                    return result
        return None

    def clear_slots(self, slotname: str) -> None:
        for child in self.children:
            if not isinstance(child, Stan):
                continue
            if child.attributes.get("data-slot") != slotname:
                child.clear_slots(slotname)
                continue
            child.children = []

    def fill_slots(self, slotname: str, value: Any) -> None:
        for i, child in enumerate(self.children):
            if not isinstance(child, Stan):
                continue
            for attrname, attrslotname in attr_slots(child):
                if attrslotname == slotname:
                    child.attributes[attrname] = value
            if child.attributes.get("data-slot") != slotname:
                child.fill_slots(slotname, value)
                continue
            if isinstance(value, Stan):
                self.children[i] = value.copy()
            elif isinstance(value, list):
                child.children = []
                for node in cast(list[Any], value):
                    if isinstance(node, Stan):
                        child.children.append(node.copy())
                    else:
                        child.children.append(node)
            else:
                child.children = [value]

    def append_slots(self, slotname: str, value: Any) -> None:
        for child in self.children:
            if not isinstance(child, Stan):
                continue
            for attrname, attrslotname in attr_slots(child):
                if attrslotname == slotname:
                    child.attributes[attrname] = value
            if child.attributes.get("data-slot") != slotname:
                child.append_slots(slotname, value)
                continue
            if isinstance(value, Stan):
                node = value.copy()
                child.children.append(node)
            elif isinstance(value, list):
                for node in cast(list[Any], value):
                    if isinstance(node, Stan):
                        child.children.append(node.copy())
                    else:
                        child.children.append(node)
            else:
                child.children.append(value)

    def __repr__(self) -> str:
        return self.nested_repr(0)

    def nested_repr(self, depth: int) -> str:
        """Return the Python code that would build this element, with its
        children indented to the given depth."""
        result = f"every.{self.tagname}"
        if self.attributes:
            result += "("
            for x in self.attributes:
                result += f"{x}={repr(self.attributes[x])}, "
            result = result[:-2] + ")"
        if self.children:
            indent = "    " * (depth + 1)
            children = [
                x.nested_repr(depth + 1) if isinstance(x, Stan) else repr(x)
                for x in self.children
            ]
            result += "[\n" + indent + (",\n" + indent).join(children)
            result += "\n" + "    " * depth + "]"

        return result


class TagGroup:
    def __init__(self, *tags: str) -> None:
        for tag in tags:
            newtag = Stan(tag)
            newtag.clone = True
            setattr(self, tag, newtag)

    if TYPE_CHECKING:
        # The tags are set with setattr, so declare them for type checkers:
        # tags.every.div is a Stan. This isn't defined at runtime, so a
        # misspelled tag still raises AttributeError.
        def __getattr__(self, name: str) -> Stan: ...


main_root = TagGroup(*MAIN_ROOT)
document_metadata = TagGroup(*DOCUMENT_METADATA)
sectioning_root = TagGroup(*SECTIONING_ROOT)
content_sectioning = TagGroup(*CONTENT_SECTIONING)
text_content = TagGroup(*TEXT_CONTENT)
inline_text_semantics = TagGroup(*INLINE_TEXT_SEMANTICS)
image_and_multimedia = TagGroup(*IMAGE_AND_MULTIMEDIA)
embedded_content = TagGroup(*EMBEDDED_CONTENT)
svg_and_mathml = TagGroup(*SVG_AND_MATHML)
scripting = TagGroup(*SCRIPTING)
demarcating_edits = TagGroup(*DEMARCATING_EDITS)
table_content = TagGroup(*TABLE_CONTENT)
forms = TagGroup(*FORMS)
interactive_elements = TagGroup(*INTERACTIVE_ELEMENTS)
web_components = TagGroup(*WEB_COMPONENTS)
every = TagGroup(*ALL_ELEMENTS)


class _TemplateParser(HTMLParser):
    """Build Stan elements from a template, using the standard library's
    HTML parser.

    Character references are decoded in text and attribute values. Comments
    and the doctype are skipped. Text that is only whitespace is dropped,
    and all other text is kept where it is.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.top: list[Any] = []
        self.open: list[Stan] = []

    def _add(self, child: Any) -> None:
        (self.open[-1].children if self.open else self.top).append(child)

    def _element(self, tag: str, attrs: list[tuple[str, str | None]]) -> Stan:
        # An attribute without a value, such as disabled, gets its own name
        # as its value, as in HTML
        node = Stan(tag, **{k: k if v is None else v for k, v in attrs})
        self._add(node)
        return node

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = self._element(tag, attrs)
        # A void element, such as <img>, has no end tag and no content
        if tag not in VOID_ELEMENTS_SET:
            self.open.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._element(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        # Close the named element and any elements still open inside it. An
        # end tag with no matching open element is ignored.
        for depth in range(len(self.open) - 1, -1, -1):
            if self.open[depth].tagname == tag:
                del self.open[depth:]
                return

    def handle_data(self, data: str) -> None:
        if data.strip():
            self._add(data)


def parse_template(source: IO[bytes]) -> Stan | None:
    """Parse a template, read as UTF-8 HTML, into a tree of Stan.

    A whole page becomes its <html> element. A fragment is wrapped in
    <html><body>, as a browser would. Returns None if there are no elements.
    """
    parser = _TemplateParser()
    parser.feed(source.read().decode("utf-8"))
    parser.close()
    if not any(isinstance(child, Stan) for child in parser.top):
        return None
    first = parser.top[0]
    if len(parser.top) == 1 and isinstance(first, Stan) and first.tagname == "html":
        root = first
    else:
        root = Stan("html", Stan("body", *parser.top))
    return root


def _parse_file(filename: str) -> Stan | None:
    with open(filename, "rb") as source:
        return parse_template(source)


class Template:
    def __init__(self, filename: str) -> None:
        self.filename: str = filename
        self.loaded: bool = False
        self.template: Stan | None = None
        self.root: Stan | None = None

    async def load(self) -> Template:
        """Read and parse the file in a thread, so the event loop doesn't
        wait on the disk: template = await Template(path).load(). Everything
        after that happens in memory, without await."""
        self.template = await asyncio.to_thread(_parse_file, self.filename)
        self.root = self.template.copy() if self.template else None
        self.loaded = True
        return self

    def _check_loaded(self) -> None:
        if not self.loaded:
            raise RuntimeError(
                f"Template {self.filename} is not loaded: await its load() first"
            )

    def clone_pat(self, patname: str, **slots: Any) -> Stan:
        self._check_loaded()
        current = self.template
        if not current:
            raise ValueError("Template failed to load")
        for child in current.children:
            if not isinstance(child, Stan):
                continue
            result = child.clone_pat(patname, **slots)
            if result:
                attrslots = attr_slots(result)
                for k, v in slots.items():
                    if result.attributes.get("data-slot") == k:
                        if isinstance(v, Stan):
                            result = v
                        else:
                            result.children = [v]
                    for attrname, attrslotname in attrslots:
                        if attrslotname == k:
                            result.attributes[attrname] = v
                return result
        else:
            raise ValueError(f"Pattern {patname} not found in template.")

    def fill_slots(self, slotname: str, value: Any) -> None:
        self._check_loaded()
        if self.root:
            self.root.fill_slots(slotname, value)

    def clear_slots(self, slotname: str) -> None:
        self._check_loaded()
        if self.root:
            self.root.clear_slots(slotname)

    def append_slots(self, slotname: str, value: Any) -> None:
        self._check_loaded()
        if self.root:
            self.root.append_slots(slotname, value)


def clear_slots(node: Stan, slotname: str) -> None:
    return node.clear_slots(slotname)


def fill_slots(node: Stan, slotname: str, value: Any) -> None:
    return node.fill_slots(slotname, value)


def append_slots(node: Stan, slotname: str, value: Any) -> None:
    return node.append_slots(slotname, value)


# Where consumers_app, when given changes=, serves the script that uses the
# change stream to keep a page's data-live elements up to date
LIVE_SCRIPT_URL = "/mumulib/live.js"


def page(
    title: str,
    *content: Any,
    stylesheets: tuple[str, ...] | list[str] = (),
    scripts: tuple[str, ...] | list[str] = (),
    live: bool = False,
) -> Stan:
    """Build a whole page.

    The <head> has the doctype, a UTF-8 charset, a viewport, the title, a
    <link> for each stylesheet, and a deferred <script> for each script.
    content becomes the <body>. With live, the page also loads mumulib's
    live.js, which keeps its data-live elements up to date. consumers_app
    serves live.js when it's given changes=.
    """
    sources = [*scripts, *([LIVE_SCRIPT_URL] if live else [])]
    head: list[Any] = [
        every.meta(charset="utf-8"),
        every.meta(name="viewport", content="width=device-width, initial-scale=1"),
        every.title[title],
        *(every.link(rel="stylesheet", href=href) for href in stylesheets),
        *(every.script(src=src, defer=True) for src in sources),
    ]
    return every.html[every.head[head], every.body[list(content)]]


class Markup(str):
    """Text that is already HTML, written out as is instead of escaped.

    Use it only for markup you wrote, never for anything a visitor sent.
    """


# Elements whose content a browser reads as raw text, not HTML. Escaping
# it would put a literal &amp; in a script, so nothing here escapes it, and
# whatever goes in one must already be safe there.
RAW_TEXT_ELEMENTS = frozenset({"script", "style"})


# Elements whose whitespace is part of their content, such as a textarea's
# value or a pre's text. The newlines and indents that lay out the rest of
# a page would change that content, so nothing is added inside one, at any
# depth.
PREFORMATTED_ELEMENTS = frozenset({"pre", "textarea", "listing"})

# Elements that sit inside a line of text. A newline or indent next to or
# inside one shows up as a space, so laying out "Hello <b>world</b>!"
# would display "Hello world !". These are written compactly, with nothing
# added inside or around them, at any depth.
INLINE_ELEMENTS = frozenset(
    INLINE_TEXT_SEMANTICS
    + DEMARCATING_EDITS
    + ["img", "picture"]
    + ["button", "input", "label", "meter", "output", "progress", "select"]
)


# Types that a tree holds as text: escaped, with numbers as their digits
TEXT_TYPES = (str, int, float)


def escape_text(child: Any, tagname: str) -> str:
    """Render a text child as HTML: escaped, unless it's Markup or inside a
    script or style, which are written as is."""
    text = str(child)
    if isinstance(child, Markup) or tagname in RAW_TEXT_ELEMENTS:
        return text
    return html.escape(text, quote=False)


async def produce_child(child: Any, state: State) -> AsyncIterator[str]:
    """Render a child that is neither text nor a tree, using its producer.

    For example, a dict becomes its listing and a Resource its page. A
    child without an HTML producer raises an error naming its type, as JSON
    does, rather than writing its repr.
    """
    try:
        # It's part of this page, not a page of its own, so a listing is
        # only its links, without a doctype or heading
        async for chunk in producers.produce(child, {**state, "fragment": True}):
            if not isinstance(chunk, str):
                raise TypeError(f"a {type(child).__name__} produced no HTML")
            yield chunk
    except mumutypes.NotFoundResponse:
        raise TypeError(f"a {type(child).__name__} has no HTML form") from None


class Line:
    """Track whether what has been written of a page so far ends a line.

    One is shared by every element on the page, so a block's tags go on
    lines of their own, without blank lines between them.
    """

    def __init__(self) -> None:
        self.at_start = True

    def wrote(self, chunk: str) -> str:
        """Record that chunk was written, and return it."""
        if chunk:
            self.at_start = chunk.endswith("\n")
        return chunk


# State keys passed from element to element as a page is written: how deep
# the element is, whether it's inside an inline or preformatted element,
# and the page's Line
DEPTH = "html_depth"
COMPACT = "html_compact"
LINE = "html_line"

# One level of indentation
INDENT = "    "


async def produce_html(thing: Stan, state: State) -> AsyncIterator[str]:
    """Render thing as indented HTML.

    A block element goes on its own lines at its depth, with its contents
    indented below it. Nothing is added where whitespace would show: in and
    around INLINE_ELEMENTS, and inside PREFORMATTED_ELEMENTS. The depth,
    compactness, and Line come from the enclosing element, in the state.
    """
    line = state.get(LINE)
    if not isinstance(line, Line):
        line = Line()
        state = {**state, LINE: line}
    depth = int(state.get(DEPTH, 0))
    compact = bool(state.get(COMPACT, False))
    # A whole page needs a doctype, or a browser renders it in quirks mode.
    # parse_template drops a template's own doctype when it reads it.
    if thing.tagname == "html":
        yield line.wrote("<!doctype html>\n")
    preformatted = thing.tagname in PREFORMATTED_ELEMENTS
    # An inline element is also compact on the outside. A pre is a block,
    # so outside it, it's laid out like any other block.
    flat = compact or thing.tagname in INLINE_ELEMENTS
    indent = INDENT * depth
    before = "" if flat else ("" if line.at_start else "\n") + indent
    yield line.wrote(f"{before}<{thing.tagname}")
    if thing.attributes:
        for k, v in thing.attributes.items():
            # A boolean attribute is true just by being present. True writes
            # its name, and False or None leaves it out.
            if v is True:
                yield line.wrote(f" {k}")
                continue
            if v is False or v is None:
                continue
            attrpartchunks: list[str] = []
            # An attribute is always text, whatever type the page was
            # requested as, so produce it as text/plain, not as the URL's
            # HTML or JSON
            as_text = {**state, "accept": ["text/plain", "*/*"]}
            try:
                async for chunk in producers.produce(v, as_text):
                    # An attribute must be text. Bytes or a SpecialResponse
                    # here is a mistake to report, not something to write as
                    # its repr.
                    if not isinstance(chunk, str):
                        raise TypeError(
                            f"attribute {k!r} produced {type(chunk).__name__}, not str"
                        )
                    attrpartchunks.append(chunk)
            except mumutypes.NotFoundResponse:
                raise TypeError(
                    f"attribute {k!r} is a {type(v).__name__}, which has no text"
                ) from None
            # Escape the whole value, including quotes: an attribute is never
            # markup
            attrpartval = html.escape("".join(attrpartchunks), quote=True)
            yield line.wrote(f' {k}="{attrpartval}"')
    if thing.tagname in VOID_ELEMENTS_SET:
        yield line.wrote(" />" if flat else " />\n")
        return
    # A browser drops a newline right after a pre or textarea start tag, so
    # always write one. Then content that starts with a newline keeps it.
    yield line.wrote(">\n" if preformatted or not flat else ">")
    inner = {**state, DEPTH: depth + 1, COMPACT: flat or preformatted}
    for child in thing.children:
        if isinstance(child, Stan) and not (
            inner[COMPACT] or child.tagname in INLINE_ELEMENTS
        ):
            # A block element lays itself out
            async for chunk in produce_html(child, inner):
                yield chunk
            continue
        # Text, an inline element, or a produced child. Each line of a block
        # starts with its indent, which a browser ignores.
        if not inner[COMPACT] and line.at_start:
            yield line.wrote(INDENT * (depth + 1))
        if isinstance(child, Stan):
            async for chunk in produce_html(child, inner):
                yield chunk
        elif isinstance(child, TEXT_TYPES) and not isinstance(child, bool):
            # Escape text, so a visitor's < is shown, not treated as markup
            yield line.wrote(escape_text(child, thing.tagname))
        else:
            async for chunk in produce_child(child, inner):
                yield line.wrote(chunk)
    if flat:
        yield line.wrote(f"</{thing.tagname}>")
    elif preformatted:
        yield line.wrote(f"</{thing.tagname}>\n")
    else:
        yield line.wrote(
            ("" if line.at_start else "\n") + f"{indent}</{thing.tagname}>\n"
        )


producers.add_producer(Stan, produce_html)


async def produce_markup(thing: Markup, state: State) -> AsyncIterator[str]:
    """Produce Markup at .html, written out as is, since it's already
    HTML."""
    yield str(thing)


# Markup is your own HTML, served only as HTML. A plain string is always
# text, never markup.
producers.add_producer(Markup, produce_markup, "text/html")
