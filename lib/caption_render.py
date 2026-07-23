"""Premium caption rendering and burn-in (local, deterministic).

Pillow draws each caption as a full-frame transparent overlay — a rounded
semi-transparent dark panel with padded, centered, white outlined text —
and FFmpeg burns the overlays into the video at cue times. Cues reuse the
subtitle_gen JSON shape: ``{"start": s, "end": s, "text": "..."}``.

Export is gated: ``burn_captions`` writes to a temporary file, runs the
readability validator (lib/caption_readability.py), and only produces the
final output when every sampled frame passes. No providers, no spend.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from lib.caption_settings import CaptionSettings


class CaptionRenderError(RuntimeError):
    """Rendering or burn-in failed."""


class CaptionLayoutError(CaptionRenderError):
    """Text cannot be laid out within the premium caption constraints."""


def load_caption_font(style: dict) -> ImageFont.FreeTypeFont:
    for name in style["font_candidates"]:
        try:
            return ImageFont.truetype(name, style["font_px"])
        except OSError:
            continue
    raise CaptionRenderError(
        f"No usable caption font found (tried {style['font_candidates']})."
    )


def wrap_caption_lines(
    text: str, font: ImageFont.FreeTypeFont, max_width: int
) -> list[str]:
    """Greedy word wrap; every returned line fits inside max_width."""
    words = text.split()
    if not words:
        raise CaptionLayoutError("Caption text is empty.")
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if font.getlength(candidate) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    for line in lines:
        if font.getlength(line) > max_width:
            raise CaptionLayoutError(
                f"Word too wide for the safe caption width: {line!r}."
            )
    return lines


def layout_caption(text: str, style: dict) -> dict:
    """Deterministic geometry: wrapped lines + centered panel bbox.

    The same math is used by the renderer and the readability validator,
    so the validator always knows exactly where the caption must be.
    """
    font = load_caption_font(style)
    lines = wrap_caption_lines(text, font, style["max_text_width"])
    if len(lines) > style["max_lines"]:
        raise CaptionLayoutError(
            f"Caption needs {len(lines)} lines; the limit is "
            f"{style['max_lines']}. Shorten or split the cue text."
        )
    ascent, descent = font.getmetrics()
    line_height = ascent + descent
    text_width = max(round(font.getlength(line)) for line in lines)
    n = len(lines)
    panel_w = text_width + 2 * style["pad_x"]
    panel_h = n * line_height + (n - 1) * style["line_spacing"] + 2 * style["pad_y"]
    x0 = (style["width"] - panel_w) // 2
    y1 = style["height"] - style["bottom_margin"] - style["reserved_bottom"]
    y0 = y1 - panel_h
    if x0 < style["edge_margin"] or y0 < style["edge_margin"]:
        raise CaptionLayoutError(
            "Caption panel would leave the safe frame region; reduce font "
            "size or shorten the text."
        )
    return {
        "lines": lines,
        "font": font,
        "line_height": line_height,
        "text_width": text_width,
        "panel": (x0, y0, x0 + panel_w, y1),
    }


def render_caption_overlay(text: str, style: dict) -> tuple[Image.Image, dict]:
    """Full-frame RGBA overlay: rounded dark panel + outlined white text."""
    layout = layout_caption(text, style)
    img = Image.new("RGBA", (style["width"], style["height"]), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        layout["panel"], radius=style["corner_radius"], fill=style["panel_rgba"]
    )
    _, y0, _, _ = layout["panel"]
    y = y0 + style["pad_y"]
    for line in layout["lines"]:
        line_w = layout["font"].getlength(line)
        x = round((style["width"] - line_w) / 2)
        draw.text(
            (x, y),
            line,
            font=layout["font"],
            fill=(*style["text_color"], 255),
            stroke_width=style["outline_width"],
            stroke_fill=(*style["outline_color"], 255),
        )
        y += layout["line_height"] + style["line_spacing"]
    return img, layout


def ffprobe_dims(video_path: Path | str) -> tuple[int, int]:
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height", "-of", "csv=p=0",
            str(video_path),
        ],
        capture_output=True, text=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise CaptionRenderError(f"ffprobe failed for {video_path}: {proc.stderr[-300:]}")
    w, h = proc.stdout.strip().splitlines()[0].split(",")[:2]
    return int(w), int(h)


def burn_captions(
    video_path: Path | str,
    cues: list[dict],
    settings: CaptionSettings,
    output_path: Path | str,
) -> dict:
    """Burn cues into the video; export only if readability validation passes.

    On validation failure the temporary render is discarded, the final
    output_path is never written, and CaptionReadabilityError reports each
    failing timestamp and reason.
    """
    video_path = Path(video_path)
    output_path = Path(output_path)
    if not cues:
        raise CaptionRenderError("No caption cues supplied.")
    width, height = ffprobe_dims(video_path)
    style = settings.resolved(width, height)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="caption_burn_", dir=output_path.parent))
    try:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(video_path)]
        chains = []
        for i, cue in enumerate(cues):
            overlay, _ = render_caption_overlay(cue["text"], style)
            png = workdir / f"caption_{i:03d}.png"
            overlay.save(png)
            cmd += ["-i", str(png)]
            src = "[0:v]" if i == 0 else f"[v{i}]"
            dst = "[vout]" if i == len(cues) - 1 else f"[v{i + 1}]"
            chains.append(
                f"{src}[{i + 1}:v]overlay=0:0:enable="
                f"'between(t,{cue['start']:.3f},{cue['end']:.3f})'{dst}"
            )
        unverified = workdir / "unverified.mp4"
        cmd += [
            "-filter_complex", ";".join(chains),
            "-map", "[vout]", "-map", "0:a?", "-c:a", "copy",
            "-c:v", "libx264", "-crf", "18", "-preset", "medium",
            "-pix_fmt", "yuv420p", str(unverified),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise CaptionRenderError(f"FFmpeg caption burn failed: {proc.stderr[-500:]}")

        from lib.caption_readability import (
            assert_export_readable,
            validate_captioned_video,
        )
        report = validate_captioned_video(unverified, cues, settings, workdir=workdir)
        assert_export_readable(report)  # blocks export when the check fails
        shutil.move(str(unverified), str(output_path))
        report["video"] = str(output_path)
        return {
            "output": str(output_path),
            "cue_count": len(cues),
            "width": width,
            "height": height,
            "readability": report,
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
