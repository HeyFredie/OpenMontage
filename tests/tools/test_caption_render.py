"""Focused tests for lib/caption_render.py (Phase 2 premium captions)."""

import pytest

from lib.caption_render import (
    CaptionLayoutError,
    CaptionRenderError,
    layout_caption,
    load_caption_font,
    render_caption_overlay,
    wrap_caption_lines,
)
from lib.caption_settings import CaptionSettings

PREVIEW_TEXT = "Faith rises when the heart agrees with the unchanging Word of God."


@pytest.fixture(scope="module")
def style():
    return CaptionSettings().resolved(1920, 1080)


@pytest.fixture(scope="module")
def font(style):
    return load_caption_font(style)


def test_font_missing_raises(style):
    broken = dict(style)
    broken["font_candidates"] = ["no-such-font-xyz.ttf"]
    with pytest.raises(CaptionRenderError, match="No usable caption font"):
        load_caption_font(broken)


def test_wrap_short_text_single_line(style, font):
    assert wrap_caption_lines("Faith rises.", font, style["max_text_width"]) == [
        "Faith rises."
    ]


def test_wrap_respects_max_width(style, font):
    lines = wrap_caption_lines(PREVIEW_TEXT * 2, font, style["max_text_width"])
    assert len(lines) >= 2
    for line in lines:
        assert font.getlength(line) <= style["max_text_width"]


def test_wrap_empty_text_raises(style, font):
    with pytest.raises(CaptionLayoutError, match="empty"):
        wrap_caption_lines("   ", font, style["max_text_width"])


def test_layout_centered_horizontally(style):
    layout = layout_caption(PREVIEW_TEXT, style)
    x0, _, x1, _ = layout["panel"]
    center = (x0 + x1) / 2
    assert abs(center - style["width"] / 2) <= 1
    assert len(layout["lines"]) <= style["max_lines"]


def test_layout_respects_bottom_margin(style):
    _, _, _, y1 = layout_caption(PREVIEW_TEXT, style)["panel"]
    assert y1 == 1080 - style["bottom_margin"]


def test_layout_safe_area_override_lifts_caption():
    lifted = CaptionSettings(caption_safe_area_override=200).resolved(1920, 1080)
    _, _, _, y1 = layout_caption(PREVIEW_TEXT, lifted)["panel"]
    assert y1 == 1080 - lifted["bottom_margin"] - 200


def test_layout_rejects_more_than_two_lines(style):
    with pytest.raises(CaptionLayoutError, match="lines"):
        layout_caption(PREVIEW_TEXT * 4, style)


def test_overlay_panel_is_semi_transparent_dark(style):
    overlay, layout = render_caption_overlay(PREVIEW_TEXT, style)
    x0, y0, x1, _ = layout["panel"]
    # Top-center of the panel: inside the fill, above the text.
    r, g, b, a = overlay.getpixel(((x0 + x1) // 2, y0 + style["pad_y"] // 2))
    assert (r, g, b) == style["panel_rgba"][:3]
    assert a == style["panel_rgba"][3]
    assert 0 < a < 255


def test_overlay_contains_white_text_pixels(style):
    import numpy as np
    overlay, layout = render_caption_overlay(PREVIEW_TEXT, style)
    x0, y0, x1, y1 = layout["panel"]
    crop = np.asarray(overlay.crop((x0, y0, x1, y1)).convert("RGB"))
    assert (crop >= 250).all(axis=-1).any()


def test_overlay_never_touches_frame_edges(style):
    import numpy as np
    overlay, _ = render_caption_overlay(PREVIEW_TEXT, style)
    alpha = np.asarray(overlay.getchannel("A"))
    assert alpha[0, :].max() == 0 and alpha[-1, :].max() == 0
    assert alpha[:, 0].max() == 0 and alpha[:, -1].max() == 0
