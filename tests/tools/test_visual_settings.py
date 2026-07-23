"""Focused tests for the cinematic_ministry visual preset (Phase 3A).

Unit tests cover settings, mapping precedence, and preset application.
A session-scoped fixture performs ONE 1920x1080 render through the actual
production entry point (VideoCompose.execute operation="render") — it is
both the integration proof and the human-review sample. Frame assertions
are OCR-free pixel checks, as in the Phase 2 readability suite.
"""

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from lib.visual_settings import (
    VisualSettings,
    VisualSettingsError,
    map_cuts_for_preset,
)
from tools.video.video_compose import VideoCompose

REPO = Path(__file__).resolve().parents[2]
SAMPLE_PROJECT = REPO / "projects" / "cinematic-ministry-test"
SCRIPTURE = "“Faith rises when the heart agrees — the unchanging Word of God.”"


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def test_defaults_are_legacy_no_preset():
    s = VisualSettings().validate()
    assert s.visual_preset is None and not s.is_active


def test_preset_activates_with_defaults():
    s = VisualSettings(visual_preset="cinematic_ministry").validate()
    assert s.is_active
    assert s.accent_color == "#C9A227"  # restrained warm gold
    assert s.transition_style == "fade_through_background"


def test_unknown_preset_rejected():
    with pytest.raises(VisualSettingsError, match="Unknown visual_preset"):
        VisualSettings(visual_preset="vaporwave").validate()


@pytest.mark.parametrize("field,value", [
    ("primary_color", "navy"), ("accent_color", "#GG0000"),
])
def test_bad_hex_rejected(field, value):
    with pytest.raises(VisualSettingsError, match="hex color"):
        VisualSettings(**{field: value}).validate()


def test_bad_transition_style_rejected():
    with pytest.raises(VisualSettingsError, match="transition_style"):
        VisualSettings(transition_style="crossfade").validate()


@pytest.mark.parametrize("duration", [0.1, 2.0])
def test_transition_duration_bounds(duration):
    with pytest.raises(VisualSettingsError, match="transition_duration"):
        VisualSettings(transition_duration=duration).validate()


def test_bad_logo_placement_rejected():
    with pytest.raises(VisualSettingsError, match="logo_placement"):
        VisualSettings(logo_placement="everywhere").validate()


def test_save_load_roundtrip(tmp_path):
    s = VisualSettings(
        visual_preset="cinematic_ministry", primary_color="#101820",
        accent_color="#AA8833", heading_font="Georgia, serif",
        body_font="Verdana, sans-serif", transition_style="soft_rise",
        transition_duration=0.8, ministry_name="Test Ministry",
        ministry_logo="assets/logo.png", logo_placement="corner",
        title_primary="T1", title_secondary="T2",
        closing_primary="C1", closing_secondary="C2",
    )
    s.save(tmp_path)
    assert VisualSettings.load(tmp_path) == s


def test_load_missing_file_returns_defaults(tmp_path):
    assert VisualSettings.load(tmp_path) == VisualSettings()


def test_load_unknown_key_errors(tmp_path):
    (tmp_path / "visual_settings.json").write_text(
        '{"visual_preset": "cinematic_ministry", "lower_third": true}',
        encoding="utf-8",
    )
    with pytest.raises(VisualSettingsError, match="Unknown visual settings key"):
        VisualSettings.load(tmp_path)


def test_theme_config_defaults():
    theme = VisualSettings(visual_preset="cinematic_ministry").theme_config()
    assert theme["accentColor"] == "#C9A227"
    assert "serif" in theme["headingFont"]
    assert theme["transitionDuration"] == 0.6


def test_ministry_props_omits_empty_logo():
    props = VisualSettings(visual_preset="cinematic_ministry").ministry_props()
    assert "logo" not in props
    assert props["transitionStyle"] == "fade_through_background"


# ---------------------------------------------------------------------------
# Semantic mapping precedence
# ---------------------------------------------------------------------------

def _cut(i, ctype, **extra):
    return {"id": f"c{i}", "type": ctype, "in_seconds": float(i),
            "out_seconds": float(i + 1), "source": "", **extra}


