"""Focused tests for lib/caption_readability.py (Phase 2 premium captions).

Pixel checks run on in-memory composites (fast, deterministic); one
integration test exercises the full burn + validate + export-gate path
with a tiny locally generated FFmpeg clip.
"""

import json
import subprocess

import numpy as np
import pytest
from PIL import Image

import lib.caption_readability as readability
from lib.caption_readability import (
    CaptionReadabilityError,
    _check_safe_area,
    _count_text_line_groups,
    assert_export_readable,
    check_frame,
    validate_captioned_video,
)
from lib.caption_render import burn_captions, render_caption_overlay
from lib.caption_settings import CaptionSettings

PREVIEW_TEXT = "Faith rises when the heart agrees with the unchanging Word of God."


@pytest.fixture(scope="module")
def style():
    return CaptionSettings().resolved(1920, 1080)


def _composite(style, background: Image.Image) -> Image.Image:
    overlay, _ = render_caption_overlay(PREVIEW_TEXT, style)
    return Image.alpha_composite(background.convert("RGBA"), overlay).convert("RGB")


def _noise_background() -> Image.Image:
    rng = np.random.default_rng(7)  # deterministic busy background
    arr = rng.integers(0, 256, size=(1080, 1920, 3), dtype=np.uint8)
    return Image.fromarray(arr, "RGB")


@pytest.mark.parametrize("bg_color", [(245, 245, 240), (8, 8, 10)])
def test_passes_on_light_and_dark_backgrounds(style, bg_color):
    frame = _composite(style, Image.new("RGB", (1920, 1080), bg_color))
    result = check_frame(frame, PREVIEW_TEXT, style)
    assert result["passed"], result["reason"]
    assert result["metrics"]["contrast_ratio"] >= readability.MIN_CONTRAST_RATIO


def test_passes_on_busy_background(style):
    result = check_frame(_composite(style, _noise_background()), PREVIEW_TEXT, style)
    assert result["passed"], result["reason"]
    assert 0 < result["metrics"]["rendered_lines"] <= style["max_lines"]


def test_fails_without_panel(style):
    frame = Image.new("RGB", (1920, 1080), (250, 250, 250))
    result = check_frame(frame, PREVIEW_TEXT, style)
    assert not result["passed"]
    assert not result["checks"]["panel_present"]
    assert "panel" in result["reason"]


def test_fails_with_weak_panel(style):
    weak = dict(style)
    weak["panel_rgba"] = (*style["panel_rgba"][:3], 40)  # nearly invisible
    frame = _composite(weak, Image.new("RGB", (1920, 1080), (245, 245, 240)))
    result = check_frame(frame, PREVIEW_TEXT, style)
    assert not result["passed"]
    assert result["reason"]


def test_line_group_counter_detects_three_lines():
    mask = np.zeros((100, 400), dtype=bool)
    for row_start in (10, 40, 70):
        mask[row_start:row_start + 12, 50:350] = True
    assert _count_text_line_groups(mask) == 3


def test_line_group_counter_ignores_speckle():
    mask = np.zeros((100, 400), dtype=bool)
    mask[20:34, 50:350] = True
    mask[60, 200] = True  # single stray pixel is not a line
    assert _count_text_line_groups(mask) == 1


def test_safe_area_rejects_reserved_band(style):
    lifted = dict(style)
    lifted["reserved_bottom"] = 200
    panel = (500, 800, 1420, 1080 - style["bottom_margin"])  # not lifted
    ok, reason = _check_safe_area(panel, lifted)
    assert not ok
    assert "reserved" in reason


def test_safe_area_rejects_edge_touching(style):
    ok, reason = _check_safe_area((4, 800, 900, 950), style)
    assert not ok
    assert "edge" in reason


def test_safe_area_accepts_compliant_panel(style):
    panel = (500, 800, 1420, 1080 - style["bottom_margin"])
    ok, reason = _check_safe_area(panel, style)
    assert ok and reason == ""


def test_assert_export_readable_reports_timestamp_and_reason():
    report = {
        "passed": False,
        "samples": [
            {"passed": True, "timestamp": 1.0, "reason": None},
            {"passed": False, "timestamp": 6.8,
             "reason": "text-to-panel contrast ratio 1.20 is below 4.5"},
        ],
    }
    with pytest.raises(CaptionReadabilityError, match=r"t=6\.8s.*contrast"):
        assert_export_readable(report)


@pytest.fixture(scope="module")
def tiny_clip(tmp_path_factory):
    path = tmp_path_factory.mktemp("clip") / "base.mp4"
    proc = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "color=c=0x808080:size=640x360:rate=30:duration=2",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
        capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stderr
    return path


def test_burn_validate_and_export(tiny_clip, tmp_path):
    cues = [{"start": 0.2, "end": 1.8, "text": "Faith rises."}]
    out = tmp_path / "captioned.mp4"
    result = burn_captions(tiny_clip, cues, CaptionSettings(), out)
    assert out.exists()
    report = result["readability"]
    assert report["passed"]
    assert report["samples"][0]["timestamp"] == 1.0
    # Independent re-validation of the exported file also passes.
    assert validate_captioned_video(out, cues, CaptionSettings())["passed"]


