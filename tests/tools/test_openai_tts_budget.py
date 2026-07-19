"""Budget-boundedness + fail-closed contract for OpenAI TTS narration.

This milestone enables ONLY the two character-priced models, tts-1 and
tts-1-hd (default). These tests prove the tool is safe under the daily hard
cap: cost is bounded per call and rounded UP, the provider client is capped to
the same retry count the bound assumes, oversized text / unpriced models /
delivery instructions are refused before any client is built, and nothing
touches the network or a real key. The gate stays fully in force via the
`budget_gate_isolated` fixture; tests approve the tool through the gate's own
API rather than disabling a safeguard.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.audio.openai_tts import OpenAITTS

# The 12-15s reverent narration sample this milestone ships with (154 chars).
SAMPLE = (
    "Be still, and know that I am God. In the quiet, let the noise of the "
    "world fall away. Breathe. You are held. You are known. And you are "
    "never, ever alone."
)
# config.yaml -> budget.single_action_approval_usd. Asserted directly so the
# production ceiling is proven, not the fixture's looser $5.00 test ceiling.
PRODUCTION_SINGLE_ACTION_USD = 0.50


# ============ Pure cost-contract unit tests (no gate, no network) ============

class TestCostBound:
    def test_default_model_is_tts_1_hd(self):
        tool = OpenAITTS()
        assert tool.DEFAULT_MODEL == "tts-1-hd"
        assert tool.input_schema["properties"]["model"]["default"] == "tts-1-hd"
        # Default path prices via tts-1-hd's authoritative rate.
        assert tool.estimate_cost({"text": "a" * 100}) == pytest.approx(round(100 * 0.000030, 4))

    def test_exact_upward_rounded_bound_tts_1_hd_at_max_chars(self):
        tool = OpenAITTS()
        bound = tool.max_cost_usd({"text": "a" * 4096, "model": "tts-1-hd"})
        # 4096 * 0.000030 * 3 = 0.36864, rounded UP to 0.3687.
        assert bound >= 0.3687
        assert bound == pytest.approx(0.3687)
        assert bound < PRODUCTION_SINGLE_ACTION_USD

    def test_exact_bound_tts_1_at_max_chars(self):
        tool = OpenAITTS()
        bound = tool.max_cost_usd({"text": "a" * 4096, "model": "tts-1"})
        # 4096 * 0.000015 * 3 = 0.18432, rounded UP to 0.1844.
        assert bound >= 0.1844
        assert bound == pytest.approx(0.1844)

    def test_bound_changes_with_actual_text_length(self):
        tool = OpenAITTS()
        short = tool.max_cost_usd({"text": "a" * 100, "model": "tts-1-hd"})
        long = tool.max_cost_usd({"text": "a" * 200, "model": "tts-1-hd"})
        assert long > short

    def test_bound_scales_with_retry_count(self, monkeypatch):
        tool = OpenAITTS()
        base = tool.max_cost_usd({"text": "a" * 1000, "model": "tts-1-hd"})   # (1 + 2)
        monkeypatch.setattr(tool.retry_policy, "max_retries", 5)
        raised = tool.max_cost_usd({"text": "a" * 1000, "model": "tts-1-hd"})  # (1 + 5)
        assert raised == pytest.approx(base * 2)

    def test_bound_is_always_at_least_estimate(self):
        tool = OpenAITTS()
        for model in tool.MODEL_PRICE_PER_CHAR:
            for n in (1, 2, 3, 50, 500, tool.MAX_INPUT_CHARS):
                inputs = {"text": "a" * n, "model": model}
                assert tool.max_cost_usd(inputs) >= tool.estimate_cost(inputs)

    def test_unpriced_models_get_no_assumed_rate(self):
        tool = OpenAITTS()
        for model in ("gpt-4o-mini-tts", "totally-made-up-model"):
            assert tool.max_cost_usd({"text": SAMPLE, "model": model}) is None
            assert tool.estimate_cost({"text": SAMPLE, "model": model}) == 0.0

    def test_schema_declares_limits(self):
        tool = OpenAITTS()
        props = tool.input_schema["properties"]
        assert props["text"]["maxLength"] == 4096
        assert set(props["model"]["enum"]) == {"tts-1", "tts-1-hd"}


# ============ Fake OpenAI client: no network, no real key ============

@pytest.fixture
def fake_openai(monkeypatch):
    """Replace openai.OpenAI + the audio probe so execute() never hits the net.

    Records every client construction (to assert max_retries) and every
    speech-create call (to assert whether the provider was dispatched).
    """
    record = {"clients": [], "create_kwargs": []}

    class FakeStreaming:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def stream_to_file(self, path):
            Path(path).write_bytes(b"ID3fake-mp3-bytes")

    class FakeWithStreamingResponse:
        def create(self, **kwargs):
            record["create_kwargs"].append(kwargs)
            return FakeStreaming()

    class FakeSpeech:
        with_streaming_response = FakeWithStreamingResponse()

    class FakeAudio:
        speech = FakeSpeech()

    class FakeClient:
        def __init__(self, **kwargs):
            record["clients"].append(kwargs)
            self.audio = FakeAudio()

    monkeypatch.setattr("openai.OpenAI", FakeClient)
    monkeypatch.setattr("tools.analysis.audio_probe.probe_duration", lambda p: 14.0)
    # Deliberately fake key: proves execute() never needs a real credential.
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-a-real-key")
    return record


class TestExecuteFailClosed:
    def test_oversized_text_fails_before_client_construction(
        self, budget_gate_isolated, fake_openai, tmp_path
    ):
        budget_gate_isolated.approve_tool("openai_tts")
        tool = OpenAITTS()
        result = tool.execute({
            "text": "a" * (tool.MAX_INPUT_CHARS + 1),
            "model": "tts-1-hd",
            "output_path": str(tmp_path / "n.mp3"),
        })
        assert not result.success
        assert str(tool.MAX_INPUT_CHARS) in result.error
        assert fake_openai["clients"] == [], "client must never be constructed"
        assert fake_openai["create_kwargs"] == [], "provider must not be dispatched"

    def test_gpt_4o_mini_tts_fails_before_client_construction(
        self, budget_gate_isolated, fake_openai, tmp_path
    ):
        budget_gate_isolated.approve_tool("openai_tts")
        tool = OpenAITTS()
        result = tool.execute({
            "text": SAMPLE,
            "model": "gpt-4o-mini-tts",
            "output_path": str(tmp_path / "n.mp3"),
        })
        assert not result.success
        assert "gpt-4o-mini-tts" in result.error
        assert fake_openai["clients"] == [], "client must never be constructed"
        assert fake_openai["create_kwargs"] == [], "provider must not be dispatched"

    def test_unknown_model_fails_before_client_construction(
        self, budget_gate_isolated, fake_openai, tmp_path
    ):
        budget_gate_isolated.approve_tool("openai_tts")
        tool = OpenAITTS()
        result = tool.execute({
            "text": SAMPLE,
            "model": "gpt-9-ultra-tts",
            "output_path": str(tmp_path / "n.mp3"),
        })
        assert not result.success
        assert "no authoritative per-character price" in result.error
        assert fake_openai["clients"] == [], "client must never be constructed"
        assert fake_openai["create_kwargs"] == [], "provider must not be dispatched"

    def test_instructions_field_fails_before_client_construction(
        self, budget_gate_isolated, fake_openai, tmp_path
    ):
        budget_gate_isolated.approve_tool("openai_tts")
        tool = OpenAITTS()
        result = tool.execute({
            "text": SAMPLE,
            "model": "tts-1-hd",
            "instructions": "Warm, reverent, cinematic; slow and intimate.",
            "output_path": str(tmp_path / "n.mp3"),
        })
        assert not result.success
        assert "instructions" in result.error.lower()
        assert fake_openai["clients"] == [], "client must never be constructed"
        assert fake_openai["create_kwargs"] == [], "provider must not be dispatched"


class TestExecuteSuccessPath:
    def test_client_receives_declared_max_retries_and_no_network(
        self, budget_gate_isolated, fake_openai, tmp_path
    ):
        budget_gate_isolated.approve_tool("openai_tts")
        tool = OpenAITTS()
        out = tmp_path / "narration.mp3"
        result = tool.execute({
            "text": SAMPLE,
            "voice": "onyx",
            "model": "tts-1-hd",
            "output_path": str(out),
        })
        assert result.success, result.error
        # The real client is capped to EXACTLY the retry count the bound assumes.
        assert fake_openai["clients"] == [{"max_retries": tool.retry_policy.max_retries}]
        assert len(fake_openai["create_kwargs"]) == 1
        assert fake_openai["create_kwargs"][0]["model"] == "tts-1-hd"
        assert fake_openai["create_kwargs"][0]["voice"] == "onyx"
        assert out.read_bytes()  # written by the fake -- no network occurred
        # Reported cost never exceeds the reserved upper bound.
        assert result.cost_usd <= tool.max_cost_usd({"text": SAMPLE, "model": "tts-1-hd"})
