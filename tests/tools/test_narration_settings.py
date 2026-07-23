"""Focused tests for lib/narration_settings.py (Phase 1)."""

import pytest

from lib.narration_settings import (
    NarrationSettings,
    NarrationSettingsError,
    PREMIUM_PROVIDERS,
    SPEED_TO_LENGTH_SCALE,
)


def test_defaults_are_valid_and_local():
    s = NarrationSettings().validate()
    assert s.narration_provider == "piper"
    assert s.narration_gender_preference == "unspecified"
    assert s.narration_speed == "normal"
    assert s.narration_tone == "neutral"


def test_unknown_provider_rejected():
    with pytest.raises(NarrationSettingsError, match="Unknown narration_provider"):
        NarrationSettings(narration_provider="clownvoice").validate()


def test_unknown_provider_error_names_premium_contract():
    with pytest.raises(NarrationSettingsError) as exc:
        NarrationSettings(narration_provider="acme_premium_tts").validate()
    msg = str(exc.value)
    assert "opt-in" in msg
    assert "budget-gated" in msg


def test_elevenlabs_is_premium_and_needs_explicit_voice():
    assert "elevenlabs" in PREMIUM_PROVIDERS
    s = NarrationSettings(narration_provider="elevenlabs",
                          narration_voice_id="v-x").validate()
    assert s.is_premium
    with pytest.raises(NarrationSettingsError, match="explicit narration_voice_id"):
        NarrationSettings(narration_provider="elevenlabs").validate()


def test_premium_settings_reject_local_synthesis_params():
    s = NarrationSettings(narration_provider="elevenlabs",
                          narration_voice_id="v-x")
    with pytest.raises(NarrationSettingsError, match="Piper"):
        s.to_synthesis_params()


@pytest.mark.parametrize("field,value", [
    ("narration_gender_preference", "robot"),
    ("narration_speed", "ludicrous"),
    ("narration_tone", "spooky"),
])
def test_invalid_enum_values_rejected(field, value):
    with pytest.raises(NarrationSettingsError):
        NarrationSettings(**{field: value}).validate()


def test_blank_voice_id_rejected():
    with pytest.raises(NarrationSettingsError, match="blank"):
        NarrationSettings(narration_voice_id="   ").validate()


@pytest.mark.parametrize("speed", list(SPEED_TO_LENGTH_SCALE))
def test_speed_maps_to_length_scale(speed):
    params = NarrationSettings(narration_speed=speed).to_synthesis_params()
    assert params["length_scale"] == SPEED_TO_LENGTH_SCALE[speed]


def test_neutral_tone_adds_no_noise_overrides():
    params = NarrationSettings(narration_tone="neutral").to_synthesis_params()
    assert "noise_scale" not in params and "noise_w_scale" not in params


def test_non_neutral_tone_sets_supported_noise_params():
    params = NarrationSettings(narration_tone="steady").to_synthesis_params()
    assert params["noise_scale"] == 0.5
    assert params["noise_w_scale"] == 0.6


def test_save_load_roundtrip(tmp_path):
    s = NarrationSettings(narration_voice_id="en_US-lessac-medium",
                          narration_speed="slow", narration_tone="warm")
    path = s.save(tmp_path)
    assert path.exists()
    loaded = NarrationSettings.load(tmp_path)
    assert loaded == s


def test_load_missing_file_returns_defaults(tmp_path):
    assert NarrationSettings.load(tmp_path) == NarrationSettings()


def test_load_rejects_unknown_keys(tmp_path):
    (tmp_path / "narration_settings.json").write_text(
        '{"narration_provider": "piper", "surprise_key": 1}', encoding="utf-8")
    with pytest.raises(NarrationSettingsError, match="surprise_key"):
        NarrationSettings.load(tmp_path)