def test_gate_blocks_export_on_failure(tiny_clip, tmp_path, monkeypatch):
    monkeypatch.setattr(readability, "MIN_CONTRAST_RATIO", 1000.0)
    out = tmp_path / "blocked.mp4"
    with pytest.raises(CaptionReadabilityError, match="export blocked"):
        burn_captions(
            tiny_clip, [{"start": 0.2, "end": 1.8, "text": "Faith rises."}],
            CaptionSettings(), out,
        )
    assert not out.exists()  # final export was never written


# ---------------------------------------------------------------------------
# Production wiring: the normal video_compose export path uses the premium
# caption system by default and is blocked by the readability gate.
# ---------------------------------------------------------------------------

CUES = [{"index": 1, "start": 0.2, "end": 1.8, "text": "Faith rises."}]


def _write_cue_json(directory) -> "Path":
    path = directory / "subtitles.caption.json"
    path.write_text(json.dumps({"cues": CUES}), encoding="utf-8")
    return path


def _compose_inputs(tiny_clip, subtitle_path, output_path) -> dict:
    return {
        "operation": "compose",
        "edit_decisions": {
            "cuts": [{"source": str(tiny_clip), "in_seconds": 0.0,
                      "out_seconds": 2.0}],
            "metadata": {"compose_target": {"width": 640, "height": 360}},
        },
        "subtitle_path": str(subtitle_path),
        "output_path": str(output_path),
    }


def test_compose_defaults_to_premium_renderer(tiny_clip, tmp_path):
    """Normal export, no caption_settings.json anywhere: premium default."""
    from tools.video.video_compose import VideoCompose
    out = tmp_path / "renders" / "final.mp4"
    result = VideoCompose().execute(
        _compose_inputs(tiny_clip, _write_cue_json(tmp_path), out)
    )
    assert result.success, result.error
    assert result.data["caption_renderer"] == "premium"
    assert result.data["caption_preset"] == "premium_high_contrast"
    assert result.data["readability"]["passed"]
    assert out.exists()


def test_compose_consumes_project_caption_overrides(tiny_clip, tmp_path):
    """All six settings load from the project and change the burned pixels."""
    from tools.video.video_compose import VideoCompose
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    overrides = CaptionSettings(
        caption_preset="premium_high_contrast", caption_font_size=50,
        caption_max_lines=1, caption_bottom_margin=120,
        caption_panel_opacity=0.9, caption_safe_area_override=200,
    )
    overrides.save(tmp_path)
    out = tmp_path / "renders" / "final.mp4"
    result = VideoCompose().execute(
        _compose_inputs(tiny_clip, _write_cue_json(tmp_path), out)
    )
    assert result.success, result.error
    assert result.data["readability"]["passed"]
    # The safe-area override moved the panel: validating the same output
    # against plain defaults must fail, proving the overrides were consumed.
    assert validate_captioned_video(out, CUES, overrides)["passed"]
    assert not validate_captioned_video(out, CUES, CaptionSettings())["passed"]


def test_compose_blocked_export_leaves_no_output(tiny_clip, tmp_path, monkeypatch):
    from tools.video.video_compose import VideoCompose
    monkeypatch.setattr(readability, "MIN_CONTRAST_RATIO", 1000.0)
    out = tmp_path / "renders" / "final.mp4"
    result = VideoCompose().execute(
        _compose_inputs(tiny_clip, _write_cue_json(tmp_path), out)
    )
    assert not result.success
    assert "blocked" in result.error
    assert not out.exists()  # a failed gate never leaves a final output


def test_compose_premium_never_double_burns(tiny_clip, tmp_path, monkeypatch):
    """With .srt + sibling cue JSON, premium wins and no ASS layer is built."""
    from tools.video.video_compose import VideoCompose
    _write_cue_json(tmp_path)
    srt = tmp_path / "subtitles.srt"
    srt.write_text("1\n00:00:00,200 --> 00:00:01,800\nFaith rises.\n\n",
                   encoding="utf-8")

    def _no_ass(style):
        raise AssertionError("legacy ASS style must not be built on the premium path")

    monkeypatch.setattr(VideoCompose, "_build_subtitle_style",
                        staticmethod(_no_ass))
    out = tmp_path / "renders" / "final.mp4"
    result = VideoCompose().execute(_compose_inputs(tiny_clip, srt, out))
    assert result.success, result.error
    assert result.data["caption_renderer"] == "premium"
    assert out.exists()


def test_compose_legacy_ass_only_without_cue_data(tiny_clip, tmp_path):
    """No caption JSON at all: the narrow legacy ASS fallback still works."""
    from tools.video.video_compose import VideoCompose
    srt = tmp_path / "subtitles.srt"
    srt.write_text("1\n00:00:00,200 --> 00:00:01,800\nFaith rises.\n\n",
                   encoding="utf-8")
    out = tmp_path / "renders" / "final.mp4"
    result = VideoCompose().execute(_compose_inputs(tiny_clip, srt, out))
    assert result.success, result.error
    assert result.data["caption_renderer"] == "ass"
    assert out.exists()


def test_burn_subtitles_operation_routes_premium(tiny_clip, tmp_path):
    from tools.video.video_compose import VideoCompose
    out = tmp_path / "subtitled.mp4"
    result = VideoCompose().execute({
        "operation": "burn_subtitles",
        "input_path": str(tiny_clip),
        "subtitle_path": str(_write_cue_json(tmp_path)),
        "output_path": str(out),
    })
    assert result.success, result.error
    assert result.data["operation"] == "burn_subtitles"
    assert result.data["caption_renderer"] == "premium"
    assert result.data["readability"]["passed"]
    assert out.exists()
