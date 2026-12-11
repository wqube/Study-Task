"""Render the StudyTask use case model with fixed positions for its actors and links."""

from math import hypot
from pathlib import Path
from textwrap import wrap
import re
import xml.etree.ElementTree as ET


ACTOR_POSITIONS = {
    "coordinator": (93, 218),
    "teacher": (93, 399),
    "student": (93, 575),
    "admin": (1002, 451),
}

# Coordinates, ellipse size, and maximum label width in characters.
CASE_POSITIONS = {
    "create": (341, 175, 144, 29, 28),
    "invite": (341, 240, 134, 29, 25),
    "sync": (341, 307, 143, 31, 17),
    "overview": (341, 371, 141, 29, 17),
    "summary": (341, 449, 149, 29, 26),
    "join": (341, 562, 130, 33, 16),
    "req": (341, 627, 129, 29, 25),
    "tasks": (341, 690, 133, 31, 13),
    "login": (664, 414, 111, 32, 22),
    "setup": (731, 523, 133, 30, 25),
}

# Waypoints keep shared links clear of the nearby ellipses.
ROUTES = {
    ("teacher", "sync"): [(178, 330)],
    ("student", "tasks"): [(177, 679)],
}
INHERITANCE = [(76, 218), (11, 218), (11, 575), (76, 575)]


def read_model(filename):
    source = filename.read_text()
    names = {alias: label for label, alias in re.findall(r'(?m)^\s*(?:actor|usecase) "([^"]+)" as (\w+)$', source)}
    connections = []
    for start, kind, finish in re.findall(r"(?m)^(\w+)\s+(--\|>|--|-right-)\s+(\w+)$", source):
        if start in CASE_POSITIONS:
            start, finish = finish, start
        connections.append((start, finish, kind == "--|>"))
    expected = set(ACTOR_POSITIONS) | set(CASE_POSITIONS)
    if names.keys() != expected:
        raise ValueError("Update the layout positions to match the PlantUML model.")
    if any(a not in ACTOR_POSITIONS or b not in (ACTOR_POSITIONS if inherits else CASE_POSITIONS)
           for a, b, inherits in connections):
        raise ValueError("The model contains an unsupported association.")
    if [(a, b) for a, b, inherits in connections if inherits] != [("coordinator", "student")]:
        raise ValueError("Update the layout for the actor generalization.")
    legend = source.partition("legend bottom\n")[2].partition("\nendlegend")[0]
    return names, connections, legend.strip().splitlines()


def line_points(actor, use_case):
    x, y = ACTOR_POSITIONS[actor]
    arm = -17 if actor == "admin" else 17
    points = [(x + arm, y), *ROUTES.get((actor, use_case), ())]
    cx, cy, rx, ry, _ = CASE_POSITIONS[use_case]
    dx, dy = points[-1][0] - cx, points[-1][1] - cy
    factor = hypot(dx / rx, dy / ry)
    points.append((round(cx + dx / factor, 2), round(cy + dy / factor, 2)))
    return points


def text(parent, x, y, value, **attrs):
    label = ET.SubElement(parent, "text", {"x": str(x), "y": str(y), **attrs})
    label.text = value


def render(names, connections, note):
    svg = ET.Element("svg", {
        "xmlns": "http://www.w3.org/2000/svg", "width": "1112", "height": "671",
        "viewBox": "0 100 1112 671", "role": "img", "aria-labelledby": "title",
    })
    ET.SubElement(svg, "title", id="title").text = "Диаграмма вариантов использования StudyTask"
    ET.SubElement(svg, "rect", y="100", width="1112", height="671", fill="#fff")

    defs = ET.SubElement(svg, "defs")
    marker = ET.SubElement(defs, "marker", {
        "id": "generalization", "markerUnits": "userSpaceOnUse", "markerWidth": "17",
        "markerHeight": "15", "refX": "15", "refY": "7.5", "orient": "auto",
    })
    ET.SubElement(marker, "path", {
        "d": "M1 1 L15 7.5 L1 14 Z", "fill": "#fff", "stroke": "#475569",
        "stroke-width": "1.55", "stroke-linejoin": "round",
    })

    ET.SubElement(svg, "rect", {
        "x": "175", "y": "120", "width": "717", "height": "610", "rx": "7",
        "fill": "#fff", "stroke": "#253041", "stroke-width": "1.7",
    })
    labels = {
        "font-family": "Arial, sans-serif", "fill": "#151b26",
        "text-anchor": "middle", "font-size": "21",
    }
    text(svg, 188, 142, "StudyTask", **{**labels, "font-weight": "700", "text-anchor": "start"})

    for actor, target, inherits in connections:
        points = INHERITANCE if inherits else line_points(actor, target)
        style = {
            "points": " ".join(f"{x},{y}" for x, y in points),
            "fill": "none", "stroke": "#475569", "stroke-width": "1.6",
            "stroke-linejoin": "round", "data-from": actor, "data-to": target,
        }
        if inherits:
            style["marker-end"] = "url(#generalization)"
        ET.SubElement(svg, "polyline", style)

    for alias, (x, y, rx, ry, label_width) in CASE_POSITIONS.items():
        group = ET.SubElement(svg, "g", {"id": alias})
        ET.SubElement(group, "ellipse", {
            "cx": str(x), "cy": str(y), "rx": str(rx), "ry": str(ry),
            "fill": "#f4f5f7", "stroke": "#475569", "stroke-width": "1.25",
        })
        lines = wrap(names[alias], width=label_width, break_long_words=False)
        start = y + 7 - 11 * (len(lines) - 1)
        for index, label in enumerate(lines):
            text(group, x, start + index * 22, label, **labels)

    for alias, (x, y) in ACTOR_POSITIONS.items():
        actor = ET.SubElement(svg, "g", {
            "id": alias, "transform": f"translate({x} {y})",
        })
        ET.SubElement(actor, "circle", cx="0", cy="-25", r="10", fill="#fff", stroke="#253041")
        ET.SubElement(actor, "path", {
            "d": "M0 -15 V24 M-17 0 H17 M0 24 L-13 42 M0 24 L13 42",
            "fill": "none", "stroke": "#253041", "stroke-width": "1.6",
            "stroke-linecap": "round",
        })
        text(actor, 0, 65, names[alias], **{**labels, "font-size": "20"})

    for row, line in enumerate(note):
        text(svg, 168, 750 + row * 18, line, **{
            **labels, "font-size": "15", "text-anchor": "start",
        })
    ET.indent(svg, "  ")
    return ET.ElementTree(svg)


def main():
    diagrams = Path(__file__).resolve().parent.parent / "diagrams"
    names, connections, note = read_model(diagrams / "02_use_cases.puml")
    render(names, connections, note).write(diagrams / "02_use_cases.svg", encoding="utf-8")


if __name__ == "__main__":
    main()
