"""Focused tests for Phase 3B1 — motion, atmosphere, and lower thirds.

Two module-scoped fixtures each perform ONE real production render via
VideoCompose.execute(operation="render"): the 1920x1080 human-review
sample (with a Phase 2 caption burned once via the production
burn_subtitles path), and a six-direction motion fixture. Determinism is
proven on directly rendered Remotion still frames (PNG pixels), never on
encoded MP4 bytes.
"""

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from lib.scene_background import SceneBackground, SceneBackgroundError
from lib.visual_settings import VisualSettings, VisualSettingsError
from tools.video.video_compose import VideoCompose

REPO = Path(__file__).resolve().parents[2]
PROJECT = REPO / "projects" / "cinematic-ministry-motion-test"
COMPOSER = REPO / "remotion-composer"
CAPTION_TEXT = "Faith rises when the heart agrees with the unchanging Word of God."


# ---------------------------------------------------------------------------
# Settings (additive, backward compatible)
# ---------------------------------------------------------------------------

def test_new_defaults_validate_and_are_restrained():
    s = VisualSettings(visual_preset="cinematic_ministry").validate()
    assert s.still_motion_direction == "in"
    assert 0 < s.still_motion_intensity <= 0.3
    assert 0 < s.warm_light_intensity <= 0.3
    assert 0 < s.particle_intensity <= 0.3
    assert s.particle_seed == 7


@pytest.mark.parametrize("field,value,match", [
    ("still_motion_direction", "diagonal", "still_motion_direction"),
    ("still_motion_intensity", 1.5, "still_motion_intensity"),
    ("warm_light_intensity", -0.1, "warm_light_intensity"),
    ("particle_intensity", 2.0, "particle_intensity"),
    ("particle_seed", -1, "particle_seed"),
    ("particle_seed", 1.5, "particle_seed"),
    ("lower_third_position", "top", "lower_third_position"),
    ("lower_third_enabled", "yes", "lower_third_enabled"),
])
def test_new_setting_bounds(field, value, match):
    with pytest.raises(VisualSettingsError, match=match):
        VisualSettings(**{field: value}).validate()


def test_roundtrip_includes_new_fields(tmp_path):
    s = VisualSettings(visual_preset="cinematic_ministry",
                       still_motion_direction="left",
                       still_motion_intensity=0.4, warm_light_intensity=0.0,
                       particle_intensity=0.6, particle_seed=99,
                       lower_third_name="Ana", lower_third_role="Guest",
                       lower_third_position="center")
    s.save(tmp_path)
    assert VisualSettings.load(tmp_path) == s


def test_backward_compat_with_phase3a_settings_file(tmp_path):
    (tmp_path / "visual_settings.json").write_text(
        '{"visual_preset": "cinematic_ministry", "ministry_name": "Old"}',
        encoding="utf-8",
    )
    s = VisualSettings.load(tmp_path)
    assert s.ministry_name == "Old" and s.still_motion_direction == "in"


def test_ministry_props_lower_third_states():
    on = VisualSettings(visual_preset="cinematic_ministry",
                        lower_third_name="N", lower_third_role="R")
    assert on.ministry_props()["lowerThird"] == {
        "name": "N", "role": "R", "position": "left"}
    off = VisualSettings(visual_preset="cinematic_ministry")
    assert "lowerThird" not in off.ministry_props()  # safe no-op
    disabled = VisualSettings(visual_preset="cinematic_ministry",
                              lower_third_name="N", lower_third_enabled=False)
    assert "lowerThird" not in disabled.ministry_props()


def test_zero_intensity_props_pass_through():
    s = VisualSettings(visual_preset="cinematic_ministry",
                       still_motion_intensity=0.0, warm_light_intensity=0.0,
                       particle_intensity=0.0).validate()
    p = s.ministry_props()
    assert p["stillMotionIntensity"] == 0.0 and p["particleIntensity"] == 0.0


# ---------------------------------------------------------------------------
# SceneBackground seam
# ---------------------------------------------------------------------------

def test_scene_background_local_still(tmp_path):
    img = tmp_path / "bg.png"
    Image.new("RGB", (8, 8), (10, 10, 10)).save(img)
    bg = SceneBackground.local_still(img)
    assert bg.kind == "local_still" and bg.resolve() == img


def test_scene_background_rejects_missing_and_non_still(tmp_path):
    with pytest.raises(SceneBackgroundError, match="not found"):
        SceneBackground.local_still(tmp_path / "nope.png")
    with pytest.raises(SceneBackgroundError, match="supported still"):
        SceneBackground.local_still(tmp_path / "clip.mp4")


