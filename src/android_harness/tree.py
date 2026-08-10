"""The accessibility tree: dump, parse, distill, and resolve tap targets.

Two measured facts drive this module:

 1. The node carrying the label and the node accepting the tap are usually
    DIFFERENT nodes -- labels sit on non-clickable TextViews inside a clickable
    parent View. Tapping a text node's centre is therefore wrong; we walk up to
    the nearest clickable ancestor. This is the single most important
    correctness decision in the project.
 2. Only 1 of 79 nodes on a real screen had a resource-id, so selector-by-id is
    not a viable primary strategy on modern Compose/React Native apps.

A real dump measured 26 KB; distilled output ~2 KB (12.6x). The raw XML is
never handed to a model.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from .adb import Adb

_BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
_EDITABLE_HINT = "EditText"

# The tree carries text from arbitrary third-party apps, so it is untrusted
# input. Python's stdlib ElementTree does not resolve external entities, but it
# IS vulnerable to entity-expansion ("billion laughs") blowups. Rejecting any
# DOCTYPE and capping the payload closes both without adding a dependency.
MAX_TREE_BYTES = 8 * 1024 * 1024  # real dumps measure ~26 KB
_DOCTYPE = re.compile(r"<!DOCTYPE", re.IGNORECASE)


@dataclass
class Node:
    cls: str = ""
    text: str = ""
    desc: str = ""
    resource_id: str = ""
    bounds: tuple[int, int, int, int] = (0, 0, 0, 0)
    clickable: bool = False
    scrollable: bool = False
    editable: bool = False
    depth: int = 0
    parent: "Node | None" = None
    children: list["Node"] = field(default_factory=list)

    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.bounds
        return ((x1 + x2) // 2, (y1 + y2) // 2)

    def label(self) -> str:
        return self.text or self.desc

    def is_degenerate(self) -> bool:
        x1, y1, x2, y2 = self.bounds
        return x2 <= x1 or y2 <= y1


def dump(adb: Adb) -> str:
    """One round-trip, no device file, nothing to clean up.

    `uiautomator dump /dev/tty` streams the XML straight to stdout, which avoids
    both an /sdcard write and a follow-up `adb pull` -- and sidesteps device
    paths entirely, which is what MSYS would otherwise rewrite.
    """
    raw = adb.exec_out("uiautomator", "dump", "/dev/tty", timeout=20.0)
    text = raw.decode("utf-8", errors="replace")
    start = text.find("<?xml")
    if start == -1:
        raise ValueError(f"uiautomator returned no XML: {text[:200]!r}")
    end = text.rfind("</hierarchy>")
    return text[start : end + len("</hierarchy>")] if end != -1 else text[start:]


def _parse_bounds(value: str) -> tuple[int, int, int, int]:
    match = _BOUNDS.search(value or "")
    if not match:
        return (0, 0, 0, 0)
    return (
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3)),
        int(match.group(4)),
    )


def parse(xml: str) -> Node:
    if len(xml) > MAX_TREE_BYTES:
        raise ValueError(
            f"view tree too large ({len(xml)} bytes > {MAX_TREE_BYTES}); "
            "refusing to parse untrusted input of this size"
        )
    if _DOCTYPE.search(xml):
        raise ValueError(
            "view tree contains a DOCTYPE declaration; refusing to parse. "
            "uiautomator never emits one, so this indicates malformed or "
            "hostile input (entity-expansion attack)."
        )

    root_el = ET.fromstring(xml)
    root = Node(cls="hierarchy")

    def walk(element, parent: Node, depth: int) -> None:
        for child in element:
            if child.tag != "node":
                walk(child, parent, depth)
                continue
            cls = child.get("class", "")
            node = Node(
                cls=cls,
                text=child.get("text", "") or "",
                desc=child.get("content-desc", "") or "",
                resource_id=child.get("resource-id", "") or "",
                bounds=_parse_bounds(child.get("bounds", "")),
                clickable=child.get("clickable") == "true",
                scrollable=child.get("scrollable") == "true",
                editable=_EDITABLE_HINT in cls,
                depth=depth,
                parent=parent,
            )
            parent.children.append(node)
            walk(child, node, depth + 1)

    walk(root_el, root, 0)
    return root


def iter_nodes(root: Node):
    for child in root.children:
        yield child
        yield from iter_nodes(child)


def distill(root: Node) -> list[Node]:
    """Keep only nodes that are actionable or carry text. Drops pure layout."""
    return [
        n
        for n in iter_nodes(root)
        if not n.is_degenerate()
        and (n.clickable or n.scrollable or n.editable or n.label())
    ]


def find_text(root: Node, query: str, exact: bool = False) -> list[Node]:
    needle = query if exact else query.casefold()
    hits: list[Node] = []
    for node in iter_nodes(root):
        for value in (node.text, node.desc):
            if not value:
                continue
            if (value == needle) if exact else (needle in value.casefold()):
                hits.append(node)
                break
    return hits


def tap_target(node: Node) -> Node:
    """The node that will actually accept the tap.

    Labels are usually non-clickable children of a clickable row container, so
    the label's own centre may not be a hit target at all.
    """
    current: Node | None = node
    while current is not None:
        if current.clickable:
            return current
        current = current.parent
    return node


def render_compact(nodes: list[Node]) -> str:
    lines = []
    for i, node in enumerate(nodes):
        flags = "".join(
            flag
            for flag, on in (
                ("C", node.clickable),
                ("S", node.scrollable),
                ("E", node.editable),
            )
            if on
        )
        short = node.cls.rsplit(".", 1)[-1]
        rid = f" #{node.resource_id.rsplit('/', 1)[-1]}" if node.resource_id else ""
        label = f" {node.label()}" if node.label() else ""
        lines.append(f"{i}: {short}[{flags}] {node.bounds}{rid}{label}")
    return "\n".join(lines)