def test_mapping_single_eligible_is_title_only():
    out = map_cuts_for_preset([_cut(0, "text_card", text="Hello")])
    assert out[0]["type"] == "ministry_title"


def test_mapping_two_eligible_title_and_closing():
    out = map_cuts_for_preset([_cut(0, "text_card"), _cut(1, "hero_title")])
    assert [c["type"] for c in out] == ["ministry_title", "ministry_closing"]


def test_mapping_several_eligible():
    out = map_cuts_for_preset([_cut(i, "text_card") for i in range(4)])
    assert [c["type"] for c in out] == [
        "ministry_title", "ministry_section", "ministry_section",
        "ministry_closing",
    ]


def test_mapping_end_tag_takes_closing():
    out = map_cuts_for_preset([
        _cut(0, "text_card"), _cut(1, "text_card"), _cut(2, "end_tag"),
    ])
    assert [c["type"] for c in out] == [
        "ministry_title", "ministry_section", "ministry_closing",
    ]


def test_mapping_reference_becomes_scripture():
    out = map_cuts_for_preset([
        _cut(0, "text_card"),
        _cut(1, "text_card", reference="Hebrews 11:1"),
        _cut(2, "text_card"),
    ])
    assert [c["type"] for c in out] == [
        "ministry_title", "ministry_scripture", "ministry_closing",
    ]


def test_mapping_explicit_ministry_types_retained():
    out = map_cuts_for_preset([
        _cut(0, "ministry_closing"), _cut(1, "text_card"),
    ])
    # Explicit closing exists → the lone eligible text becomes the title.
    assert [c["type"] for c in out] == ["ministry_closing", "ministry_title"]


def test_mapping_leaves_other_types_and_timing_untouched():
    cuts = [_cut(0, "bar_chart"), _cut(1, "text_card"),
            _cut(2, "terminal_scene")]
    out = map_cuts_for_preset(cuts)
    assert out[0]["type"] == "bar_chart" and out[2]["type"] == "terminal_scene"
    for before, after in zip(cuts, out):
        assert after["in_seconds"] == before["in_seconds"]
        assert after["out_seconds"] == before["out_seconds"]


# ---------------------------------------------------------------------------
# _apply_visual_preset (production props stage)
# ---------------------------------------------------------------------------

def test_apply_no_preset_is_legacy_passthrough(tmp_path):
    props = {"cuts": [_cut(0, "text_card", text="x")], "renderer_family": "explainer-data"}
    out, err = VideoCompose()._apply_visual_preset(
        dict(props), tmp_path / "renders" / "out.mp4"
    )
    assert err is None
    assert out == props  # untouched: no theme, no ministry, no mapping


def test_apply_preset_only_activation_without_settings_file(tmp_path):
    props = {"visual_preset": "cinematic_ministry",
             "cuts": [_cut(0, "text_card", text="x")]}
    out, err = VideoCompose()._apply_visual_preset(
        props, tmp_path / "renders" / "out.mp4"
    )
    assert err is None
    assert out["themeConfig"]["accentColor"] == "#C9A227"
    assert out["ministry"]["preset"] == "cinematic_ministry"
    assert out["cuts"][0]["type"] == "ministry_title"


def test_apply_consumes_project_overrides(tmp_path):
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    VisualSettings(visual_preset="cinematic_ministry", accent_color="#AA8833",
                   ministry_name="Grace Chapel",
                   transition_style="soft_rise").save(tmp_path)
    out, err = VideoCompose()._apply_visual_preset(
        {"cuts": []}, tmp_path / "renders" / "out.mp4"
    )
    assert err is None
    assert out["themeConfig"]["accentColor"] == "#AA8833"
    assert out["ministry"]["name"] == "Grace Chapel"
    assert out["ministry"]["transitionStyle"] == "soft_rise"


