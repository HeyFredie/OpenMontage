"""OpenAI text-to-speech provider tool."""

from __future__ import annotations

import math
import os
import time
from pathlib import Path
from typing import Any, Optional

from tools.base_tool import (
    BaseTool,
    Determinism,
    ExecutionMode,
    ResourceProfile,
    RetryPolicy,
    ToolResult,
    ToolRuntime,
    ToolStability,
    ToolStatus,
    ToolTier,
)


class OpenAITTS(BaseTool):
    name = "openai_tts"
    version = "0.1.0"
    tier = ToolTier.VOICE
    capability = "tts"
    provider = "openai"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.STOCHASTIC
    runtime = ToolRuntime.API

    dependencies = []
    install_instructions = (
        "Set the OPENAI_API_KEY environment variable:\n"
        "  export OPENAI_API_KEY=your_key_here\n"
        "Get a key at https://platform.openai.com/"
    )
    fallback = "piper_tts"
    fallback_tools = ["piper_tts"]
    agent_skills = ["openai-docs"]

    capabilities = [
        "text_to_speech",
        "voice_selection",
    ]
    supports = {
        "voice_cloning": False,
        "multilingual": True,
        "offline": False,
        "native_audio": True,
    }
    best_for = [
        "general narration fallback",
        "API-based production when ElevenLabs is unavailable",
    ]
    not_good_for = [
        "voice clone matching",
        "fully offline production",
    ]

    # --- Authoritative pricing & safety bounds (consumed by the budget gate) ---
    # Only models with an authoritative, defensible per-character price are
    # enabled this milestone. gpt-4o-mini-tts is intentionally absent: its cost
    # is token- and audio-output-based, so it needs a dedicated bound before it
    # can be safely enabled. Any model not listed here is refused before the
    # OpenAI client is constructed -- we never apply an assumed rate.
    MODEL_PRICE_PER_CHAR = {
        "tts-1": 0.000015,      # $15 / 1M characters
        "tts-1-hd": 0.000030,   # $30 / 1M characters
    }
    # Cinematic-narration default: the higher-fidelity model.
    DEFAULT_MODEL = "tts-1-hd"
    # OpenAI's hard per-request input limit. Oversized text is rejected, never
    # truncated.
    MAX_INPUT_CHARS = 4096

    input_schema = {
        "type": "object",
        "required": ["text"],
        "properties": {
            "text": {"type": "string", "maxLength": MAX_INPUT_CHARS},
            "voice": {
                "type": "string",
                "default": "alloy",
                "description": "OpenAI voice name",
            },
            "model": {
                "type": "string",
                "default": DEFAULT_MODEL,
                "enum": list(MODEL_PRICE_PER_CHAR),
                "description": (
                    "OpenAI speech model. Restricted to models with authoritative "
                    "per-character pricing (tts-1, tts-1-hd)."
                ),
            },
            "format": {
                "type": "string",
                "default": "mp3",
                "enum": ["mp3", "wav", "pcm"],
                "description": "Backward-compatible alias for response_format.",
            },
            "response_format": {
                "type": "string",
                "default": "mp3",
                "enum": ["mp3", "opus", "aac", "flac", "wav", "pcm"],
                "description": "OpenAI speech response_format.",
            },
            "instructions": {
                "type": "string",
                "description": (
                    "Delivery instructions. NOT supported by tts-1 / tts-1-hd; a "
                    "non-empty value is rejected before dispatch this milestone."
                ),
            },
            "speed": {
                "type": "number",
                "default": 1.0,
                "minimum": 0.25,
                "maximum": 4.0,
                "description": "OpenAI speech speed multiplier.",
            },
            "output_path": {"type": "string"},
        },
    }

    resource_profile = ResourceProfile(
        cpu_cores=1, ram_mb=256, vram_mb=0, disk_mb=50, network_required=True
    )
    retry_policy = RetryPolicy(max_retries=2, retryable_errors=["rate_limit", "timeout"])
    idempotency_key_fields = ["text", "voice", "model", "format", "response_format", "instructions", "speed"]
    side_effects = ["writes audio file to output_path", "calls OpenAI API"]
    user_visible_verification = ["Listen to generated audio for intelligibility and tone"]

    def get_status(self) -> ToolStatus:
        if os.environ.get("OPENAI_API_KEY"):
            return ToolStatus.AVAILABLE
        return ToolStatus.UNAVAILABLE

    def _rate_per_char(self, model: str) -> Optional[float]:
        """Authoritative per-character USD rate, or None if the model is unpriced."""
        return self.MODEL_PRICE_PER_CHAR.get(model)

    @staticmethod
    def _ceil_to_usd(amount: float) -> float:
        """Round a dollar amount UP to 4 decimals (never to nearest).

        The reserved upper bound must never sit a fraction below the true worst
        case, so any fractional cent-thousandth rounds up. The 1e-9 nudge
        absorbs binary float dust so an exact value is not bumped a whole unit.
        """
        return math.ceil(amount * 10000 - 1e-9) / 10000

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        rate = self._rate_per_char(inputs.get("model", self.DEFAULT_MODEL))
        if rate is None:
            # Unpriced model -> refused before any billable dispatch, so no
            # spend is estimated (and no assumed rate is invented).
            return 0.0
        return round(len(str(inputs.get("text") or "")) * rate, 4)

    def max_cost_usd(self, inputs: dict[str, Any]) -> Optional[float]:
        """Upper bound = actual chars x authoritative rate x (1 + max_retries).

        One execute() can bill up to (1 + retry_policy.max_retries) provider
        requests -- the SAME value handed to the OpenAI client's max_retries --
        so the bound multiplies the per-request price by exactly that, then
        rounds UP. Returns None for an unpriced model: the gate then fails
        closed rather than letting an unbounded call reach the provider.
        """
        rate = self._rate_per_char(inputs.get("model", self.DEFAULT_MODEL))
        if rate is None:
            return None
        chars = len(str(inputs.get("text") or ""))
        attempts = 1 + max(0, self.retry_policy.max_retries)
        return self._ceil_to_usd(chars * rate * attempts)

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        if not os.environ.get("OPENAI_API_KEY"):
            return ToolResult(success=False, error="No OpenAI API key. " + self.install_instructions)

        start = time.time()
        try:
            result = self._generate(inputs)
        except Exception as exc:
            return ToolResult(success=False, error=f"OpenAI TTS failed: {exc}")

        result.duration_seconds = round(time.time() - start, 2)
        result.cost_usd = self.estimate_cost(inputs)
        return result

    def _generate(self, inputs: dict[str, Any]) -> ToolResult:
        text = inputs["text"]
        model = inputs.get("model", self.DEFAULT_MODEL)

        # All fail-closed checks run BEFORE importing/constructing the client or
        # dispatching any request.
        if len(text) > self.MAX_INPUT_CHARS:
            return ToolResult(
                success=False,
                error=(
                    f"OpenAI TTS input is {len(text)} characters, over the "
                    f"{self.MAX_INPUT_CHARS}-character limit. Split the text into "
                    f"shorter segments; it is rejected, not truncated."
                ),
            )
        if model not in self.MODEL_PRICE_PER_CHAR:
            return ToolResult(
                success=False,
                error=(
                    f"OpenAI TTS model {model!r} has no authoritative per-character "
                    f"price in this milestone and is refused before dispatch. "
                    f"Supported: {', '.join(self.MODEL_PRICE_PER_CHAR)}. "
                    f"(gpt-4o-mini-tts needs a token-and-audio-output-aware bound "
                    f"before it can be enabled.)"
                ),
            )
        if inputs.get("instructions"):
            return ToolResult(
                success=False,
                error=(
                    f"OpenAI TTS delivery 'instructions' are not supported by "
                    f"{model}; only gpt-4o-mini-tts accepts them, and it is not "
                    f"enabled this milestone. Omit 'instructions'."
                ),
            )

        from openai import OpenAI

        from tools.analysis.audio_probe import probe_duration

        voice = inputs.get("voice", "alloy")
        fmt = inputs.get("response_format") or inputs.get("format", "mp3")

        client = OpenAI(max_retries=self.retry_policy.max_retries)
        output_path = Path(inputs.get("output_path", f"openai_tts.{fmt}"))
        output_path.parent.mkdir(parents=True, exist_ok=True)

        kwargs: dict[str, Any] = {
            "model": model,
            "voice": voice,
            "input": text,
            "response_format": fmt,
        }
        if inputs.get("instructions"):
            kwargs["instructions"] = inputs["instructions"]
        if inputs.get("speed") and inputs["speed"] != 1.0:
            kwargs["speed"] = inputs["speed"]

        with client.audio.speech.with_streaming_response.create(**kwargs) as response:
            response.stream_to_file(output_path)

        audio_duration = probe_duration(output_path)

        return ToolResult(
            success=True,
            data={
                "provider": self.provider,
                "model": model,
                "voice": voice,
                "format": fmt,
                "response_format": fmt,
                "instructions": inputs.get("instructions"),
                "speed": inputs.get("speed", 1.0),
                "text_length": len(text),
                "audio_duration_seconds": round(audio_duration, 2) if audio_duration else None,
                "output": str(output_path),
            },
            artifacts=[str(output_path)],
            model=model,
        )
