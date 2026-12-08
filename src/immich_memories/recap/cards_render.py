"""Draw the stats cards and encode them as title clips.

Each frame is drawn with PIL over the style's still background and piped to FFmpeg as raw
rgb24. The encode uses the same plan, colour filter and silent audio as `titles.cpu_video`, so
a card concatenates with the other title clips.
"""

from __future__ import annotations

import io
import logging
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image, ImageChops, ImageDraw, ImageFont

from immich_memories.processing.ffmpeg_threads import with_cpu_threads
from immich_memories.processing.hardware_encode import apply_hardware_encode
from immich_memories.recap.cards import CardRow, RecapCard, RecapCardDeck, count_up
from immich_memories.recap.cards_layout import Box, CardLayout, card_layout
from immich_memories.titles.backgrounds import create_background_for_style
from immich_memories.titles.encoding import title_color_filter, title_encoder_args
from immich_memories.titles.ffmpeg_pipe import StderrDrain
from immich_memories.titles.font_chain import title_font
from immich_memories.titles.fonts import get_font_path
from immich_memories.titles.generator import GeneratedScreen, TitleScreenConfig
from immich_memories.titles.styles import TitleStyle

if TYPE_CHECKING:
    from immich_memories.titles.generator import TitleScreenGenerator

logger = logging.getLogger(__name__)

CARD_SECONDS = 3.0
_FADE_SECONDS = 0.4
_SYSTEM_FONTS = (
    "/System/Library/Fonts/SFNSDisplay.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:\\Windows\\Fonts\\arial.ttf",
)


@lru_cache(maxsize=64)
def _font(family: str, size: int, bold: bool) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = get_font_path(family, "Bold" if bold else "Medium") or get_font_path(family, "Regular")
    if path is not None and path.exists():
        return title_font(path, size, bold=bold)
    for candidate in _SYSTEM_FONTS:
        if Path(candidate).exists():
            return title_font(candidate, size, bold=bold)
    return ImageFont.load_default(size)


def _fitted_font(family: str, text: str, size: int, width: int, bold: bool):
    """The font at `size`, shrunk until the text fits `width`."""
    while size > 8:
        font = _font(family, size, bold)
        if font.getlength(text) <= width:
            return font
        size = int(size * 0.92)
    return _font(family, 8, bold)


def text_alpha(t: float, duration: float) -> float:
    """0 to 1 over the first 0.4 s, back to 0 over the last 0.4 s."""
    return max(0.0, min(1.0, t / _FADE_SECONDS, (duration - t) / _FADE_SECONDS))


def _draw_text(
    draw: ImageDraw.ImageDraw, box: Box, text: str, style: TitleStyle, size: int, *, bold: bool,
    anchor: str = "m",
) -> None:  # fmt: skip
    font = _fitted_font(style.font_family, text, size, box.width, bold)
    x = {"l": box.x0, "m": (box.x0 + box.x1) // 2, "r": box.x1}[anchor]
    draw.text(
        (x, (box.y0 + box.y1) // 2), text, font=font, fill=style.text_color, anchor=f"{anchor}m"
    )


@lru_cache(maxsize=32)
def _face_circle(data: bytes, diameter: int) -> Image.Image:
    face = Image.open(io.BytesIO(data)).convert("RGB")
    side = min(face.size)
    left, top = (face.width - side) // 2, (face.height - side) // 2
    face = face.crop((left, top, left + side, top + side)).resize((diameter, diameter))
    mask = Image.new("L", (diameter * 4, diameter * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, diameter * 4 - 1, diameter * 4 - 1), fill=255)
    out = face.convert("RGBA")
    out.putalpha(mask.resize((diameter, diameter), Image.Resampling.LANCZOS))
    return out


def _initial_circle(name: str, box: Box, style: TitleStyle, layer: Image.Image) -> None:
    draw = ImageDraw.Draw(layer)
    draw.ellipse((box.x0, box.y0, box.x1 - 1, box.y1 - 1), fill=style.accent_color)
    letter = (name.strip()[:1] or "?").upper()
    font = _font(style.font_family, int(box.height * 0.5), True)
    draw.text(
        ((box.x0 + box.x1) // 2, (box.y0 + box.y1) // 2), letter, font=font,
        fill=style.text_color, anchor="mm",
    )  # fmt: skip


def _draw_face(layer: Image.Image, row: CardRow, box: Box, style: TitleStyle, faces) -> None:
    data = faces.get(row.person_id or "")
    if data:
        try:
            layer.alpha_composite(_face_circle(data, box.width), (box.x0, box.y0))
            return
        except OSError:
            logger.warning("A face for a recap card could not be read; drawing an initial")
    _initial_circle(row.label, box, style, layer)


def _row_texts(card: RecapCard, row: CardRow, shown: int, style_kind: str) -> tuple[str, str]:
    if style_kind == "big":
        return f"{shown:,}", row.label
    # The card's unit is a plural English noun ("pictures"); one of it reads singular.
    unit = card.unit[:-1] if shown == 1 and card.unit.endswith("s") else card.unit
    return row.label, f"{shown:,} {unit}".strip()


def _draw_card(
    layer: Image.Image, card: RecapCard, layout: CardLayout, t: float, duration: float,
    style: TitleStyle, faces: dict[str, bytes],
) -> None:  # fmt: skip
    draw = ImageDraw.Draw(layer)
    _draw_text(draw, layout.heading, card.heading, style, layout.heading_size, bold=True)
    for row, spot in zip(card.rows, layout.rows, strict=True):
        shown = count_up(row.value, t, duration)
        first, second = _row_texts(card, row, shown, layout.style)
        if layout.style == "big":
            _draw_text(draw, spot.value, first, style, layout.value_size, bold=True)
            _draw_text(draw, spot.label, second, style, layout.label_size, bold=False)
            continue
        if spot.face is not None:
            _draw_face(layer, row, spot.face, style, faces)
        anchor = "m" if layout.style == "faces" else "l"
        _draw_text(draw, spot.label, first, style, layout.label_size, bold=True, anchor=anchor)
        value_anchor = "m" if layout.style == "faces" else "r"
        _draw_text(
            draw, spot.value, second, style, layout.value_size, bold=False, anchor=value_anchor
        )
    if card.caption and layout.caption:
        _draw_text(draw, layout.caption, card.caption, style, layout.label_size, bold=False)


def card_background(width: int, height: int, style: TitleStyle) -> Image.Image:
    return create_background_for_style(
        width, height, style.background_type, style.background_colors, style.background_angle
    ).convert("RGB")


def render_card_frame(
    card: RecapCard, layout: CardLayout, t: float, duration: float, style: TitleStyle,
    faces: dict[str, bytes], background: Image.Image | None = None,
) -> Image.Image:  # fmt: skip
    """One RGB frame of a card, t seconds in; pass `background` to reuse it across frames."""
    base = (background or card_background(layout.width, layout.height, style)).convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    _draw_card(layer, card, layout, t, duration, style, faces)
    fade = int(255 * text_alpha(t, duration))
    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), Image.new("L", base.size, fade)))
    return Image.alpha_composite(base, layer).convert("RGB")


