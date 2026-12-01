"""Render a dict as XML, a format that language models read well.

For example, this state of a Person resource:

    {"name": "Ada", "age": 3, "tags": ["a", "b"], "ok": true, "x": null}

is served at /people/ada.xml as:

    <?xml version="1.0" encoding="UTF-8"?>
    <Person type="object">
      <name type="string">Ada</name>
      <age type="number">3</age>
      <tags type="array">
        <item type="string">a</item>
        <item type="string">b</item>
      </tags>
      <ok type="boolean">true</ok>
      <x type="null"/>
    </Person>

Each key becomes an element name, following the common JSON-to-XML
convention, and each element has a type attribute with the JSON type name
(see design/xml.md). A key that isn't a valid element name, such as 1st,
"a b", or 0, becomes <entry key="1st">. The root element is named after the
document's source: the class of a resource or persist, or "dict" for a
plain dict. List items become <item> elements.

Only a dict can be rendered: a plain dict, a resource's state, or a
persist's document. Anything else at .xml returns Not Found. A resource or
persist inside a plain dict is rendered as the URL of its own .xml, a
string, just as in JSON.
"""

import re
from collections.abc import AsyncIterator
from types import MappingProxyType
from typing import Any, cast
from xml.sax.saxutils import escape, quoteattr

from mumulib.consumers import linked
from mumulib.mumutypes import Chunk, State
from mumulib.producers import add_producer, container_url, custom_serializer

__all__ = ["XmlOf"]

# A valid element name: a letter or underscore, then letters, digits, _, .,
# or -, and never starting with "xml" in any case, which XML reserves. This
# is stricter than XML requires, so some valid XML names still become
# <entry> elements.
_NAME = re.compile(r"(?!(?i:xml))[A-Za-z_][A-Za-z0-9_.-]*\Z")

# Characters that XML 1.0 can't contain, even as character references
_UNWRITABLE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def _open(key: str, kind: str) -> str:
    if _NAME.match(key):
        return f'<{key} type="{kind}"'
    return f'<entry key={quoteattr(key)} type="{kind}"'


def _close(key: str) -> str:
    return f"</{key}>" if _NAME.match(key) else "</entry>"


def _text(value: str) -> str:
    if _UNWRITABLE.search(value):
        raise ValueError("a string holds a character XML cannot")
    return escape(value)


def _element(key: str, value: Any, indent: str) -> list[str]:
    """Return the lines of the element named key that holds value."""
    if isinstance(value, (dict, MappingProxyType)):
        entries = cast(dict[Any, Any], value).items()
        return _container(key, "object", [(str(k), v) for k, v in entries], indent)
    if isinstance(value, (list, tuple)):
        items = cast(list[Any], value)
        return _container(key, "array", [("item", v) for v in items], indent)
    if value is None:
        return [f"{indent}{_open(key, 'null')}/>"]
    if isinstance(value, bool):
        text, kind = ("true" if value else "false"), "boolean"
    elif isinstance(value, (int, float)):
        text, kind = repr(value), "number"
    elif isinstance(value, str):
        text, kind = _text(value), "string"
    else:
        # Use the type's JSON form if it has one. Other types raise an error.
        return _element(key, custom_serializer(value), indent)
    return [f"{indent}{_open(key, kind)}>{text}{_close(key)}"]


def _container(
    key: str, kind: str, entries: list[tuple[str, Any]], indent: str
) -> list[str]:
    if not entries:
        return [f"{indent}{_open(key, kind)}/>"]
    lines = [f"{indent}{_open(key, kind)}>"]
    for name, value in entries:
        lines.extend(_element(name, value, indent + "  "))
    lines.append(f"{indent}{_close(key)}")
    return lines


def to_xml(document: Any, root: str) -> str:
    """Render document, a dict, as an XML document with a root element
    named root."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', *_element(root, document, "")]
    return "\n".join(lines) + "\n"


class XmlOf:
    """A document to render as XML, with the name of its root element.

    Resources and persists return this for .xml, with the root named after
    their class.
    """

    def __init__(self, document: Any, root: str) -> None:
        self.document = document
        self.root = root


async def _produce_xml_of(thing: XmlOf, state: State) -> AsyncIterator[Chunk]:
    yield to_xml(thing.document, thing.root)


async def _produce_xml(thing: Any, state: State) -> AsyncIterator[Chunk]:
    base = container_url(state.get("url", "/"))
    yield to_xml(linked(thing, base, "xml"), "dict")


add_producer(XmlOf, _produce_xml_of, "application/xml")
for _dict_type in (dict, MappingProxyType):
    add_producer(_dict_type, _produce_xml, "application/xml")
