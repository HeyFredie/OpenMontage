"""Focused tests for tools/audio/piper_voice_catalog.py (Phase 1)."""

import json

import pytest

from lib.narration_settings import NarrationSettings
from tools.audio.piper_voice_catalog import (
    AUDITION_TEXT,
    PreviewGenerationError,
    VoiceNotFoundError,
    VoiceSelectionError,
    discover_voices,
    generate_preview,
    resolve_voice,
)


def make_voice(tmp_path, voice_id, gender=None, language_code="en_US",
               sidecar_gender=None):
    model = tmp_path / f"{voice_id}.onnx"
    model.write_bytes(b"fake-onnx")
    config = {
        "audio": {"sample_rate": 22050, "quality": "medium"},
        "num_symbols": 256,
        "num_speakers": 1,
        "language": {"code": language_code, "name_english": "English"},
        "dataset": voice_id,
    }
    if gender:
        config["gender"] = gender
    (tmp_path / f"{voice_id}.onnx.json").write_text(
        json.dumps(config), encoding="utf-8")
    if sidecar_gender:
        (tmp_path / f"{voice_id}.onnx.meta.json").write_text(
            json.dumps({"gender": sidecar_gender}), encoding="utf-8")
    return model


def test_discover_reads_metadata_and_unknown_gender(tmp_path):
    make_voice(tmp_path, "en_US-alpha-medium")
    voices = discover_voices([tmp_path])
    assert len(voices) == 1
    v = voices[0]
    assert v.voice_id == "en_US-alpha-medium"
    assert v.language_code == "en_US"
    assert v.quality == "medium"
    assert v.gender == "unknown"  # never invented


def test_discover_reads_gender_from_config_and_sidecar(tmp_path):
    make_voice(tmp_path, "voice-config-gender", gender="female")
    make_voice(tmp_path, "voice-sidecar-gender", sidecar_gender="male")
    by_id = {v.voice_id: v for v in discover_voices([tmp_path])}
    assert by_id["voice-config-gender"].gender == "female"
    assert by_id["voice-sidecar-gender"].gender == "male"


def test_discover_skips_model_without_config(tmp_path):
    (tmp_path / "orphan.onnx").write_bytes(b"fake")
    assert discover_voices([tmp_path]) == []


def test_explicit_voice_id_resolves_exactly(tmp_path):
    make_voice(tmp_path, "en_US-alpha-medium")
    make_voice(tmp_path, "en_US-beta-medium")
    voices = discover_voices([tmp_path])
    s = NarrationSettings(narration_voice_id="en_US-beta-medium")
    assert resolve_voice(s, voices).voice_id == "en_US-beta-medium"


def test_missing_explicit_voice_errors_no_substitution(tmp_path):
    make_voice(tmp_path, "en_US-alpha-medium")
    voices = discover_voices([tmp_path])
    s = NarrationSettings(narration_voice_id="en_GB-ghost-high")
    with pytest.raises(VoiceNotFoundError, match="Refusing to substitute"):
        resolve_voice(s, voices)


def test_gender_preference_with_only_unknown_metadata_errors(tmp_path):
    make_voice(tmp_path, "en_US-alpha-medium")  # gender unknown
    voices = discover_voices([tmp_path])
    s = NarrationSettings(narration_gender_preference="female")
    with pytest.raises(VoiceSelectionError, match="Refusing to guess"):
        resolve_voice(s, voices)


def test_gender_preference_resolves_unique_match(tmp_path):
    make_voice(tmp_path, "en_US-lady-medium", gender="female")
    make_voice(tmp_path, "en_US-alpha-medium")
    voices = discover_voices([tmp_path])
    s = NarrationSettings(narration_gender_preference="female")
    assert resolve_voice(s, voices).voice_id == "en_US-lady-medium"


def test_unspecified_single_voice_resolves(tmp_path):
    make_voice(tmp_path, "en_US-alpha-medium")
    voices = discover_voices([tmp_path])
    assert resolve_voice(NarrationSettings(), voices).voice_id == "en_US-alpha-medium"


def test_unspecified_multiple_voices_requires_explicit_choice(tmp_path):
    make_voice(tmp_path, "en_US-alpha-medium")
    make_voice(tmp_path, "en_US-beta-medium")
    voices = discover_voices([tmp_path])
    with pytest.raises(VoiceSelectionError, match="explicitly"):
        resolve_voice(NarrationSettings(), voices)


def test_no_voices_installed_errors():
    with pytest.raises(VoiceSelectionError, match="No Piper voices"):
        resolve_voice(NarrationSettings(), voices=[])


def test_generate_preview_builds_exact_command(tmp_path):
    make_voice(tmp_path, "en_US-alpha-medium")
    voices = discover_voices([tmp_path])
    out = tmp_path / "preview.wav"
    calls = {}

    def fake_runner(cmd, **kwargs):
        calls["cmd"] = cmd
        calls["input"] = kwargs.get("input")
        out.write_bytes(b"RIFFfake")

        class P:
            returncode = 0
            stderr = ""
        return P()

    s = NarrationSettings(narration_voice_id="en_US-alpha-medium",
                          narration_speed="fast", narration_tone="steady")
    result = generate_preview(s, out, voices=voices, runner=fake_runner)
    cmd = calls["cmd"]
    assert str(voices[0].model_path) in cmd
    assert "--length-scale" in cmd and "0.85" in cmd
    assert "--noise-scale" in cmd and "0.5" in cmd
    assert "--noise-w-scale" in cmd and "0.6" in cmd
    assert calls["input"] == AUDITION_TEXT
    assert result["voice"]["voice_id"] == "en_US-alpha-medium"
    assert result["output"] == str(out)


def test_generate_preview_surfaces_engine_failure(tmp_path):
    make_voice(tmp_path, "en_US-alpha-medium")
    voices = discover_voices([tmp_path])

    def failing_runner(cmd, **kwargs):
        class P:
            returncode = 3
            stderr = "boom"
        return P()

    s = NarrationSettings(narration_voice_id="en_US-alpha-medium")
    with pytest.raises(PreviewGenerationError, match="exit 3"):
        generate_preview(s, tmp_path / "p.wav", voices=voices,
                         runner=failing_runner)
