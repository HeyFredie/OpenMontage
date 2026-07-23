"""Secure discovery + explicit selection of ElevenLabs account voices.

Security contract:
- The credential is read ONLY from the ELEVENLABS_API_KEY environment
  variable (same convention as tools/audio/elevenlabs_tts.py), used ONLY in
  the request header, and never returned, logged, or written anywhere.
- Discovery is metadata-only (GET /v1/voices): it never generates audio and
  never spends credits.
- Selection is explicit: a voice is matched only by the exact voice_id the
  user chose. Names are never used to guess a match, and no substitution or
  cloning ever happens here.

Premium previews/generation are NOT run at import or discovery time. The
preview path goes through the registered elevenlabs_tts BaseTool so the
existing cost estimate, daily budget gate, and first-paid-use approval apply
unchanged.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

import requests

from lib.narration_settings import NarrationSettings

API_BASE = "https://api.elevenlabs.io/v1"

PREVIEW_TEXT = (
    "Faith rises when the heart agrees with the unchanging Word of God."
)


class ElevenLabsCredentialError(RuntimeError):
    """Credential missing. Message must never contain any part of a key."""


class AccountVoiceNotFoundError(LookupError):
    """The explicitly selected voice_id is not in the account. No substitution."""


def _api_key() -> str:
    key = os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        raise ElevenLabsCredentialError(
            "ELEVENLABS_API_KEY is not configured in the environment. "
            "Set it (e.g. from your .env) before using ElevenLabs narration."
        )
    return key


def discover_account_voices(
    fetcher: Callable[..., Any] | None = None,
) -> list[dict]:
    """Return metadata for voices already in the user's account.

    Metadata only — no audio generation, no credit spend. Each entry:
    name, voice_id, category, description, labels.
    """
    key = _api_key()
    fetch = fetcher or requests.get
    resp = fetch(
        f"{API_BASE}/voices",
        headers={"xi-api-key": key},
        timeout=30,
    )
    status = getattr(resp, "status_code", None)
    if status != 200:
        # Do not echo response bodies for auth errors — they can reflect
        # header contents. Status code + static hint only.
        hint = "invalid or unauthorized credential" if status in (401, 403) \
            else "unexpected API response"
        raise RuntimeError(
            f"ElevenLabs voice discovery failed (HTTP {status}): {hint}."
        )
    payload = resp.json()
    voices = []
    for v in payload.get("voices", []):
        voices.append({
            "name": v.get("name", "(unnamed)"),
            "voice_id": v.get("voice_id", ""),
            "category": v.get("category", "unknown"),
            "description": v.get("description") or "",
            "labels": v.get("labels") or {},
        })
    return voices


def resolve_account_voice(
    settings: NarrationSettings,
    voices: list[dict],
) -> dict:
    """Match ONLY by exact user-selected voice_id. Never by name, never fuzzy."""
    settings.validate()
    if settings.narration_provider != "elevenlabs":
        raise AccountVoiceNotFoundError(
            f"Settings select provider {settings.narration_provider!r}, not "
            "'elevenlabs'."
        )
    for v in voices:
        if v.get("voice_id") == settings.narration_voice_id:
            return v
    available = ", ".join(
        f"{v.get('name')} ({v.get('voice_id')})" for v in voices
    ) or "(none)"
    raise AccountVoiceNotFoundError(
        f"Voice id {settings.narration_voice_id!r} is not in this ElevenLabs "
        f"account. Account voices: {available}. Refusing to substitute or "
        "match by name."
    )


def estimate_preview_cost(text: str = PREVIEW_TEXT) -> float:
    """Estimated cost of the one short preview, via the existing paid tool."""
    from tools.audio.elevenlabs_tts import ElevenLabsTTS
    return ElevenLabsTTS().estimate_cost({"text": text})


def generate_premium_preview(
    settings: NarrationSettings,
    output_path: Path,
    voices: list[dict],
    approved: bool = False,
    tool=None,
) -> dict:
    """One short paid preview — only after explicit user approval.

    Runs through the registered elevenlabs_tts BaseTool so the daily budget
    gate and first-paid-use approval protect the call exactly like any other
    paid generation.
    """
    if not approved:
        raise PermissionError(
            "Premium preview requires explicit user approval after the cost "
            "estimate has been shown. Pass approved=True only once the user "
            "has agreed."
        )
    voice = resolve_account_voice(settings, voices)
    if tool is None:
        from tools.audio.elevenlabs_tts import ElevenLabsTTS
        tool = ElevenLabsTTS()
    result = tool.execute({
        "text": PREVIEW_TEXT,
        "voice_id": voice["voice_id"],
        "output_path": str(output_path),
    })
    if not getattr(result, "success", False):
        raise RuntimeError(
            f"Premium preview failed: {getattr(result, 'error', 'unknown')}"
        )
    return {
        "voice": voice,
        "output": str(output_path),
        "text": PREVIEW_TEXT,
    }
