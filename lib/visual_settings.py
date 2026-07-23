"""Reusable per-project visual preset settings (Phase 3A, Checkpoint A).

One preset ships today: ``cinematic_ministry`` — restrained warm-gold
accents on a deep, calm palette with serif display typography. Selecting
only ``visual_preset: cinematic_ministry`` in a project's
``visual_settings.json`` (or edit_decisions) activates the full treatment
with tasteful defaults: the Remotion theme is taken over, and existing
semantic scene types are deterministically mapped to ministry card
treatments without touching any cut timing.

Local-only: no providers, no downloads. Fonts are plain CSS font stacks
resolved from locally installed system fonts — never fetched.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

SETTINGS_FILENAME = "visual_settings.json"

KNOWN_PRESETS = {"cinematic_ministry"}
TRANSITION_STYLES = {"fade_through_background", "soft_rise"}
TRANSITION_DURATION_RANGE = (0.2, 1.5)
LOGO_PLACEMENTS = {"none", "intro", "closing", "corner", "intro_closing", "all"}

# Phase 3B1: motion & lower-third vocabulary.
STILL_MOTION_DIRECTIONS = {"in", "out", "left", "right", "up", "down"}
LOWER_THIRD_POSITIONS = {"left", "center"}
INTENSITY_RANGE = (0.0, 1.0)  # 0 = explicitly off
PARTICLE_SEED_RANGE = (0, 2**31 - 1)

_HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")

# Fixed cinematic_ministry palette values not exposed as settings.
_PRESET_BACKGROUND = "#0D1321"
_PRESET_SURFACE = "#16203A"
_PRESET_TEXT = "#F4EFE4"
_PRESET_MUTED = "#9AA3B2"

# Semantic mapping vocabulary (see map_cuts_for_preset).
MINISTRY_TYPES = {
    "ministry_title", "ministry_section", "ministry_scripture", "ministry_closing",
}
_ELIGIBLE_TEXT_TYPES = {"hero_title", "text_card"}


class VisualSettingsError(ValueError):
    """Invalid or unsupported visual settings."""


@dataclass
class VisualSettings:
    visual_preset: str | None = None  # None = legacy visuals, untouched
    primary_color: str = "#152238"
    accent_color: str = "#C9A227"  # restrained warm gold
    heading_font: str = "Georgia, 'Palatino Linotype', 'Times New Roman', serif"
    body_font: str = "'Segoe UI', 'Trebuchet MS', system-ui, sans-serif"
    transition_style: str = "fade_through_background"
    transition_duration: float = 0.6
    ministry_name: str = ""
    ministry_logo: str = ""  # optional image path; never required
    logo_placement: str = "all"
    title_primary: str = ""
    title_secondary: str = ""
    closing_primary: str = ""
    closing_secondary: str = ""
    # Phase 3B1 — every default is restrained; 0 intensity disables cleanly.
    still_motion_direction: str = "in"
    still_motion_intensity: float = 0.12
    warm_light_intensity: float = 0.18
    particle_intensity: float = 0.15
    particle_seed: int = 7
    lower_third_name: str = ""
    lower_third_role: str = ""
    lower_third_enabled: bool = True  # active only when a name is supplied
    lower_third_position: str = "left"

    @property
    def is_active(self) -> bool:
        return self.visual_preset is not None

    def validate(self) -> "VisualSettings":
        if self.visual_preset is not None and self.visual_preset not in KNOWN_PRESETS:
            raise VisualSettingsError(
                f"Unknown visual_preset {self.visual_preset!r}. "
                f"Available: {sorted(KNOWN_PRESETS)}."
            )
        for field in ("primary_color", "accent_color"):
            value = getattr(self, field)
            if not _HEX_COLOR.match(value):
                raise VisualSettingsError(
                    f"{field} must be a #RRGGBB hex color, got {value!r}."
                )
        for field in ("heading_font", "body_font"):
            if not str(getattr(self, field)).strip():
                raise VisualSettingsError(f"{field} may not be blank.")
        if self.transition_style not in TRANSITION_STYLES:
            raise VisualSettingsError(
                f"transition_style must be one of {sorted(TRANSITION_STYLES)}, "
                f"got {self.transition_style!r}."
            )
        lo, hi = TRANSITION_DURATION_RANGE
        if not (lo <= float(self.transition_duration) <= hi):
            raise VisualSettingsError(
                f"transition_duration must be within {TRANSITION_DURATION_RANGE} "
                f"seconds, got {self.transition_duration}."
            )
        if self.logo_placement not in LOGO_PLACEMENTS:
            raise VisualSettingsError(
                f"logo_placement must be one of {sorted(LOGO_PLACEMENTS)}, "
                f"got {self.logo_placement!r}."
            )
        if self.still_motion_direction not in STILL_MOTION_DIRECTIONS:
            raise VisualSettingsError(
                f"still_motion_direction must be one of "
                f"{sorted(STILL_MOTION_DIRECTIONS)}, got "
                f"{self.still_motion_direction!r}."
            )
        lo, hi = INTENSITY_RANGE
        for field in ("still_motion_intensity", "warm_light_intensity",
                      "particle_intensity"):
            value = getattr(self, field)
            if not (lo <= float(value) <= hi):
                raise VisualSettingsError(
                    f"{field} must be within {INTENSITY_RANGE} (0 disables), "
                    f"got {value}."
                )
        if not isinstance(self.particle_seed, int) or not (
            PARTICLE_SEED_RANGE[0] <= self.particle_seed <= PARTICLE_SEED_RANGE[1]
        ):
            raise VisualSettingsError(
                f"particle_seed must be an integer within {PARTICLE_SEED_RANGE}, "
                f"got {self.particle_seed!r}."
            )
        if self.lower_third_position not in LOWER_THIRD_POSITIONS:
            raise VisualSettingsError(
                f"lower_third_position must be one of "
                f"{sorted(LOWER_THIRD_POSITIONS)}, got "
                f"{self.lower_third_position!r}."
            )
        if not isinstance(self.lower_third_enabled, bool):
            raise VisualSettingsError(
                f"lower_third_enabled must be a boolean, got "
                f"{self.lower_third_enabled!r}."
            )
        return self

    def theme_config(self) -> dict:
        """Remotion ThemeConfig for the preset. Colors/fonts honor overrides."""
        self.validate()
        return {
            "primaryColor": self.primary_color,
            "accentColor": self.accent_color,
            "backgroundColor": _PRESET_BACKGROUND,
            "surfaceColor": _PRESET_SURFACE,
            "textColor": _PRESET_TEXT,
            "mutedTextColor": _PRESET_MUTED,
            "headingFont": self.heading_font,
            "bodyFont": self.body_font,
            "captionHighlightColor": self.accent_color,
            "captionBackgroundColor": "rgba(10, 14, 22, 0.78)",
            "chartColors": [self.accent_color, "#8FA3C8", "#5C6B8A",
                            "#B87D4B", "#6E7F8D", "#D8C08A"],
            "springConfig": {"damping": 26, "stiffness": 90, "mass": 1},
            "transitionDuration": float(self.transition_duration),
        }

    def ministry_props(self) -> dict:
        """Card/branding props for the Remotion composition (no file I/O)."""
        self.validate()
        props = {
            "preset": self.visual_preset,
            "name": self.ministry_name,
            "logoPlacement": self.logo_placement,
            "transitionStyle": self.transition_style,
            "transitionDuration": float(self.transition_duration),
            "titlePrimary": self.title_primary,
            "titleSecondary": self.title_secondary,
            "closingPrimary": self.closing_primary,
            "closingSecondary": self.closing_secondary,
            "stillMotionDirection": self.still_motion_direction,
            "stillMotionIntensity": float(self.still_motion_intensity),
            "warmLightIntensity": float(self.warm_light_intensity),
            "particleIntensity": float(self.particle_intensity),
            "particleSeed": int(self.particle_seed),
        }
        if self.ministry_logo:
            props["logo"] = self.ministry_logo
        if self.lower_third_enabled and self.lower_third_name.strip():
            props["lowerThird"] = {
                "name": self.lower_third_name,
                "role": self.lower_third_role,
                "position": self.lower_third_position,
            }
        return props

    def save(self, project_dir: Path) -> Path:
        self.validate()
        project_dir = Path(project_dir)
        project_dir.mkdir(parents=True, exist_ok=True)
        path = project_dir / SETTINGS_FILENAME
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(cls, project_dir: Path) -> "VisualSettings":
        path = Path(project_dir) / SETTINGS_FILENAME
        if not path.exists():
            return cls().validate()
        raw = json.loads(path.read_text(encoding="utf-8"))
        unknown = set(raw) - set(cls.__dataclass_fields__)
        if unknown:
            raise VisualSettingsError(
                f"Unknown visual settings key(s) in {path}: {sorted(unknown)}."
            )
        return cls(**raw).validate()


def map_cuts_for_preset(cuts: list[dict]) -> list[dict]:
    """Deterministically map existing semantic cut types to ministry cards.

    Precedence (no cut is mapped twice, and timing fields never change):

    1. Explicit ``ministry_*`` types are retained as-is.
    2. A cut carrying a scripture ``reference`` becomes ``ministry_scripture``.
    3. An existing ``end_tag`` becomes ``ministry_closing``.
    4. Among the remaining eligible ``hero_title``/``text_card`` cuts: the
       first becomes the title card; the last becomes the closing card ONLY
       when no closing exists yet from rules 1-3; intermediates become
       section cards.
    5. A single remaining eligible cut becomes the title card only — it is
       never doubled up as the closing card.

    Every other cut type (video, images, charts, terminal, …) passes
    through untouched and receives the preset via the theme alone.
    """
    mapped = [dict(cut) for cut in cuts]
    closing_assigned = any(
        cut.get("type") == "ministry_closing" for cut in mapped
    )

    for cut in mapped:
        if cut.get("type") in MINISTRY_TYPES:
            continue  # rule 1
        if cut.get("reference"):
            cut["type"] = "ministry_scripture"  # rule 2
        elif cut.get("type") == "end_tag":
            cut["type"] = "ministry_closing"  # rule 3
            closing_assigned = True

    eligible = [
        i for i, cut in enumerate(mapped)
        if cut.get("type") in _ELIGIBLE_TEXT_TYPES
    ]
    if eligible:
        mapped[eligible[0]]["type"] = "ministry_title"
        rest = eligible[1:]
        if rest and not closing_assigned:
            mapped[rest[-1]]["type"] = "ministry_closing"
            rest = rest[:-1]
        for i in rest:
            mapped[i]["type"] = "ministry_section"
    return mapped
