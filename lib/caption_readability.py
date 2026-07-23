"""Deterministic machine check that exported captions stay readable.

Samples a frame at each caption cue and verifies, without OCR:

1. the caption region contains the expected high-contrast dark panel;
2. text-to-panel luminance contrast meets a WCAG-style ratio;
3. the caption sits inside the safe frame region (edges, bottom margin,
   and any reserved lower-screen safe-area override);
4. no more than the allowed number of text lines actually rendered.

Failures report the timestamp and reason, and ``assert_export_readable``
blocks the final export. This proves contrast, placement, panel coverage,
and line limits only — final human legibility approval remains human.
Local-only: FFmpeg frame extraction + numpy; no providers, no spend.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from lib.caption_render import CaptionLayoutError, ffprobe_dims, layout_caption
from lib.caption_settings import CaptionSettings

# 8-bit luma classification inside the panel region.
TEXT_LUMA_MIN = 170.0    # white text cores (antialiased edges are ignored)
PANEL_LUMA_MAX = 110.0   # semi-transparent dark panel over any background
PANEL_BG_MEDIAN_MAX = 90.0
MIN_PANEL_BG_FRACTION = 0.30
MIN_TEXT_FRACTION = 0.004
MIN_PANEL_COVERAGE = 0.80  # panel-or-text pixels within the caption region
MIN_CONTRAST_RATIO = 4.5   # WCAG-style relative-luminance ratio
LINE_ROW_MIN_PIXELS = 2
LINE_GAP_ROWS = 4


class CaptionReadabilityError(RuntimeError):
    """The rendered captions failed the machine readability check."""


def _luma8(rgb: np.ndarray) -> np.ndarray:
    return 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]


def _rel_luminance(rgb: np.ndarray) -> np.ndarray:
    """WCAG relative luminance for 8-bit sRGB pixel rows (N, 3)."""
    c = rgb / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return lin @ np.array([0.2126, 0.7152, 0.0722])


def _count_text_line_groups(text_mask: np.ndarray) -> int:
    """Count vertical groups of text rows — i.e. rendered caption lines."""
    rows = text_mask.sum(axis=1)
    groups = 0
    in_group = False
    blank = LINE_GAP_ROWS
    for count in rows:
        if count >= LINE_ROW_MIN_PIXELS:
            if not in_group and blank >= LINE_GAP_ROWS:
                groups += 1
            in_group = True
            blank = 0
        else:
            blank += 1
            if blank >= LINE_GAP_ROWS:
                in_group = False
    return groups


def _check_safe_area(panel: tuple[int, int, int, int], style: dict) -> tuple[bool, str]:
    """Panel must respect frame edges, bottom margin, and any reserved band."""
    x0, y0, x1, y1 = panel
    width, height = style["width"], style["height"]
    edge = style["edge_margin"]
    if x0 < edge or (width - x1) < edge:
        return False, "caption panel too close to the left/right frame edge"
    if y0 < edge:
        return False, "caption panel too close to the top frame edge"
    bottom_limit = height - style["bottom_margin"] - style["reserved_bottom"]
    if y1 > bottom_limit:
        if style["reserved_bottom"]:
            return False, "caption panel enters the reserved lower-screen safe area"
        return False, "caption panel extends below the safe bottom margin"
    return True, ""


def check_frame(frame: Image.Image, text: str, style: dict) -> dict:
    """Validate one sampled frame against the expected caption geometry."""
    try:
        layout = layout_caption(text, style)
    except CaptionLayoutError as exc:
        return {"passed": False, "checks": {"layout": False},
                "metrics": {}, "reason": f"layout: {exc}"}

    panel = layout["panel"]
    safe_ok, safe_reason = _check_safe_area(panel, style)

    # Analyze inside the panel, inset past the rounded corners so background
    # peeking through the corner curves cannot skew the statistics.
    inset = style["corner_radius"] + 2
    x0, y0, x1, y1 = panel
    region_box = (x0 + inset, y0 + inset, x1 - inset, y1 - inset)
    region = np.asarray(frame.convert("RGB").crop(region_box), dtype=np.float64)
    luma = _luma8(region)
    text_mask = luma >= TEXT_LUMA_MIN
    bg_mask = luma <= PANEL_LUMA_MAX
    text_frac = float(text_mask.mean())
    bg_frac = float(bg_mask.mean())
    coverage = float((text_mask | bg_mask).mean())

    ratio = 0.0
    if text_mask.any() and bg_mask.any():
        lum_text = float(np.median(_rel_luminance(region[text_mask])))
        lum_bg = float(np.median(_rel_luminance(region[bg_mask])))
        ratio = (lum_text + 0.05) / (lum_bg + 0.05)

    rendered_lines = _count_text_line_groups(text_mask)

    checks = {
        "text_present": text_frac >= MIN_TEXT_FRACTION,
        "panel_present": bool(
            bg_frac >= MIN_PANEL_BG_FRACTION
            and bg_mask.any()
            and float(np.median(luma[bg_mask])) <= PANEL_BG_MEDIAN_MAX
        ),
        "panel_coverage": coverage >= MIN_PANEL_COVERAGE,
        "contrast": ratio >= MIN_CONTRAST_RATIO,
        "safe_area": safe_ok,
        "line_count": 0 < rendered_lines <= style["max_lines"],
    }
    reasons = {
        "text_present": "no caption text detected in the caption region",
        "panel_present": "expected high-contrast dark panel is missing or too light",
        "panel_coverage": "caption region is not covered by the panel and text",
        "contrast": f"text-to-panel contrast ratio {ratio:.2f} is below {MIN_CONTRAST_RATIO}",
        "safe_area": safe_reason or "caption outside the safe frame region",
        "line_count": f"{rendered_lines} rendered lines exceed the {style['max_lines']}-line limit"
        if rendered_lines > style["max_lines"] else "no rendered caption lines found",
    }
    passed = all(checks.values())
    return {
        "passed": passed,
        "checks": {k: bool(v) for k, v in checks.items()},
        "metrics": {
            "contrast_ratio": round(ratio, 2),
            "rendered_lines": int(rendered_lines),
            "panel_bg_fraction": round(bg_frac, 3),
            "panel_coverage": round(coverage, 3),
            "text_fraction": round(text_frac, 4),
        },
        "reason": None if passed else "; ".join(
            reasons[k] for k, ok in checks.items() if not ok
        ),
    }


def _extract_frame(video_path: Path, t: float, out_png: Path) -> None:
    proc = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video_path),
         "-frames:v", "1", str(out_png)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0 or not out_png.exists():
        raise CaptionReadabilityError(
            f"Could not sample frame at t={t:.3f}s: {proc.stderr[-300:]}"
        )


def validate_captioned_video(
    video_path: Path | str,
    cues: list[dict],
    settings: CaptionSettings,
    workdir: Path | None = None,
) -> dict:
    """Sample each cue's midpoint frame and run every readability check."""
    video_path = Path(video_path)
    width, height = ffprobe_dims(video_path)
    style = settings.resolved(width, height)
    own_workdir = workdir is None
    workdir = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="caption_check_"))
    samples = []
    try:
        for i, cue in enumerate(cues):
            t = (cue["start"] + cue["end"]) / 2
            png = workdir / f"readability_{i:03d}.png"
            _extract_frame(video_path, t, png)
            with Image.open(png) as frame:
                result = check_frame(frame, cue["text"], style)
            result["cue_index"] = i
            result["timestamp"] = round(t, 3)
            samples.append(result)
    finally:
        if own_workdir:
            import shutil
            shutil.rmtree(workdir, ignore_errors=True)
    return {
        "passed": all(s["passed"] for s in samples),
        "video": str(video_path),
        "width": width,
        "height": height,
        "preset": settings.caption_preset,
        "samples": samples,
    }


def assert_export_readable(report: dict) -> None:
    """Block the export when any sampled frame failed. Lists every failure."""
    if report["passed"]:
        return
    failures = "; ".join(
        f"t={s['timestamp']}s: {s['reason']}"
        for s in report["samples"] if not s["passed"]
    )
    raise CaptionReadabilityError(
        f"Caption readability check failed — export blocked. {failures}"
    )
