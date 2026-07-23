"""Reusable per-project premium caption settings (Phase 2).

Captions must stay readable on light, dark, and visually busy backgrounds.
The default ``premium_high_contrast`` preset guarantees that with white
text, a strong dark outline, and a semi-transparent dark rounded panel
behind the text — readability never depends on the scene behind the
caption.

Local-only: nothing in this module calls a provider or spends money.
Preset pixel values are defined at 1080p and scaled to the real render
size by ``resolved()``.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

SETTINGS_FILENAME = "caption_settings.json"

REFERENCE_HEIGHT = 1080

DEFAULT_CAPTION_PRESET = "premium_high_contrast"

# All pixel values at 1080p reference height.
CAPTION_PRESETS: dict[str, dict] = {
    "premium_high_contrast": {
        "text_color": (255, 255, 255),      # white text
        "outline_color": (10, 10, 12),      # strong dark outline
        "outline_width": 3,
        "panel_color": (12, 12, 16),        # dark rounded background panel
        "panel_opacity": 0.82,              # semi-transparent
        "corner_radius": 18,
        "pad_x": 48,                        # generous horizontal padding
        "pad_y": 26,                        # generous vertical padding
        "font_size": 44,                    # readable at 1920x1080
        "line_spacing": 10,
        "bottom_margin": 96,                # safe bottom margin
        "edge_margin": 64,                  # no text touching frame edges
        "max_lines": 2,
        "font_candidates": [
            "arialbd.ttf", "segoeuib.ttf", "arial.ttf", "DejaVuSans-Bold.ttf",
        ],
    },
}

# Hard bounds (1080p reference px) so a bad override cannot silently produce
# unreadable output. The validator still checks the rendered pixels.
FONT_SIZE_RANGE = (24, 72)
BOTTOM_MARGIN_RANGE = (32, 320)
PANEL_OPACITY_RANGE = (0.55, 0.95)
MAX_SAFE_AREA_OVERRIDE = 432  # 40% of frame height reserved for graphics
ALLOWED_MAX_LINES = (1, 2)


class CaptionSettingsError(ValueError):
    """Invalid or unsupported caption settings."""


@dataclass
class CaptionSettings:
    caption_preset: str = DEFAULT_CAPTION_PRESET
    caption_font_size: int | None = None        # 1080p px; None = preset value
    caption_max_lines: int = 2
    caption_bottom_margin: int | None = None    # 1080p px; None = preset value
    caption_panel_opacity: float | None = None  # None = preset value
    caption_safe_area_override: int | None = None  # reserved bottom band, 1080p px

    def validate(self) -> "CaptionSettings":
        if self.caption_preset not in CAPTION_PRESETS:
            raise CaptionSettingsError(
                f"Unknown caption_preset {self.caption_preset!r}. "
                f"Available: {sorted(CAPTION_PRESETS)}."
            )
        if self.caption_font_size is not None and not (
            FONT_SIZE_RANGE[0] <= self.caption_font_size <= FONT_SIZE_RANGE[1]
        ):
            raise CaptionSettingsError(
                f"caption_font_size must be within {FONT_SIZE_RANGE} px "
                f"(1080p reference), got {self.caption_font_size}."
            )
        if self.caption_max_lines not in ALLOWED_MAX_LINES:
            raise CaptionSettingsError(
                f"caption_max_lines must be 1 or 2 (premium captions never "
                f"exceed two lines), got {self.caption_max_lines}."
            )
        if self.caption_bottom_margin is not None and not (
            BOTTOM_MARGIN_RANGE[0] <= self.caption_bottom_margin <= BOTTOM_MARGIN_RANGE[1]
        ):
            raise CaptionSettingsError(
                f"caption_bottom_margin must be within {BOTTOM_MARGIN_RANGE} px, "
                f"got {self.caption_bottom_margin}."
            )
        if self.caption_panel_opacity is not None and not (
            PANEL_OPACITY_RANGE[0] <= self.caption_panel_opacity <= PANEL_OPACITY_RANGE[1]
        ):
            raise CaptionSettingsError(
                f"caption_panel_opacity must be within {PANEL_OPACITY_RANGE} "
                f"(semi-transparent, never invisible or fully opaque), got "
                f"{self.caption_panel_opacity}."
            )
        if self.caption_safe_area_override is not None and not (
            0 <= self.caption_safe_area_override <= MAX_SAFE_AREA_OVERRIDE
        ):
            raise CaptionSettingsError(
                f"caption_safe_area_override must be within "
                f"(0, {MAX_SAFE_AREA_OVERRIDE}) px, got "
                f"{self.caption_safe_area_override}."
            )
        return self

    def resolved(self, width: int, height: int) -> dict:
        """Concrete pixel style for a real render size.

        Every preset value is scaled by height so 1080p numbers stay
        proportional at other sizes.
        """
        self.validate()
        preset = CAPTION_PRESETS[self.caption_preset]
        scale = height / REFERENCE_HEIGHT

        def px(value: float) -> int:
            return max(1, round(value * scale))

        opacity = (
            preset["panel_opacity"]
            if self.caption_panel_opacity is None
            else self.caption_panel_opacity
        )
        reserved = self.caption_safe_area_override or 0
        style = {
            "width": width,
            "height": height,
            "text_color": tuple(preset["text_color"]),
            "outline_color": tuple(preset["outline_color"]),
            "outline_width": px(preset["outline_width"]),
            "panel_rgba": (*preset["panel_color"], round(opacity * 255)),
            "panel_opacity": opacity,
            "corner_radius": px(preset["corner_radius"]),
            "pad_x": px(preset["pad_x"]),
            "pad_y": px(preset["pad_y"]),
            "font_px": px(self.caption_font_size or preset["font_size"]),
            "line_spacing": px(preset["line_spacing"]),
            "bottom_margin": px(self.caption_bottom_margin or preset["bottom_margin"]),
            "edge_margin": px(preset["edge_margin"]),
            "reserved_bottom": px(reserved) if reserved else 0,
            "max_lines": self.caption_max_lines,
            "font_candidates": list(preset["font_candidates"]),
        }
        style["max_text_width"] = width - 2 * (style["edge_margin"] + style["pad_x"])
        return style

    def save(self, project_dir: Path) -> Path:
        self.validate()
        project_dir = Path(project_dir)
        project_dir.mkdir(parents=True, exist_ok=True)
        path = project_dir / SETTINGS_FILENAME
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(cls, project_dir: Path) -> "CaptionSettings":
        path = Path(project_dir) / SETTINGS_FILENAME
        if not path.exists():
            return cls().validate()
        raw = json.loads(path.read_text(encoding="utf-8"))
        unknown = set(raw) - set(cls.__dataclass_fields__)
        if unknown:
            raise CaptionSettingsError(
                f"Unknown caption settings key(s) in {path}: {sorted(unknown)}."
            )
        return cls(**raw).validate()