# ---------------------------------------------------------------------------
# Dynamic caption safe-area contract (Phase 2 settings, never modified)
# ---------------------------------------------------------------------------

def _reserved(tmp_path, **caption_kwargs):
    from lib.caption_settings import CaptionSettings
    if caption_kwargs:
        CaptionSettings(**caption_kwargs).save(tmp_path)
    return VideoCompose._caption_reserved_bottom(tmp_path, 1920, 1080)


def test_reserved_band_covers_actual_caption_panel(tmp_path):
    # Non-overlap proof across default + overridden caption geometry.
    from lib.caption_render import layout_caption
    from lib.caption_settings import CaptionSettings
    cases = [
        {},
        {"caption_font_size": 64},
        {"caption_max_lines": 2},
        {"caption_bottom_margin": 220},
        {"caption_safe_area_override": 300},
    ]
    for i, kwargs in enumerate(cases):
        case_dir = tmp_path / f"case{i}"
        case_dir.mkdir()
        reserved = _reserved(case_dir, **kwargs)
        style = CaptionSettings(**kwargs).resolved(1920, 1080)
        layout = layout_caption(CAPTION_TEXT, style)
        x0, y0, x1, y1 = layout["panel"]
        assert y0 >= 1080 - reserved, f"case {kwargs}: panel above reserved band"


def test_reserved_band_grows_with_overrides(tmp_path):
    base = _reserved(tmp_path / "a"); (tmp_path / "a").mkdir(exist_ok=True)
    for sub, kwargs in [("b", {"caption_font_size": 64}),
                        ("c", {"caption_bottom_margin": 220}),
                        ("d", {"caption_safe_area_override": 300})]:
        d = tmp_path / sub
        d.mkdir()
        assert _reserved(d, **kwargs) > base


def test_one_line_reserves_less_than_two(tmp_path):
    a, b = tmp_path / "one", tmp_path / "two"
    a.mkdir(); b.mkdir()
    assert _reserved(a, caption_max_lines=1) < _reserved(b, caption_max_lines=2)


def _preset_props(tmp_path, cues=False, **cuts_kw):
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    props = {"visual_preset": "cinematic_ministry",
             "cuts": cuts_kw.get("cuts", [])}
    if cues:
        cue = tmp_path / "subtitles.caption.json"
        cue.write_text(json.dumps({"cues": [
            {"start": 1.0, "end": 3.0, "text": CAPTION_TEXT}]}), encoding="utf-8")
        props["subtitles"] = {"enabled": True, "source": str(cue)}
    return props


def test_captions_present_reserves_dynamic_band(tmp_path):
    out, err = VideoCompose()._apply_visual_preset(
        _preset_props(tmp_path, cues=True), tmp_path / "renders" / "o.mp4")
    assert err is None
    assert out["ministry"]["captionReservedBottom"] == \
        VideoCompose._caption_reserved_bottom(tmp_path, 1920, 1080) > 0


def test_captions_absent_uses_normal_placement(tmp_path):
    out, err = VideoCompose()._apply_visual_preset(
        _preset_props(tmp_path), tmp_path / "renders" / "o.mp4")
    assert err is None
    assert out["ministry"]["captionReservedBottom"] == 0


# ---------------------------------------------------------------------------
# Lower-third overlay injection + legacy passthrough + still embedding
# ---------------------------------------------------------------------------

def _cuts(n=2, dur=4.0):
    return [{"id": f"c{i}", "source": "", "type": "text_card", "text": "x",
             "in_seconds": i * dur, "out_seconds": (i + 1) * dur}
            for i in range(n)]


def test_lower_third_overlay_injected_when_configured(tmp_path):
    VisualSettings(visual_preset="cinematic_ministry",
                   lower_third_name="Ana").save(tmp_path)
    out, _ = VideoCompose()._apply_visual_preset(
        _preset_props(tmp_path, cuts=_cuts()), tmp_path / "renders" / "o.mp4")
    lts = [o for o in out["overlays"] if o["type"] == "ministry_lower_third"]
    assert len(lts) == 1
    assert lts[0]["in_seconds"] == 1.0 and lts[0]["out_seconds"] <= 7.5


