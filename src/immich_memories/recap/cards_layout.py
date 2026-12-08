"""Where everything sits on a stats card, as pure geometry.

Boxes are pixel rectangles inside the safe area. Landscape shows people as a row of faces;
portrait stacks them, face left of the name. Font sizes scale with the shorter side.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from immich_memories.recap.cards import RecapCard
from immich_memories.titles.safe_zones import safe_margin_ratio

_VERTICAL_MARGIN = 0.10


@dataclass(frozen=True)
class Box:
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def height(self) -> int:
        return self.y1 - self.y0


@dataclass(frozen=True)
class RowLayout:
    label: Box
    value: Box
    face: Box | None = None


@dataclass(frozen=True)
class CardLayout:
    width: int
    height: int
    style: str  # "big" (number over label), "list" (face, name, count) or "faces" (a row of faces)
    heading: Box
    heading_size: int
    label_size: int
    value_size: int
    rows: tuple[RowLayout, ...]
    caption: Box | None = None

    @property
    def boxes(self) -> list[Box]:
        found = [self.heading]
        for row in self.rows:
            found += [b for b in (row.label, row.value, row.face) if b is not None]
        return found + ([self.caption] if self.caption else [])


def safe_area(width: int, height: int) -> Box:
    margin_x = int(width * safe_margin_ratio(width, height))
    margin_y = int(height * _VERTICAL_MARGIN)
    return Box(margin_x, margin_y, width - margin_x, height - margin_y)


def _centered(cx: int, top: int, width: int, height: int) -> Box:
    return Box(cx - width // 2, top, cx - width // 2 + width, top + height)


def _big_layout(
    card: RecapCard, area: Box, body: Box, unit: int, heading: Box, hs: int
) -> CardLayout:
    count = len(card.rows)
    value_size = int(unit * (0.22 if count == 1 else 0.16))
    label_size = int(unit * 0.05)
    caption_h = int(label_size * 1.6) if card.caption else 0
    block_h = int(value_size * 1.2) + int(label_size * 1.5)
    total = count * block_h + caption_h
    scale = min(1.0, body.height / total)
    value_size, label_size = int(value_size * scale), int(label_size * scale)
    value_h, label_h = int(value_size * 1.2), int(label_size * 1.5)
    caption_h, block_h = int(caption_h * scale), value_h + label_h
    top = body.y0 + (body.height - (count * block_h + caption_h)) // 2
    cx = (area.x0 + area.x1) // 2
    rows = []
    for i in range(count):
        y = top + i * block_h
        rows.append(
            RowLayout(
                label=_centered(cx, y + value_h, area.width, label_h),
                value=_centered(cx, y, area.width, value_h),
            )
        )
    caption = _centered(cx, top + count * block_h, area.width, caption_h) if caption_h else None
    return CardLayout(0, 0, "big", heading, hs, label_size, value_size, tuple(rows), caption)


def _list_layout(
    card: RecapCard, area: Box, body: Box, unit: int, heading: Box, hs: int
) -> CardLayout:
    count = len(card.rows)
    row_h = int(min(unit * 0.14, body.height / count))
    box_h = int(row_h * 0.86)
    label_size = max(8, int(box_h * 0.42))
    top = body.y0 + (body.height - count * row_h) // 2
    value_w = int(area.width * 0.24)
    with_faces = card.kind == "people"
    rows = []
    for i, _ in enumerate(card.rows):
        y = top + i * row_h
        face = Box(area.x0, y, area.x0 + box_h, y + box_h) if with_faces else None
        label_x = area.x0 + (box_h + int(box_h * 0.3) if with_faces else 0)
        rows.append(
            RowLayout(
                label=Box(label_x, y, area.x1 - value_w - int(box_h * 0.2), y + box_h),
                value=Box(area.x1 - value_w, y, area.x1, y + box_h),
                face=face,
            )
        )
    return CardLayout(0, 0, "list", heading, hs, label_size, int(label_size * 1.1), tuple(rows))


def _faces_layout(
    card: RecapCard, area: Box, body: Box, unit: int, heading: Box, hs: int
) -> CardLayout:
    count = len(card.rows)
    cell_w = area.width // count
    pad = int(cell_w * 0.04)
    label_size = int(unit * 0.04)
    text_h = int(label_size * 1.5)
    gap = int(unit * 0.03)
    diameter = int(min(cell_w * 0.78, (body.height - 2 * text_h - gap) * 0.9))
    top = body.y0 + (body.height - (diameter + gap + 2 * text_h)) // 2
    rows = []
    for i in range(count):
        x0 = area.x0 + i * cell_w
        label_y = top + diameter + gap
        rows.append(
            RowLayout(
                label=Box(x0 + pad, label_y, x0 + cell_w - pad, label_y + text_h),
                value=Box(x0 + pad, label_y + text_h, x0 + cell_w - pad, label_y + 2 * text_h),
                face=_centered(x0 + cell_w // 2, top, diameter, diameter),
            )
        )
    return CardLayout(0, 0, "faces", heading, hs, label_size, label_size, tuple(rows))


def card_layout(card: RecapCard, width: int, height: int) -> CardLayout:
    """Boxes for a card's heading, rows, faces and caption on a width x height frame."""
    area = safe_area(width, height)
    unit = min(width, height)
    heading_size = int(unit * 0.062)
    heading_h = int(heading_size * 1.5)
    heading = Box(area.x0, area.y0, area.x1, area.y0 + heading_h)
    body = Box(area.x0, heading.y1 + int(unit * 0.03), area.x1, area.y1)
    if card.kind == "people" and width > height:
        built = _faces_layout(card, area, body, unit, heading, heading_size)
    elif card.kind in ("people", "places"):
        built = _list_layout(card, area, body, unit, heading, heading_size)
    else:
        built = _big_layout(card, area, body, unit, heading, heading_size)
    return replace(built, width=width, height=height)
