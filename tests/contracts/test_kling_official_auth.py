"""Focused contract tests for Kling official JWT authentication."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from tools._kling.client import KlingClient, _encode_kling_jwt
from tools._kling.errors import KlingAPIError


class FakeResponse:
    def __init__(self, data=None, status_code=200):
        self._data = data if data is not None else {"code": 0}
        self.status_code = status_code
        self.text = ""

    def json(self):
        return self._data


class RecordingSession:
    """Captures the headers sent on every call; returns queued responses."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append(("post", url, kwargs))
        return self.responses.pop(0)

    def get(self, url, **kwargs):
        self.calls.append(("get", url, kwargs))
        return self.responses.pop(0)


def _clear_kling_env(monkeypatch):
    for name in ("KLING_API_KEY", "KLING_ACCESS_KEY", "KLING_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)


def _decode_segments(token):
    parts = token.split(".")
    assert len(parts) == 3, "JWT must have 3 parts"

    def _dec(seg):
        return json.loads(base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4)))

    return parts, _dec(parts[0]), _dec(parts[1])


# 1. valid access/secret credential loading -> JWT header
def test_access_secret_produce_valid_jwt_header(monkeypatch):
    _clear_kling_env(monkeypatch)
    monkeypatch.setenv("KLING_ACCESS_KEY", "AK_test")
    monkeypatch.setenv("KLING_SECRET_KEY", "SK_secret")
    auth = KlingClient().headers["Authorization"]
    assert auth.startswith("Bearer ")
    parts, header, payload = _decode_segments(auth[len("Bearer "):])
    assert header == {"alg": "HS256", "typ": "JWT"}
    assert payload["iss"] == "AK_test"


# 2. missing access key -> fail closed
def test_missing_access_key_fails_closed(monkeypatch):
    _clear_kling_env(monkeypatch)
    monkeypatch.setenv("KLING_SECRET_KEY", "SK_secret")
    with pytest.raises(KlingAPIError) as exc:
        _ = KlingClient().headers
    assert "KLING_ACCESS_KEY" in str(exc.value)
    assert "SK_secret" not in str(exc.value)


# 3. missing secret key -> fail closed
def test_missing_secret_key_fails_closed(monkeypatch):
    _clear_kling_env(monkeypatch)
    monkeypatch.setenv("KLING_ACCESS_KEY", "AK_test")
    with pytest.raises(KlingAPIError) as exc:
        _ = KlingClient().headers
    assert "KLING_SECRET_KEY" in str(exc.value)
    assert "AK_test" not in str(exc.value)


# 4. empty credentials (and no legacy key) -> fail closed
def test_empty_credentials_fail_closed(monkeypatch):
    _clear_kling_env(monkeypatch)
    monkeypatch.setenv("KLING_ACCESS_KEY", "   ")
    monkeypatch.setenv("KLING_SECRET_KEY", "")
    with pytest.raises(KlingAPIError) as exc:
        _ = KlingClient().headers
    assert "KLING" in str(exc.value)


# 5. short-lived JWT creation (exp/nbf derived from now)
def test_jwt_is_short_lived():
    now = 1_000_000.0
    _, _, payload = _decode_segments(_encode_kling_jwt("AK", "SK", now=now))
    assert payload["exp"] == int(now) + 1800
    assert payload["nbf"] == int(now) - 5
    assert payload["exp"] - payload["nbf"] == 1805


# 6. correct Authorization header shape + valid signature
def test_authorization_header_signature_valid(monkeypatch):
    _clear_kling_env(monkeypatch)
    monkeypatch.setenv("KLING_ACCESS_KEY", "AK")
    monkeypatch.setenv("KLING_SECRET_KEY", "SK")
    token = KlingClient().headers["Authorization"][len("Bearer "):]
    signing_input, sig = token.rsplit(".", 1)
    expected = base64.urlsafe_b64encode(
        hmac.new(b"SK", signing_input.encode("ascii"), hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    assert sig == expected


# 7. no secret or JWT leaks into error strings
def test_no_secret_or_jwt_in_business_error(monkeypatch):
    _clear_kling_env(monkeypatch)
    monkeypatch.setenv("KLING_ACCESS_KEY", "AK_sentinel")
    monkeypatch.setenv("KLING_SECRET_KEY", "SK_sentinel")
    session = RecordingSession([FakeResponse({"code": 1200, "message": "bad parameter", "request_id": "r1"})])
    client = KlingClient(session=session, max_retries=0)
    with pytest.raises(KlingAPIError) as exc:
        client.post("/v1/test", {})
    sent_token = session.calls[0][2]["headers"]["Authorization"]
    assert "SK_sentinel" not in str(exc.value)
    assert sent_token[len("Bearer "):] not in str(exc.value)


# 8. retries generate a fresh token each attempt
def test_retries_generate_fresh_auth(monkeypatch):
    _clear_kling_env(monkeypatch)
    monkeypatch.setenv("KLING_ACCESS_KEY", "AK")
    monkeypatch.setenv("KLING_SECRET_KEY", "SK")
    session = RecordingSession([
        FakeResponse({"code": 1302, "message": "too fast"}),   # retryable
        FakeResponse({"code": 0, "data": {"ok": True}}),
    ])
    client = KlingClient(session=session, max_retries=1)
    client.post("/v1/test", {"x": 1})
    auths = [c[2]["headers"]["Authorization"] for c in session.calls]
    assert len(auths) == 2
    for a in auths:
        assert len(a[len("Bearer "):].split(".")) == 3   # each a valid JWT


# 9. legacy KLING_API_KEY still works when no access/secret (back-compat)
def test_legacy_api_key_fallback(monkeypatch):
    _clear_kling_env(monkeypatch)
    monkeypatch.setenv("KLING_API_KEY", "legacy-token")
    assert KlingClient().headers["Authorization"] == "Bearer legacy-token"


# 10. access/secret take precedence over legacy key
def test_jwt_precedence_over_legacy(monkeypatch):
    _clear_kling_env(monkeypatch)
    monkeypatch.setenv("KLING_API_KEY", "legacy-token")
    monkeypatch.setenv("KLING_ACCESS_KEY", "AK")
    monkeypatch.setenv("KLING_SECRET_KEY", "SK")
    auth = KlingClient().headers["Authorization"]
    assert auth != "Bearer legacy-token"
    assert len(auth[len("Bearer "):].split(".")) == 3