def test_lower_third_overlay_not_duplicated_or_forced(tmp_path):
    VisualSettings(visual_preset="cinematic_ministry",
                   lower_third_name="Ana").save(tmp_path)
    props = _preset_props(tmp_path, cuts=_cuts())
    props["overlays"] = [{"type": "ministry_lower_third",
                          "in_seconds": 2.0, "out_seconds": 5.0}]
    out, _ = VideoCompose()._apply_visual_preset(
        props, tmp_path / "renders" / "o.mp4")
    assert len([o for o in out["overlays"]
                if o["type"] == "ministry_lower_third"]) == 1
    bare = tmp_path / "bare"
    bare.mkdir()
    (bare / "project.json").write_text("{}", encoding="utf-8")
    out2, _ = VideoCompose()._apply_visual_preset(
        {"visual_preset": "cinematic_ministry", "cuts": _cuts()},
        bare / "renders" / "o.mp4")
    assert not out2.get("overlays")  # no name configured → no injection


def test_no_preset_legacy_passthrough_unchanged(tmp_path):
    props = {"cuts": _cuts(), "renderer_family": "explainer-data"}
    out, err = VideoCompose()._apply_visual_preset(
        dict(props), tmp_path / "renders" / "o.mp4")
    assert err is None and out == props


def test_local_still_embedded_via_seam(tmp_path):
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    still = tmp_path / "bg.jpg"
    Image.new("RGB", (32, 18), (120, 40, 40)).save(still)
    props = _preset_props(tmp_path, cuts=[{
        "id": "c1", "type": None,
        "source": f"file:///{still.as_posix()}",
        "in_seconds": 0.0, "out_seconds": 4.0}])
    out, _ = VideoCompose()._apply_visual_preset(
        props, tmp_path / "renders" / "o.mp4")
    assert out["cuts"][0]["source"].startswith("data:image/jpeg;base64,")


# ---------------------------------------------------------------------------
# Determinism — directly rendered Remotion still frames (PNG pixels)
# ---------------------------------------------------------------------------

def _render_still(props_path: Path, out_png: Path, frame: int) -> np.ndarray:
    subprocess.run(
        f'npx remotion still src/index.tsx Explainer "{out_png}" '
        f'--frame={frame} --props="{props_path}"',
        cwd=COMPOSER, check=True, capture_output=True, text=True, shell=True,
    )
    return np.asarray(Image.open(out_png).convert("RGB"))


def _particle_props(tmp_path: Path, seed: int) -> Path:
    props = {
        "cuts": [{"id": "c1", "source": "", "type": "ministry_section",
                  "text": "Selah", "in_seconds": 0.0, "out_seconds": 3.0}],
        "themeConfig": VisualSettings(
            visual_preset="cinematic_ministry").theme_config(),
        "ministry": {"preset": "cinematic_ministry", "particleSeed": seed,
                     "particleIntensity": 0.8, "warmLightIntensity": 0.0,
                     "stillMotionIntensity": 0.0, "captionReservedBottom": 0},
    }
    p = tmp_path / f"props_{seed}.json"
    p.write_text(json.dumps(props), encoding="utf-8")
    return p


def test_same_seed_is_pixel_identical_and_seeds_differ(tmp_path):
    p7 = _particle_props(tmp_path, 7)
    a = _render_still(p7, tmp_path / "a.png", 30)
    b = _render_still(p7, tmp_path / "b.png", 30)
    assert np.array_equal(a, b)  # identical raw pixels, same seed
    c = _render_still(_particle_props(tmp_path, 8), tmp_path / "c.png", 30)
    assert not np.array_equal(a, c)  # different seed → different particles


# ---------------------------------------------------------------------------
# Production render fixtures
# ---------------------------------------------------------------------------

def _ffprobe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)], capture_output=True, text=True,
        check=True).stdout.strip()
    return float(out)


def _frame(video: Path, t: float, cache={}) -> np.ndarray:
    key = (str(video), t)
    if key not in cache:
        png = video.parent / f"_frame_{t:.2f}.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.3f}",
                        "-i", str(video), "-frames:v", "1", str(png)],
                       check=True, capture_output=True)
        cache[key] = np.asarray(Image.open(png).convert("RGB"), dtype=np.float64)
        png.unlink()
    return cache[key]


def _luma(a):
    return 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]


def _gold(a):
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return (r > 80) & (r > b + 30) & (g > b + 18)


def _render(project: Path, cuts, output: Path, subtitles=None):
    ed = {"render_runtime": "remotion", "renderer_family": "explainer-data",
          "cuts": cuts}
    if subtitles:
        ed["subtitles"] = subtitles
    result = VideoCompose().execute({
        "operation": "render", "edit_decisions": ed,
        "asset_manifest": {"assets": []}, "output_path": str(output),
        "remotion_timeout_ms": 180000,
    })
    assert result.success, f"production render failed: {result.error}"
    return result