def _encode_command(config: TitleScreenConfig, width: int, height: int, duration: float, out: Path):
    plan, fps = config.encoding_plan, config.fps
    graph = f"[0:v]format=rgb24,{title_color_filter(plan)}[video]"
    cmd = [
        "ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
        "-r", str(fps), "-i", "-", "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={duration}",
        "-filter_complex", graph, "-map", "[video]", "-map", "1:a",
        *title_encoder_args(plan), "-c:a", "aac", "-b:a", "128k",
        "-t", str(duration), "-r", str(fps), "-movflags", "+faststart", str(out),
    ]  # fmt: skip
    return with_cpu_threads(
        apply_hardware_encode(cmd, pixel_format=plan.pixel_format, video_label="video")
    )


def render_card_video(
    card: RecapCard, output_path: Path, *, config: TitleScreenConfig, style: TitleStyle,
    faces: dict[str, bytes], duration: float = CARD_SECONDS,
) -> GeneratedScreen:  # fmt: skip
    """Encode a card as a title-compatible clip: same codec, pixel format, fps and silent audio."""
    width, height = config.output_resolution
    layout = card_layout(card, width, height)
    background = card_background(width, height, style)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        _encode_command(config, width, height, duration, output_path),
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )  # fmt: skip
    drain = StderrDrain(proc).start()
    assert proc.stdin is not None
    try:
        for index in range(int(duration * config.fps)):
            frame = render_card_frame(
                card, layout, index / config.fps, duration, style, faces, background
            )
            proc.stdin.write(frame.tobytes())
    except BrokenPipeError:
        logger.warning("FFmpeg closed the pipe early while encoding a recap card")
    finally:
        try:
            proc.stdin.close()
        except BrokenPipeError:
            pass
        returncode = proc.wait()
        tail = drain.stop()
    if returncode:
        raise RuntimeError(f"Recap card encode failed: {tail[-2000:]}")
    return GeneratedScreen(path=output_path, duration=duration, screen_type=card.kind)


def render_recap_cards(
    deck: RecapCardDeck, generator: TitleScreenGenerator
) -> list[GeneratedScreen]:
    """Encode every card of the deck into the generator's output folder."""
    config = generator.config
    return [
        render_card_video(
            card,
            generator.output_dir / f"recap_card_{card.kind}{config.output_suffix}",
            config=config,
            style=generator.style,
            faces=deck.faces,
        )
        for card in deck.cards
    ]


def save_card_stills(
    deck: RecapCardDeck, out_dir: Path, width: int, height: int, style: TitleStyle
) -> list[Path]:
    """Save each card's settled frame as a PNG, for a look at the design."""
    out_dir.mkdir(parents=True, exist_ok=True)
    background = card_background(width, height, style)
    paths = []
    for card in deck.cards:
        frame = render_card_frame(
            card, card_layout(card, width, height), CARD_SECONDS * 0.75, CARD_SECONDS, style,
            deck.faces, background,
        )  # fmt: skip
        paths.append(out_dir / f"recap_card_{card.kind}_{width}x{height}.png")
        frame.save(paths[-1])
    return paths