def test_apply_explicit_theme_config_wins(tmp_path):
    props = {"visual_preset": "cinematic_ministry", "cuts": [],
             "themeConfig": {"accentColor": "#FF00FF"}}
    out, _ = VideoCompose()._apply_visual_preset(
        props, tmp_path / "renders" / "out.mp4"
    )
    assert out["themeConfig"]["accentColor"] == "#FF00FF"
    assert out["themeConfig"]["backgroundColor"] == "#0D1321"  # preset fills rest


def test_apply_missing_logo_is_dropped(tmp_path):
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    VisualSettings(visual_preset="cinematic_ministry",
                   ministry_logo="assets/nope.png").save(tmp_path)
    out, err = VideoCompose()._apply_visual_preset(
        {"cuts": []}, tmp_path / "renders" / "out.mp4"
    )
    assert err is None
    assert "logo" not in out["ministry"]  # optional, never required


def test_apply_existing_logo_becomes_data_uri(tmp_path):
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    (tmp_path / "assets").mkdir()
    Image.new("RGB", (10, 10), (200, 160, 40)).save(tmp_path / "assets" / "logo.png")
    VisualSettings(visual_preset="cinematic_ministry",
                   ministry_logo="assets/logo.png").save(tmp_path)
    out, _ = VideoCompose()._apply_visual_preset(
        {"cuts": []}, tmp_path / "renders" / "out.mp4"
    )
    assert out["ministry"]["logo"].startswith("data:image/png;base64,")


def test_apply_invalid_settings_surface_error(tmp_path):
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    (tmp_path / "visual_settings.json").write_text(
        '{"visual_preset": "cinematic_ministry", "accent_color": "gold"}',
        encoding="utf-8",
    )
    _, err = VideoCompose()._apply_visual_preset(
        {"cuts": []}, tmp_path / "renders" / "out.mp4"
    )
    assert err is not None and not err.success
    assert "visual settings" in err.error


# ---------------------------------------------------------------------------
# Production render fixture — the 1920x1080 human-review sample
# ---------------------------------------------------------------------------

CUTS = [
    {"id": "c1", "source": "", "type": "text_card", "in_seconds": 0.0,
     "out_seconds": 3.4, "text": "A Light in the City",
     "subtitle": "Walking in faith together"},
    {"id": "c2", "source": "", "type": "text_card", "in_seconds": 3.4,
     "out_seconds": 7.4, "text": SCRIPTURE, "reference": "Hebrews 11:1",
     "transition_style": "soft_rise"},
    {"id": "c3", "source": "", "type": "text_card", "in_seconds": 7.4,
     "out_seconds": 10.4, "text": "The Word Endures",
     "subtitle": "Season after season"},
    {"id": "c4", "source": "", "type": "text_card", "in_seconds": 10.4,
     "out_seconds": 13.2, "text": "Be Still and Know",
     "subtitle": "Sundays at 10"},
]


def _make_placeholder_logo(path: Path) -> None:
    img = Image.new("RGBA", (360, 240), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((6, 6, 354, 234), radius=28,
                           outline=(201, 162, 39, 255), width=10)
    draw.line((180, 50, 180, 190), fill=(201, 162, 39, 255), width=16)
    draw.line((120, 100, 240, 100), fill=(201, 162, 39, 255), width=16)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


@pytest.fixture(scope="module")
def sample_render():
    """One real production render: execute(operation='render'), 1920x1080."""
    (SAMPLE_PROJECT / "renders").mkdir(parents=True, exist_ok=True)
    (SAMPLE_PROJECT / "project.json").write_text("{}", encoding="utf-8")
    _make_placeholder_logo(SAMPLE_PROJECT / "assets" / "logo.png")
    VisualSettings(
        visual_preset="cinematic_ministry",
        ministry_name="Be Still & Know Ministries",
        ministry_logo="assets/logo.png",
        logo_placement="corner",  # cards must render without a card logo
    ).save(SAMPLE_PROJECT)

    output = SAMPLE_PROJECT / "renders" / "cinematic-ministry-sample.mp4"
    result = VideoCompose().execute({
        "operation": "render",
        "edit_decisions": {
            "render_runtime": "remotion",
            "renderer_family": "explainer-data",
            "cuts": [dict(c) for c in CUTS],
        },
        "asset_manifest": {"assets": []},
        "output_path": str(output),
        "remotion_timeout_ms": 180000,
    })
    assert result.success, f"production render failed: {result.error}"
    return {"result": result, "output": output}


def _frame(video: Path, t: float, cache={}) -> np.ndarray:
    key = (str(video), t)
    if key not in cache:
        png = video.parent / f"_test_frame_{t:.2f}.png"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.3f}", "-i",
             str(video), "-frames:v", "1", str(png)],
            check=True, capture_output=True,
        )
        cache[key] = np.asarray(Image.open(png).convert("RGB"), dtype=np.float64)
        png.unlink()
    return cache[key]


