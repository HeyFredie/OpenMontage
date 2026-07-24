"""Local background-music settings for productions (Phase 3B2).

Strictly local: ``music_path`` must point at a music file already on this
machine. URLs are rejected, nothing is downloaded, and no provider is ever
contacted. An empty ``music_path`` means "no music" — the render pipeline
bypasses the music stage entirely.

Ducking (lowering music under narration) uses fixed, restrained internal
constants in the mixer; the only exposed switch is ``ducking_enabled``.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

SETTINGS_FILENAME = "music_settings.json"

MUSIC_GAIN_RANGE = (-40.0, -8.0)  # dB; conservative maximum, never above -8
FADE_RANGE = (0.0, 10.0)          # seconds
SUPPORTED_MUSIC_SUFFIXES = {
    ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus",
}
_URL_SCHEMES = ("http://", "https://", "ftp://", "ftps://", "file://", "data:")


class MusicSettingsError(ValueError):
    """Invalid or unsupported music settings."""


@dataclass
class MusicSettings:
    music_path: str = ""              # local file only; "" = no music
    music_gain_db: float = -10.0      # audible but restrained under narration
    music_fade_in_seconds: float = 1.5
    music_fade_out_seconds: float = 2.0
    ducking_enabled: bool = True

    @property
    def has_music(self) -> bool:
        return bool(self.music_path.strip())

    def validate(self) -> "MusicSettings":
        path = self.music_path.strip()
        if path and any(path.lower().startswith(s) for s in _URL_SCHEMES):
            raise MusicSettingsError(
                "music_path must be a local file path; URLs and remote "
                "sources are not supported."
            )
        gain = float(self.music_gain_db)
        if not math.isfinite(gain) or not (
            MUSIC_GAIN_RANGE[0] <= gain <= MUSIC_GAIN_RANGE[1]
        ):
            raise MusicSettingsError(
                f"music_gain_db must be within {MUSIC_GAIN_RANGE} dB "
                f"(quiet under narration by design), got {self.music_gain_db}."
            )
        for field in ("music_fade_in_seconds", "music_fade_out_seconds"):
            value = float(getattr(self, field))
            if not math.isfinite(value) or not (
                FADE_RANGE[0] <= value <= FADE_RANGE[1]
            ):
                raise MusicSettingsError(
                    f"{field} must be within {FADE_RANGE} seconds, "
                    f"got {getattr(self, field)}."
                )
        if not isinstance(self.ducking_enabled, bool):
            raise MusicSettingsError(
                f"ducking_enabled must be a boolean, got "
                f"{self.ducking_enabled!r}."
            )
        return self

    def resolve_music_path(self, project_dir: Path) -> Path | None:
        """Local music file path; relative paths resolve from the project."""
        if not self.has_music:
            return None
        self.validate()
        path = Path(self.music_path.strip())
        if not path.is_absolute():
            path = Path(project_dir) / path
        return path

    def save(self, project_dir: Path) -> Path:
        self.validate()
        project_dir = Path(project_dir)
        project_dir.mkdir(parents=True, exist_ok=True)
        path = project_dir / SETTINGS_FILENAME
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(cls, project_dir: Path) -> "MusicSettings":
        path = Path(project_dir) / SETTINGS_FILENAME
        if not path.exists():
            return cls().validate()
        raw = json.loads(path.read_text(encoding="utf-8"))
        unknown = set(raw) - set(cls.__dataclass_fields__)
        if unknown:
            raise MusicSettingsError(
                f"Unknown music settings key(s) in {path.name}: {sorted(unknown)}."
            )
        return cls(**raw).validate()
