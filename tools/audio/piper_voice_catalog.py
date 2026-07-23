"""Discovery, explicit selection, and short previews for installed Piper voices.

Rules enforced here:
- Gender metadata is never invented. A voice's gender comes only from its
  config JSON (``gender`` key) or an optional user-provided sidecar file
  ``<voice>.meta.json``; otherwise it is reported as ``"unknown"``.
- Selection never silently substitutes: if the requested voice (or a gender
  preference) cannot be satisfied by installed metadata, an error is raised
  listing what IS installed.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from lib.narration_settings import NarrationSettings

AUDITION_TEXT = (
    "Nothing is impossible with God. His Word remains true, His promises "
    "remain sure, and faith still opens the door to the miraculous."
)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent


class VoiceNotFoundError(LookupError):
    """The explicitly requested voice is not installed. No substitution."""


class VoiceSelectionError(LookupError):
    """A voice could not be chosen unambiguously from installed voices."""


class PreviewGenerationError(RuntimeError):
    """Local preview synthesis failed."""


@dataclass
class VoiceInfo:
    voice_id: str
    display_name: str
    language_code: str
    language_name: str
    quality: str
    gender: str  # "male" / "female" / "unknown" — never guessed
    num_speakers: int
    model_path: str
    config_path: str

    def to_dict(self) -> dict:
        return asdict(self)


def default_search_paths() -> list[Path]:
    paths = [_REPO_ROOT, Path.home() / ".piper" / "models"]
    env_dir = os.environ.get("PIPER_VOICES_DIR")
    if env_dir:
        paths.append(Path(env_dir))
    return paths


def _read_gender(config: dict, model_path: Path) -> str:
    for key in ("gender", "speaker_gender"):
        value = config.get(key)
        if isinstance(value, str) and value.strip().lower() in ("male", "female"):
            return value.strip().lower()
    sidecar = model_path.with_suffix("").with_suffix(".meta.json") \
        if model_path.suffix == ".onnx" else None
    meta_path = Path(str(model_path) + ".meta.json")
    for candidate in filter(None, [sidecar, meta_path]):
        if candidate.exists():
            try:
                meta = json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            value = str(meta.get("gender", "")).strip().lower()
            if value in ("male", "female"):
                return value
    return "unknown"


def discover_voices(search_paths: list[Path] | None = None) -> list[VoiceInfo]:
    """Scan for installed Piper voice models (.onnx + config JSON)."""
    voices: dict[str, VoiceInfo] = {}
    for root in search_paths or default_search_paths():
        root = Path(root)
        if not root.is_dir():
            continue
        for model in sorted(root.glob("*.onnx")):
            config_path = Path(str(model) + ".json")
            if not config_path.exists():
                config_path = model.with_suffix(".json")
            if not config_path.exists():
                continue  # model without config is not usable by piper
            try:
                config = json.loads(config_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if "phoneme_id_map" not in config and "num_symbols" not in config:
                continue  # JSON exists but is not a piper voice config
            lang = config.get("language", {}) or {}
            voice_id = model.stem
            info = VoiceInfo(
                voice_id=voice_id,
                display_name=voice_id.replace("_", " ").replace("-", " "),
                language_code=lang.get("code", "unknown"),
                language_name=lang.get("name_english", "unknown"),
                quality=(config.get("audio", {}) or {}).get("quality", "unknown"),
                gender=_read_gender(config, model),
                num_speakers=int(config.get("num_speakers", 1) or 1),
                model_path=str(model),
                config_path=str(config_path),
            )
            voices.setdefault(voice_id, info)  # first hit wins per voice_id
    return list(voices.values())


def resolve_voice(
    settings: NarrationSettings,
    voices: list[VoiceInfo] | None = None,
) -> VoiceInfo:
    """Choose the exact voice the settings ask for — or raise. Never substitute."""
    settings.validate()
    if voices is None:
        voices = discover_voices()
    installed = ", ".join(v.voice_id for v in voices) or "(none)"

    if settings.narration_voice_id:
        for v in voices:
            if v.voice_id == settings.narration_voice_id:
                return v
        raise VoiceNotFoundError(
            f"Requested voice {settings.narration_voice_id!r} is not installed. "
            f"Installed voices: {installed}. Refusing to substitute another voice."
        )

    if not voices:
        raise VoiceSelectionError(
            "No Piper voices are installed. Install one (e.g. place the .onnx "
            "and .onnx.json in the repo root or ~/.piper/models) and retry."
        )

    pref = settings.narration_gender_preference
    if pref in ("male", "female"):
        matches = [v for v in voices if v.gender == pref]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            unknowns = [v.voice_id for v in voices if v.gender == "unknown"]
            raise VoiceSelectionError(
                f"No installed voice has gender metadata matching {pref!r}. "
                f"Installed voices: {installed}. "
                + (f"Voices with unknown gender: {', '.join(unknowns)}. "
                   f"Add a '<voice>.onnx.meta.json' sidecar with a 'gender' "
                   f"field, or select narration_voice_id explicitly. "
                   if unknowns else "")
                + "Refusing to guess."
            )
        raise VoiceSelectionError(
            f"Multiple installed voices match gender {pref!r}: "
            f"{', '.join(v.voice_id for v in matches)}. "
            "Set narration_voice_id to choose one explicitly."
        )

    if len(voices) == 1:
        return voices[0]
    raise VoiceSelectionError(
        f"Multiple voices installed ({installed}) and no narration_voice_id "
        "set. Set narration_voice_id to choose one explicitly."
    )


def _piper_executable() -> str:
    exe = shutil.which("piper")
    if exe:
        return exe
    venv_exe = _REPO_ROOT / ".venv" / "Scripts" / "piper.exe"
    if venv_exe.exists():
        return str(venv_exe)
    raise PreviewGenerationError(
        "Piper executable not found on PATH or in .venv/Scripts. "
        "Install with: pip install piper-tts"
    )


def generate_preview(
    settings: NarrationSettings,
    output_path: Path,
    voices: list[VoiceInfo] | None = None,
    text: str = AUDITION_TEXT,
    runner=subprocess.run,
) -> dict:
    """Synthesize the audition text with the exact selected voice."""
    voice = resolve_voice(settings, voices=voices)
    params = settings.to_synthesis_params()
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        _piper_executable(),
        "-m", voice.model_path,
        "-f", str(output_path),
        "--length-scale", str(params["length_scale"]),
        "--sentence-silence", "0.4",
    ]
    if "noise_scale" in params:
        cmd += ["--noise-scale", str(params["noise_scale"])]
    if "noise_w_scale" in params:
        cmd += ["--noise-w-scale", str(params["noise_w_scale"])]

    proc = runner(cmd, input=text, capture_output=True, text=True, timeout=120)
    if getattr(proc, "returncode", 1) != 0:
        raise PreviewGenerationError(
            f"Piper preview failed (exit {proc.returncode}): {proc.stderr}"
        )
    if not output_path.exists():
        raise PreviewGenerationError(f"Preview output missing: {output_path}")
    return {
        "voice": voice.to_dict(),
        "output": str(output_path),
        "synthesis_params": params,
        "text": text,
    }