def _luma(arr):
    return 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]


def _gold_mask(arr):
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    return (r > 130) & (g > 90) & (b < 120) & (r > b + 40) & (g > b + 20)


def _bright_bbox(arr, thresh=140):
    ys, xs = np.nonzero(_luma(arr) >= thresh)
    assert len(xs), "no bright content pixels found"
    return xs.min(), xs.max(), ys.min(), ys.max(), ys.mean()


def test_sample_is_production_rendered_1080p(sample_render):
    assert sample_render["output"].exists()
    assert sample_render["result"].data.get("visual_preset") == "cinematic_ministry"
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height", "-of", "csv=p=0", str(sample_render["output"])],
        capture_output=True, text=True, check=True,
    ).stdout.strip().splitlines()[0]
    assert probe.startswith("1920,1080")


def test_final_duration_unchanged(sample_render):
    # Existing composition behavior: duration = last cut end + 1s tail.
    # The preset must not alter it.
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(sample_render["output"])],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert abs(float(out) - (13.2 + 1.0)) < 0.15


def test_title_card_renders_with_gold_accent(sample_render):
    frame = _frame(sample_render["output"], 1.7)
    x0, x1, y0, y1, _ = _bright_bbox(frame)
    assert _gold_mask(frame).sum() > 500  # gold rule / eyebrow present
    assert x0 >= 60 and x1 <= 1860 and y0 >= 20 and y1 <= 1060  # no clipping


def test_scripture_card_unicode_and_safe_margins(sample_render):
    frame = _frame(sample_render["output"], 5.6)
    x0, x1, y0, y1, _ = _bright_bbox(frame)
    assert x0 >= 100 and x1 <= 1820  # wrapped inside horizontal safe margins
    assert y0 >= 80 and y1 <= 1000
    assert _gold_mask(frame).sum() > 200  # gold reference line present


def test_section_and_closing_cards_render(sample_render):
    for t in (8.9, 12.0):
        frame = _frame(sample_render["output"], t)
        assert (_luma(frame) >= 140).sum() > 2000, f"no card content at t={t}"
        assert _gold_mask(frame).sum() > 200


def _dim_gold_mask(arr):
    # Hue-based: catches the corner mark at its restrained 0.55 opacity.
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    return (r > 80) & (r > b + 40) & (g > b + 25)


def test_corner_mark_present_within_margin(sample_render):
    frame = _frame(sample_render["output"], 8.9)
    corner = frame[20:170, 1650:1900]
    assert _dim_gold_mask(corner).sum() > 150  # logo strokes visible
    top_left = frame[20:170, 20:270]
    assert _dim_gold_mask(top_left).sum() < 50  # only the top-right carries it


def test_fade_through_background_at_boundary(sample_render):
    boundary = _frame(sample_render["output"], 7.43)  # first frames of c3
    mid = _frame(sample_render["output"], 8.9)
    bright_boundary = (_luma(boundary) >= 140).sum()
    bright_mid = (_luma(mid) >= 140).sum()
    assert bright_boundary < bright_mid * 0.25  # scene fades in from background


def test_soft_rise_lifts_scripture_content(sample_render):
    early = _frame(sample_render["output"], 3.7)  # mid-entrance, offset down
    settled = _frame(sample_render["output"], 5.6)
    *_, early_cy = _bright_bbox(early, thresh=110)
    *_, settled_cy = _bright_bbox(settled, thresh=110)
    assert early_cy > settled_cy + 5  # content rises into place
