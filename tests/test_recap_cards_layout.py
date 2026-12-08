"""Where the stats cards put things, and that a card frame draws at every size."""

from __future__ import annotations

import io
import itertools

import pytest
from PIL import Image

from immich_memories.recap.cards import CardRow, RecapCard, RecapCardDeck
from immich_memories.recap.cards_layout import card_layout, safe_area
from immich_memories.recap.cards_render import (
    render_card_frame,
    save_card_stills,
    text_alpha,
)
from immich_memories.titles.styles import TitleStyle

_NAMES = ["Alex", "Sam", "Jordan", "Taylor", "Casey"]
_PEOPLE = RecapCard(
    "people",
    "Most photographed",
    tuple(CardRow(name, 50 - i, f"p{i}") for i, name in enumerate(_NAMES)),
    unit="pictures",
)
_PLACES = RecapCard(
    "places",
    "Favourite places",
    tuple(CardRow(f"Springfield {i}, Exampleland", 40 - i) for i in range(5)),
    unit="pictures",
)
_TOTALS = RecapCard(
    "totals", "July 2025 in pictures", (CardRow("photos", 99), CardRow("videos", 7))
)
_STREAK = RecapCard("streak", "Longest streak", (CardRow("days in a row", 12),), "1 Jul – 12 Jul")
_BUSIEST = RecapCard("busiest", "Busiest month: August", (CardRow("pictures", 126),))
_CARDS = [_PEOPLE, _PLACES, _TOTALS, _STREAK, _BUSIEST]
_SIZES = [(1920, 1080), (1080, 1920)]


def _overlap(a, b) -> bool:
    return a.x0 < b.x1 and b.x0 < a.x1 and a.y0 < b.y1 and b.y0 < a.y1


def _png(color: str) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize("card", _CARDS, ids=lambda c: c.kind)
@pytest.mark.parametrize(("width", "height"), _SIZES)
def test_everything_sits_inside_the_safe_area_and_nothing_overlaps(card, width, height):
    layout = card_layout(card, width, height)
    area = safe_area(width, height)

    for box in layout.boxes:
        assert area.x0 <= box.x0 < box.x1 <= area.x1, box
        assert area.y0 <= box.y0 < box.y1 <= area.y1, box
    for first, second in itertools.combinations(layout.boxes, 2):
        assert not _overlap(first, second), (first, second)


def test_landscape_faces_share_a_row_and_portrait_faces_stack():
    landscape = [r.face for r in card_layout(_PEOPLE, 1920, 1080).rows]
    portrait = [r.face for r in card_layout(_PEOPLE, 1080, 1920).rows]

    assert len({face.y0 for face in landscape}) == 1
    assert len({face.x0 for face in landscape}) == 5
    assert len({face.x0 for face in portrait}) == 1
    assert [f.y0 for f in portrait] == sorted(f.y0 for f in portrait)
    assert len({f.y0 for f in portrait}) == 5
    # The face is left of the name.
    assert all(r.face.x1 <= r.label.x0 for r in card_layout(_PEOPLE, 1080, 1920).rows)


def test_faces_are_circles_boxes_that_are_square():
    for width, height in _SIZES:
        for row in card_layout(_PEOPLE, width, height).rows:
            assert row.face.width == row.face.height


@pytest.mark.parametrize(("width", "height"), [(384, 216), (216, 384)])
def test_a_frame_has_the_canvas_size_and_shows_text_once_faded_in(width, height):
    style = TitleStyle()
    # One face is real, one is not an image, the rest are missing: initials are drawn.
    faces = {"p0": _png("#3366CC"), "p1": b"not an image"}

    for card in _CARDS:
        layout = card_layout(card, width, height)
        early = render_card_frame(card, layout, 0.0, 3.0, style, faces)
        settled = render_card_frame(card, layout, 2.0, 3.0, style, faces)
        assert early.size == settled.size == (width, height)
        assert early.mode == "RGB"
        assert early.tobytes() != settled.tobytes()


def test_text_fades_in_and_out_over_four_tenths_of_a_second():
    assert text_alpha(0.0, 3.0) == 0.0
    assert text_alpha(0.2, 3.0) == pytest.approx(0.5)
    assert text_alpha(1.5, 3.0) == 1.0
    assert text_alpha(3.0, 3.0) == 0.0


def test_stills_are_saved_one_per_card(tmp_path):
    deck = RecapCardDeck(cards=[_TOTALS, _PEOPLE], faces={})

    paths = save_card_stills(deck, tmp_path, 384, 216, TitleStyle())

    assert [p.name for p in paths] == [
        "recap_card_totals_384x216.png",
        "recap_card_people_384x216.png",
    ]
    assert all(Image.open(p).size == (384, 216) for p in paths)


def test_a_card_encodes_to_a_clip_shaped_like_the_title_clips(tmp_path):
    import json
    import subprocess

    from immich_memories.recap.cards_render import render_card_video
    from immich_memories.titles.generator import TitleScreenConfig

    config = TitleScreenConfig(resolution_width=192, resolution_height=108, fps=10.0)

    screen = render_card_video(
        _TOTALS, tmp_path / "card.mp4", config=config, style=TitleStyle(), faces={}, duration=1.0
    )

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(screen.path)],
        capture_output=True,
        check=True,
    )
    streams = {s["codec_type"]: s for s in json.loads(probe.stdout)["streams"]}
    assert (streams["video"]["width"], streams["video"]["height"]) == (192, 108)
    assert streams["video"]["codec_name"] == "h264"
    assert streams["video"]["pix_fmt"] == "yuv420p"
    assert streams["video"]["r_frame_rate"] == "10/1"
    assert streams["audio"]["codec_name"] == "aac"
    assert screen.duration == 1.0
    assert screen.screen_type == "totals"


def test_a_row_of_one_reads_singular() -> None:
    from immich_memories.recap.cards_render import _row_texts

    card = RecapCard("people", "Most photographed", (CardRow("Sam", 1),), unit="pictures")

    assert _row_texts(card, card.rows[0], 1, "list") == ("Sam", "1 picture")
    assert _row_texts(card, card.rows[0], 2, "list") == ("Sam", "2 pictures")