@pytest.fixture(scope="module")
def motion_sample():
    """The 1920x1080 human-review sample, captions burned once via Phase 2."""
    assets = PROJECT / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (PROJECT / "renders").mkdir(parents=True, exist_ok=True)
    (PROJECT / "project.json").write_text("{}", encoding="utf-8")
    for name, base in [("still_a.jpg", (188, 132, 84)), ("still_b.jpg", (44, 62, 96))]:
        img = Image.new("RGB", (1920, 1080), base)
        d = ImageDraw.Draw(img)
        for k in range(5):
            y = 180 + k * 170
            shade = tuple(min(255, c + 14 * k) for c in base)
            d.ellipse((200 + k * 260, y, 640 + k * 260, y + 300), fill=shade)
        img.save(assets / name, quality=86)
    VisualSettings(
        visual_preset="cinematic_ministry",
        ministry_name="Be Still & Know Ministries",
        lower_third_name="Pastör Frédéric Ọlá",
        lower_third_role="Sénior Pastor — Be Still & Know",
        warm_light_intensity=0.22, particle_intensity=0.35,
    ).save(PROJECT)
    cue = assets / "subtitles.caption.json"
    cue.write_text(json.dumps({"cues": [
        {"index": 1, "start": 1.2, "end": 6.8, "text": CAPTION_TEXT}]}),
        encoding="utf-8")
    cuts = [
        {"id": "c1", "type": None, "source": f"file:///{(assets / 'still_a.jpg').as_posix()}",
         "in_seconds": 0.0, "out_seconds": 4.5},
        {"id": "c2", "type": None, "source": f"file:///{(assets / 'still_b.jpg').as_posix()}",
         "in_seconds": 4.5, "out_seconds": 9.0, "motion_direction": "left"},
        {"id": "c3", "type": "text_card", "source": "",
         "text": "“Be still, and know that I am God.”",
         "reference": "Psalm 46:10", "in_seconds": 9.0, "out_seconds": 13.0},
    ]
    uncaptioned = PROJECT / "renders" / "_uncaptioned.mp4"
    _render(PROJECT, cuts, uncaptioned,
            subtitles={"enabled": True, "source": str(cue)})
    final = PROJECT / "renders" / "cinematic-ministry-motion-sample.mp4"
    burn = VideoCompose().execute({
        "operation": "burn_subtitles", "input_path": str(uncaptioned),
        "subtitle_path": str(cue), "output_path": str(final)})
    assert burn.success, f"caption burn failed: {burn.error}"
    assert burn.data["caption_renderer"] == "premium"  # Phase 2, exactly once
    reserved = VideoCompose._caption_reserved_bottom(PROJECT, 1920, 1080)
    return {"final": final, "reserved": reserved, "burn": burn}


def test_sample_duration_unchanged(motion_sample):
    assert abs(_ffprobe_duration(motion_sample["final"]) - 14.0) < 0.2


def _lower_third_rows(frame, reserved):
    # The lower third = saturated gold accent bar at the left safe margin
    # (x≈96..102) with its dark panel directly to the right. Both conditions
    # together reject warm still-image backgrounds.
    r, g, b = frame[..., 0], frame[..., 1], frame[..., 2]
    bar = ((r > 150) & (b < 95) & (g - b > 60) & (r - b > 90))[:, 88:132]
    panel_dark = _luma(frame[:, 140:420]).mean(axis=1) < 110
    return np.nonzero((bar.sum(axis=1) >= 3) & panel_dark)[0]


def test_caption_and_lower_third_coexist_with_gap(motion_sample):
    frame = _frame(motion_sample["final"], 4.0)
    reserved = motion_sample["reserved"]
    band = frame[1080 - reserved:, :]
    band_luma = _luma(band)
    assert (band_luma <= 110).mean() > 0.04   # premium caption panel present
    assert (band_luma >= 170).sum() > 800     # caption text present
    rows = _lower_third_rows(frame, reserved)
    assert len(rows) > 10                     # lower third visible
    assert rows.max() < 1080 - reserved - 15  # clear gap above caption band
    assert rows.min() > 40                    # nowhere near the top edge


def test_lower_third_enters_and_exits(motion_sample):
    before = _lower_third_rows(_frame(motion_sample["final"], 0.5),
                               motion_sample["reserved"])
    during = _lower_third_rows(_frame(motion_sample["final"], 4.0),
                               motion_sample["reserved"])
    after = _lower_third_rows(_frame(motion_sample["final"], 7.6),
                              motion_sample["reserved"])
    assert len(before) == 0 and len(during) > 10 and len(after) == 0


