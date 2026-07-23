"""Reusable per-project narration settings (Phase 1: local Piper only).

The schema reserves room for future premium narration providers, but Phase 1
refuses them fail-closed: any future premium provider must be explicitly
opt-in, cost-estimated before use, and protected by the existing budget gate
(lib/budget_gate.py). Nothing here may bypass that contract.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

SETTINGS_FILENAME = "narration_settings.json"

# Providers usable today. Local providers cost $0. Premium providers are
# explicitly opt-in (the user must set narration_provider themselves), must be
# cost-estimated before any generation, and every paid call goes through the
# daily budget gate + first-paid-use approval enforced by BaseTool/budget_gate.
LOCAL_PROVIDERS = {"piper"}
PREMIUM_PROVIDERS = {"elevenlabs"}
_KNOWN_PROVIDERS = LOCAL_PROVIDERS | PREMIUM_PROVIDERS

PROFILES_FILENAME = "narration_profiles.json"

GENDER_PREFERENCES = {"male", "female", "unspecified"}

# Speed presets map to Piper's length_scale (larger = slower speech).
SPEED_TO_LENGTH_SCALE = {"slow": 1.25, "normal": 1.0, "fast": 0.85}

# Tone presets map to synthesis parameters the local engine actually supports
# (Piper inference noise settings). No preset invents capability the installed
# model does not have; "neutral" uses the voice's own trained defaults.
TONE_TO_INFERENCE = {
    "neutral": {},
    "warm": {"noise_scale": 0.75, "noise_w_scale": 0.9},
    "steady": {"noise_scale": 0.5, "noise_w_scale": 0.6},
}


class NarrationSettingsError(ValueError):
    """Invalid or unsupported narration settings."""


@dataclass
class NarrationSettings:
    narration_provider: str = "piper"
    narration_voice_id: str | None = None
    narration_gender_preference: str = "unspecified"
    narration_speed: str = "normal"
    narration_tone: str = "neutral"

    @property
    def is_premium(self) -> bool:
        return self.narration_provider in PREMIUM_PROVIDERS

    def validate(self) -> "NarrationSettings":
        if self.narration_provider not in _KNOWN_PROVIDERS:
            raise NarrationSettingsError(
                f"Unknown narration_provider {self.narration_provider!r}. "
                f"Local: {sorted(LOCAL_PROVIDERS)}; "
                f"premium (opt-in, cost-estimated, budget-gated): "
                f"{sorted(PREMIUM_PROVIDERS)}."
            )
        if self.is_premium and not self.narration_voice_id:
            raise NarrationSettingsError(
                f"Premium provider {self.narration_provider!r} requires an "
                "explicit narration_voice_id. Voices are never chosen "
                "implicitly for paid narration."
            )
        if self.narration_gender_preference not in GENDER_PREFERENCES:
            raise NarrationSettingsError(
                f"narration_gender_preference must be one of "
                f"{sorted(GENDER_PREFERENCES)}, got "
                f"{self.narration_gender_preference!r}."
            )
        if self.narration_speed not in SPEED_TO_LENGTH_SCALE:
            raise NarrationSettingsError(
                f"narration_speed must be one of "
                f"{sorted(SPEED_TO_LENGTH_SCALE)}, got {self.narration_speed!r}."
            )
        if self.narration_tone not in TONE_TO_INFERENCE:
            raise NarrationSettingsError(
                f"narration_tone must be one of {sorted(TONE_TO_INFERENCE)}, "
                f"got {self.narration_tone!r}."
            )
        if self.narration_voice_id is not None and not str(self.narration_voice_id).strip():
            raise NarrationSettingsError("narration_voice_id may not be blank.")
        return self

    def to_synthesis_params(self) -> dict:
        """Engine parameters for the local Piper engine only."""
        self.validate()
        if self.is_premium:
            raise NarrationSettingsError(
                "to_synthesis_params() maps to local Piper parameters; premium "
                "providers translate speed/tone in their own catalog module."
            )
        params: dict = {"length_scale": SPEED_TO_LENGTH_SCALE[self.narration_speed]}
        params.update(TONE_TO_INFERENCE[self.narration_tone])
        return params

    def save(self, project_dir: Path) -> Path:
        self.validate()
        project_dir = Path(project_dir)
        project_dir.mkdir(parents=True, exist_ok=True)
        path = project_dir / SETTINGS_FILENAME
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(cls, project_dir: Path) -> "NarrationSettings":
        path = Path(project_dir) / SETTINGS_FILENAME
        if not path.exists():
            return cls().validate()
        raw = json.loads(path.read_text(encoding="utf-8"))
        known = {f for f in cls.__dataclass_fields__}
        unknown = set(raw) - known
        if unknown:
            raise NarrationSettingsError(
                f"Unknown narration settings key(s) in {path}: {sorted(unknown)}."
            )
        return cls(**raw).validate()


# ---------------------------------------------------------------------------
# Named voice profiles (machine-wide defaults, e.g. "Pastor Fred Ministry
# Voice"). Profiles store settings only — never credentials.
# ---------------------------------------------------------------------------

def _profiles_path(base_dir: Path | None = None) -> Path:
    base = Path(base_dir) if base_dir else Path(__file__).resolve().parent.parent / "pipeline"
    return base / PROFILES_FILENAME


def save_voice_profile(
    name: str, settings: NarrationSettings, base_dir: Path | None = None
) -> Path:
    if not name.strip():
        raise NarrationSettingsError("Profile name may not be blank.")
    settings.validate()
    path = _profiles_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    profiles = {}
    if path.exists():
        profiles = json.loads(path.read_text(encoding="utf-8"))
    profiles[name] = asdict(settings)
    path.write_text(json.dumps(profiles, indent=2), encoding="utf-8")
    return path


def load_voice_profile(name: str, base_dir: Path | None = None) -> NarrationSettings:
    path = _profiles_path(base_dir)
    if not path.exists():
        raise NarrationSettingsError(
            f"No voice profiles saved yet (missing {path.name})."
        )
    profiles = json.loads(path.read_text(encoding="utf-8"))
    if name not in profiles:
        raise NarrationSettingsError(
            f"Voice profile {name!r} not found. Saved profiles: "
            f"{sorted(profiles) or '(none)'}."
        )
    return NarrationSettings(**profiles[name]).validate()
