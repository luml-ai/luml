from html import escape
from pathlib import Path
from typing import Any

from luml import ModelCardBuilder

from luml_express._cards import CARD_CSS

_VIEWER = Path(__file__).with_name("graph_viewer.html").read_text(encoding="utf-8")
_NODE_WIDTH = 240
_ICONS = {
    "input": '<circle cx="12" cy="12" r="10"/><path d="M12 7v10m-4-4 4 4 4-4"/>',
    "output": '<circle cx="12" cy="12" r="10"/><path d="M12 17V7m-4 4 4-4 4 4"/>',
    "processor": '<rect x="4" y="4" width="16" height="16" rx="2"/>'
    '<path d="M9 9h6v6H9zM9 1v3m6-3v3M9 20v3m6-3v3M1 9h3m-3 6h3m16-6h3m-3 6h3"/>',
    "gate": '<path d="M3 3h18v5H3zM3 16h18v5H3zM3 10l3 2-3 2"/>',
}
_FIELD_TYPES = {"string": "Aa", "integer": "#", "float": "#", "complex": "{}"}


def _node(
    node: dict[str, Any],
    x: int,
    y: int,
    ports: dict[tuple[str, str], tuple[int, int]],
) -> tuple[str, int]:
    data = node["data"]
    kind = data["type"].lower()
    label = escape(data.get("label") or kind.title())
    icon = _ICONS[kind]
    parts = [
        f'<article class="node" style="left:{x}px;top:{y}px">'
        f'<header class="{kind}"><svg width="16" height="16" viewBox="0 0 24 24" '
        f'fill="none" stroke="currentColor" stroke-width="2">{icon}</svg>'
        f'<strong title="{label}">{label}</strong></header>'
    ]
    offset = 40
    for variant in ("input", "output", "condition"):
        fields = [f for f in data["fields"] if f["variant"] == variant]
        if fields and offset > 40:
            parts.append("<hr>")
            offset += 8
        for index, field in enumerate(fields, 1):
            condition = variant == "condition"
            source = (
                kind == "input"
                or (kind == "processor" and variant == "output")
                or condition
            )
            height = 42 if condition else 28
            ports[node["id"], field["id"]] = (
                x + _NODE_WIDTH if source else x,
                y + offset + height // 2,
            )
            name = escape(field["value"])
            prefix = f"<small>Condition {index}</small>" if condition else ""
            dtype = (field.get("type") or "string").lower()
            badge = _FIELD_TYPES.get(dtype, "{}") + (
                " []" if field.get("variadic") else ""
            )
            suffix = "" if condition else f'<b title="{escape(dtype)}">{badge}</b>'
            parts.append(
                f'<div class="{variant}"><span title="{name}">{prefix}{name}</span>{suffix}</div>'
            )
            offset += height + 8
    return "".join(parts) + "</article>", offset + 4


def graph_card(layout: dict[str, Any]) -> ModelCardBuilder:
    nodes = layout["nodes"]
    positions = [node.get("position") for node in nodes]
    if all(positions):
        coords = [(round(pos["x"]), round(pos["y"])) for pos in positions if pos]
    else:
        coords = [(index * 320, 0) for index in range(len(nodes))]
    left = min(x for x, _ in coords)
    top = min(y for _, y in coords)
    ports: dict[tuple[str, str], tuple[int, int]] = {}
    vertical_bounds: dict[str, tuple[int, int]] = {}
    blocks = []
    width = height = 0
    for node, (x, y) in zip(nodes, coords, strict=True):
        x, y = x - left + 32, y - top + 32
        block, size = _node(node, x, y, ports)
        vertical_bounds[node["id"]] = y, y + size
        blocks.append(block)
        width = max(width, x + _NODE_WIDTH + 32)
        height = max(height, y + size + 32)

    indices = {node["id"]: i for i, node in enumerate(nodes)}
    edges = []
    for edge in layout["edges"]:
        x, y = ports[edge["sourceNode"], edge["sourceField"]]
        end_x, end_y = ports[edge["targetNode"], edge["targetField"]]
        if end_x <= x:
            # A direct curve would run behind the two nodes in a stacked branch.
            upper, lower = sorted(
                (
                    vertical_bounds[edge["sourceNode"]],
                    vertical_bounds[edge["targetNode"]],
                )
            )
            lane = (upper[1] + lower[0]) // 2 if upper[1] < lower[0] else upper[0] - 16
            path = f"H{x + 16} V{lane} H{end_x - 16} V{end_y} H{end_x}"
        else:
            bend = (end_x - x) // 2
            path = f"C{x + bend} {y} {end_x - bend} {end_y} {end_x} {end_y}"
        edges.append(
            f'<path class="edge" d="M{x} {y} {path}" '
            f'data-source="{indices[edge["sourceNode"]]}" '
            f'data-target="{indices[edge["targetNode"]]}"/>'
            f'<circle cx="{x}" cy="{y}" r="4"/><circle cx="{end_x}" cy="{end_y}" r="4"/>'
        )
    card = ModelCardBuilder("Prompt optimization", custom_css=CARD_CSS)
    return card.write_html(
        f'<div class="graph" style="width:{width}px;height:{height}px">'
        f'<svg width="{width}" height="{height}" aria-label="Connections">{"".join(edges)}</svg>'
        f"{''.join(blocks)}</div>{_VIEWER}"
    )
