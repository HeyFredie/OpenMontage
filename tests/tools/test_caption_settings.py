"""Focused tests for lib/caption_settings.py (Phase 2 premium captions)."""

import pytest

from lib.caption_settings import (
    CAPTION_PRESETS,
    DEFAULT_CAPTION_PRESET,
    CaptionSettings,
    CaptionSettingsError,
)


def test_default_preset_is_premium_high_contrast():
    assert DEFAULT_CAPTION_PRESET == "premium_high_contrast"
    assert CaptionSettings().caption_preset == "premium_high_contrast"
    assert "premium_high_contrast" in CAPTION_PRESETS


def test_defaults_validate():
    s = CaptionSettings().validate()
    assert s.caption_max_lines == 2


def test_preset_encodes_premium_high_contrast_look():
    p = CAPTION_PRESETS["premium_high_contrast"]
    assert p["text_color"] == (255, 255, 255)          # white text
    assert max(p["outline_color"]) < 40                # strong dark outline
    assert max(p["panel_color"]) < 40                  # dark panel
    assert 0.55 <= p["panel_opacity"] < 1.0            # semi-transparent
    assert p["corner_radius"] > 0                      # rounded
    assert p["pad_x"] >= 32 and p["pad_y"] >= 16       # generous padding
    assert p["max_lines"] == 2


def test_unknown_preset_rejected():
    with pytest.raises(CaptionSettingsError, match="Unknown caption_preset"):
        CaptionSettings(caption_preset="neon_rainbow").validate()


@pytest.mark.parametrize("size", [10, 100])
def test_font_size_bounds(size):
    with pytest.raises(CaptionSettingsError, match="caption_font_size"):
        CaptionSettings(caption_font_size=size).validate()


@pytest.mark.parametrize("lines", [0, 3])
def test_max_lines_limited_to_two(lines):
    with pytest.raises(CaptionSettingsError, match="caption_max_lines"):
        CaptionSettings(caption_max_lines=lines).validate()


@pytest.mark.parametrize("opacity", [0.2, 1.0])
def test_panel_opacity_bounds(opacity):
    with pytest.raises(CaptionSettingsError, match="caption_panel_opacity"):
        CaptionSettings(caption_panel_opacity=opacity).validate()


@pytest.mark.parametrize("margin", [10, 500])
def test_bottom_margin_bounds(margin):
    with pytest.raises(CaptionSettingsError, match="caption_bottom_margin"):
        CaptionSettings(caption_bottom_margin=margin).validate()


@pytest.mark.parametrize("reserved", [-5, 900])
def test_safe_area_override_bounds(reserved):
    with pytest.raises(CaptionSettingsError, match="caption_safe_area_override"):
        CaptionSettings(caption_safe_area_override=reserved).validate()


def test_save_load_roundtrip(tmp_path):
    s = CaptionSettings(caption_font_size=50, caption_panel_opacity=0.9,
                        caption_safe_area_override=200)
    s.save(tmp_path)
    assert CaptionSettings.load(tmp_path) == s


def test_load_missing_file_returns_defaults(tmp_path):
    assert CaptionSettings.load(tmp_path) == CaptionSettings()


def test_load_unknown_key_errors(tmp_path):
    (tmp_path / "caption_settings.json").write_text(
        '{"caption_preset": "premium_high_contrast", "branding_logo": "x.png"}',
        encoding="utf-8",
    )
    with pytest.raises(CaptionSettingsError, match="Unknown caption settings key"):
        CaptionSettings.load(tmp_path)


def test_resolved_scales_with_height():
    full = CaptionSettings().resolved(1920, 1080)
    small = CaptionSettings().resolved(1280, 720)
    assert full["font_px"] == 44
    assert small["font_px"] == round(44 * 720 / 1080)
    assert small["bottom_margin"] == round(96 * 720 / 1080)


def test_resolved_applies_overrides():
    s = CaptionSettings(caption_font_size=50, caption_bottom_margin=120,
                        caption_panel_opacity=0.9, caption_safe_area_override=200)
    style = s.resolved(1920, 1080)
    assert style["font_px"] == 50
    assert style["bottom_margin"] == 120
    assert style["panel_rgba"][3] == round(0.9 * 255)
    assert style["reserved_bottom"] == 200


def test_resolved_no_override_has_no_reserved_band():
    assert CaptionSettings().resolved(1920, 1080)["reserved_bottom"] == 0


def test_resolved_text_width_leaves_edge_margins():
    style = CaptionSettings().resolved(1920, 1080)
    assert style["max_text_width"] == 1920 - 2 * (style["edge_margin"] + style["pad_x"])
    assert style["max_text_width"] > 0
