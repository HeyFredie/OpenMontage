"""Focused mocked tests for ElevenLabs voice discovery/selection.

No real API calls: every network interaction is a fake fetcher; every paid
call is a fake tool. No credential values appear anywhere in fixtures.
"""

import pytest

from lib.narration_settings import NarrationSettings
from tools.audio.elevenlabs_voice_catalog import (
    AccountVoiceNotFoundError,
    ElevenLabsCredentialError,
    PREVIEW_TEXT,
    discover_account_voices,
    generate_premium_preview,
    resolve_account_voice,
)

FAKE_ACCOUNT = {
    "voices": [
        {"voice_id": "v-aaa111", "name": "Rachel", "category": "premade",
         "description": "stock voice", "labels": {"accent": "american"}},
        {"voice_id": "v-bbb222", "name": "Ministry Clone", "category": "cloned",
         "description": "user clone", "labels": {}},
    ]
}


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or FAKE_ACCOUNT

    def json(self):
        return self._payload


def test_discovery_requires_credential(monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    with pytest.raises(ElevenLabsCredentialError) as exc:
        discover_account_voices(fetcher=lambda *a, **k: FakeResponse())
    assert "ELEVENLABS_API_KEY" in str(exc.value)


def test_discovery_returns_metadata_only(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-placeholder")
    calls = {}

    def fake_get(url, headers=None, timeout=None):
        calls["url"] = url
        calls["headers"] = headers
        return FakeResponse()

    voices = discover_account_voices(fetcher=fake_get)
    assert calls["url"].endswith("/v1/voices")
    assert "xi-api-key" in calls["headers"]
    assert [v["voice_id"] for v in voices] == ["v-aaa111", "v-bbb222"]
    assert voices[1]["category"] == "cloned"
    assert voices[0]["labels"] == {"accent": "american"}


def test_discovery_auth_failure_is_non_secret(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-placeholder")
    with pytest.raises(RuntimeError) as exc:
        discover_account_voices(fetcher=lambda *a, **k: FakeResponse(401, {}))
    msg = str(exc.value)
    assert "401" in msg
    assert "test-placeholder" not in msg


def test_resolve_matches_only_exact_voice_id():
    s = NarrationSettings(narration_provider="elevenlabs",
                          narration_voice_id="v-bbb222")
    v = resolve_account_voice(s, FAKE_ACCOUNT["voices"])
    assert v["name"] == "Ministry Clone"


def test_resolve_never_matches_by_name():
    s = NarrationSettings(narration_provider="elevenlabs",
                          narration_voice_id="Ministry Clone")
    with pytest.raises(AccountVoiceNotFoundError, match="Refusing to substitute"):
        resolve_account_voice(s, FAKE_ACCOUNT["voices"])


def test_resolve_missing_voice_errors_with_account_list():
    s = NarrationSettings(narration_provider="elevenlabs",
                          narration_voice_id="v-zzz999")
    with pytest.raises(AccountVoiceNotFoundError, match="v-aaa111"):
        resolve_account_voice(s, FAKE_ACCOUNT["voices"])


def test_preview_requires_explicit_approval(tmp_path):
    s = NarrationSettings(narration_provider="elevenlabs",
                          narration_voice_id="v-bbb222")
    with pytest.raises(PermissionError, match="explicit user approval"):
        generate_premium_preview(s, tmp_path / "p.mp3",
                                 FAKE_ACCOUNT["voices"], approved=False)


def test_preview_routes_through_paid_tool_with_exact_voice(tmp_path):
    s = NarrationSettings(narration_provider="elevenlabs",
                          narration_voice_id="v-bbb222")

    class FakeTool:
        def __init__(self):
            self.inputs = None

        def execute(self, inputs):
            self.inputs = inputs

            class R:
                success = True
                error = None
            return R()

    tool = FakeTool()
    result = generate_premium_preview(
        s, tmp_path / "p.mp3", FAKE_ACCOUNT["voices"],
        approved=True, tool=tool)
    assert tool.inputs["voice_id"] == "v-bbb222"
    assert tool.inputs["text"] == PREVIEW_TEXT
    assert result["voice"]["name"] == "Ministry Clone"


def test_premium_settings_require_explicit_voice_id():
    from lib.narration_settings import NarrationSettingsError
    with pytest.raises(NarrationSettingsError, match="explicit narration_voice_id"):
        NarrationSettings(narration_provider="elevenlabs").validate()


def test_profile_roundtrip_for_ministry_voice(tmp_path):
    from lib.narration_settings import load_voice_profile, save_voice_profile
    s = NarrationSettings(narration_provider="elevenlabs",
                          narration_voice_id="v-bbb222",
                          narration_speed="normal", narration_tone="neutral")
    save_voice_profile("Pastor Fred Ministry Voice", s, base_dir=tmp_path)
    loaded = load_voice_profile("Pastor Fred Ministry Voice", base_dir=tmp_path)
    assert loaded == s


def test_profile_missing_name_errors(tmp_path):
    from lib.narration_settings import (
        NarrationSettingsError, load_voice_profile, save_voice_profile)
    save_voice_profile("Pastor Fred Ministry Voice",
                       NarrationSettings(), base_dir=tmp_path)
    with pytest.raises(NarrationSettingsError, match="not found"):
        load_voice_profile("Other Voice", base_dir=tmp_path)