def test_warm_light_and_particles_on_card_scene(motion_sample):
    frame = _frame(motion_sample["final"], 11.5)
    top_left = frame[0:220, 0:440]
    bottom_right = frame[860:1060, 1480:1900]
    warm_tl = (top_left[..., 0] - top_left[..., 2]).mean()
    warm_br = (bottom_right[..., 0] - bottom_right[..., 2]).mean()
    assert warm_tl > warm_br + 3  # warm light strongest at its source corner
    mid = frame[200:700, 200:1700]
    assert _gold(mid).sum() > 60  # particles visible on the dark card scene


def test_particles_respect_caption_band(motion_sample):
    frame = _frame(motion_sample["final"], 11.5)
    reserved = motion_sample["reserved"]
    band = frame[1080 - reserved + 6:, :]
    assert _gold(band).sum() < 40  # no particles drift into the caption band


@pytest.fixture(scope="module")
def direction_check():
    """Six stills, one per motion direction, through the production path."""
    project = PROJECT / "direction_check"
    assets = project / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (project / "renders").mkdir(parents=True, exist_ok=True)
    (project / "project.json").write_text("{}", encoding="utf-8")
    img = Image.new("RGB", (1920, 1080), (128, 26, 26))
    d = ImageDraw.Draw(img)
    d.rectangle((546, 294, 606, 354), fill=(255, 255, 255))  # marker at 0.3W,0.3H
    img.save(assets / "marker.png")
    VisualSettings(visual_preset="cinematic_ministry",
                   still_motion_intensity=0.9, warm_light_intensity=0.0,
                   particle_intensity=0.0).save(project)
    directions = ["in", "out", "left", "right", "up", "down"]
    src = f"file:///{(assets / 'marker.png').as_posix()}"
    cuts = [{"id": f"c{i}", "type": None, "source": src,
             "in_seconds": round(i * 1.2, 2), "out_seconds": round((i + 1) * 1.2, 2),
             "motion_direction": dirn}
            for i, dirn in enumerate(directions)]
    out = project / "renders" / "directions.mp4"
    _render(project, cuts, out)
    return {"video": out, "directions": directions}


def _marker_centroid(frame):
    ys, xs = np.nonzero(_luma(frame) >= 210)
    assert len(xs) > 50, "marker not found"
    return xs.mean(), ys.mean()


def test_every_parallax_direction(direction_check):
    m, cross = 15, 10
    for i, dirn in enumerate(direction_check["directions"]):
        t0, t1 = i * 1.2 + 0.15, (i + 1) * 1.2 - 0.15
        x0, y0 = _marker_centroid(_frame(direction_check["video"], t0))
        x1, y1 = _marker_centroid(_frame(direction_check["video"], t1))
        dx, dy = x1 - x0, y1 - y0
        if dirn == "in":
            assert dx < -m and dy < -m, f"in: {dx:.0f},{dy:.0f}"
        elif dirn == "out":
            assert dx > m and dy > m, f"out: {dx:.0f},{dy:.0f}"
        elif dirn == "left":
            assert dx < -m and abs(dy) < cross, f"left: {dx:.0f},{dy:.0f}"
        elif dirn == "right":
            assert dx > m and abs(dy) < cross, f"right: {dx:.0f},{dy:.0f}"
        elif dirn == "up":
            assert dy < -m and abs(dx) < cross, f"up: {dx:.0f},{dy:.0f}"
        elif dirn == "down":
            assert dy > m and abs(dx) < cross, f"down: {dx:.0f},{dy:.0f}"


def test_no_end_freeze_and_no_exposed_edges(direction_check):
    video = direction_check["video"]
    # Motion continues into the cut's final frames (left cut, index 2).
    xa, _ = _marker_centroid(_frame(video, 2.4 + 0.6))
    xb, _ = _marker_centroid(_frame(video, 3.6 - 0.06))
    assert abs(xb - xa) > 3
    # Frame corners always covered by the (red) image — never background.
    for t in (0.75, 2.4 + 0.6, 6.0 + 0.6):
        f = _frame(video, t)
        for y, x in ((4, 4), (4, 1915), (1075, 4), (1075, 1915)):
            r, g, b = f[y, x]
            assert r > 60 and r > b + 20, f"exposed edge at t={t} ({y},{x})"


def test_direction_fixture_duration_unchanged(direction_check):
    assert abs(_ffprobe_duration(direction_check["video"]) - 8.2) < 0.2
