"""HTTP client and task parsers for Kling official API providers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests

from .errors import KlingAPIError, is_retryable_kling_error
from .schemas import (
    CLASSIC_FAILURE_STATUS,
    CLASSIC_PENDING_STATUSES,
    CLASSIC_SUCCESS_STATUS,
    DEFAULT_API_BASE_URL,
    TURBO_FAILURE_STATUS,
    TURBO_PENDING_STATUSES,
    TURBO_SUCCESS_STATUS,
)

# Kling's documented JWT parameters (HS256; payload {iss, exp, nbf}).
_JWT_TTL_SECONDS = 1800        # token lifetime per Kling docs
_JWT_NBF_SKEW_SECONDS = 5      # backdate nbf to tolerate clock skew


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _encode_kling_jwt(access_key: str, secret_key: str, *, now: float | None = None) -> str:
    """Build a fresh Kling HS256 JWT in memory. Never logged, cached, or persisted."""
    issued = int(time.time() if now is None else now)
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": access_key,
        "exp": issued + _JWT_TTL_SECONDS,
        "nbf": issued - _JWT_NBF_SKEW_SECONDS,
    }
    signing_input = ".".join(
        _b64url(json.dumps(part, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        for part in (header, payload)
    )
    signature = hmac.new(
        secret_key.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{signing_input}.{_b64url(signature)}"


class KlingClient:
    """Small synchronous client for the official Kling API."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        session: Any | None = None,
        max_retries: int = 2,
        access_key: str | None = None,
        secret_key: str | None = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.environ.get("KLING_API_KEY")
        self._access_key = access_key
        self._secret_key = secret_key
        self.base_url = (base_url or os.environ.get("KLING_API_BASE_URL") or DEFAULT_API_BASE_URL).rstrip("/")
        self.session = session or requests.Session()
        self.max_retries = max_retries

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._auth_token()}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _auth_token(self) -> str:
        """Resolve a Bearer token freshly, in memory, for a single request.

        Preferred: a short-lived HS256 JWT from KLING_ACCESS_KEY + KLING_SECRET_KEY
        (Kling's documented method). Legacy fallback: a pre-generated token in
        KLING_API_KEY. Credentials and the JWT are never logged, cached, or persisted.
        """
        access_key = (
            self._access_key if self._access_key is not None
            else os.environ.get("KLING_ACCESS_KEY") or ""
        ).strip()
        secret_key = (
            self._secret_key if self._secret_key is not None
            else os.environ.get("KLING_SECRET_KEY") or ""
        ).strip()

        if access_key or secret_key:
            if not (access_key and secret_key):
                raise KlingAPIError(
                    "Kling JWT auth requires BOTH KLING_ACCESS_KEY and KLING_SECRET_KEY; "
                    "one is missing or empty. (No credential value is shown.)",
                    http_status=401,
                )
            return _encode_kling_jwt(access_key, secret_key)

        legacy = (self.api_key or "").strip()
        if legacy:
            return legacy

        raise KlingAPIError(
            "Kling authentication is not configured. Set KLING_ACCESS_KEY and "
            "KLING_SECRET_KEY (preferred; a fresh JWT is generated per request), or "
            "provide a pre-generated token via KLING_API_KEY. (No credential value is shown.)",
            http_status=401,
        )

    def post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("post", path, json=payload)

    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._request("get", path, params=params)

    def download(self, url: str, output_path: Path, timeout: int = 180) -> Path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        response = self.session.get(url, timeout=timeout)
        self._raise_for_http_error(response)
        content = getattr(response, "content", None)
        if content is None and hasattr(response, "iter_content"):
            content = b"".join(chunk for chunk in response.iter_content(chunk_size=1024 * 128) if chunk)
        output_path.write_bytes(content or b"")
        return output_path

    def create_classic_task(self, path: str, payload: dict[str, Any]) -> str:
        data = self.post(path, payload)
        task_id = ((data.get("data") or {}).get("task_id"))
        if not task_id:
            raise KlingAPIError(f"Kling Classic create response missing data.task_id: {data}")
        return str(task_id)

    def poll_classic(
        self,
        path: str,
        task_id: str,
        result_key: str,
        timeout_seconds: int = 900,
        poll_interval: float = 5.0,
    ) -> list[dict[str, Any]]:
        deadline = time.time() + timeout_seconds
        while time.time() < deadline:
            data = self.get(f"{path.rstrip('/')}/{task_id}")
            payload = data.get("data") or {}
            status = payload.get("task_status") or payload.get("status")
            if status == CLASSIC_SUCCESS_STATUS:
                task_result = payload.get("task_result") or {}
                outputs = task_result.get(result_key) or []
                if not isinstance(outputs, list):
                    raise KlingAPIError(f"Kling Classic result path data.task_result.{result_key} is not a list")
                return outputs
            if status == CLASSIC_FAILURE_STATUS:
                message = payload.get("task_status_msg") or payload.get("message") or "Kling Classic task failed"
                raise KlingAPIError(str(message), code=payload.get("task_status"), response=data)
            if status not in CLASSIC_PENDING_STATUSES:
                raise KlingAPIError(f"Unexpected Kling Classic task status {status!r}", response=data)
            time.sleep(min(poll_interval, max(0.0, deadline - time.time())))
        raise TimeoutError(f"Kling Classic task {task_id} timed out after {timeout_seconds}s")

    def create_turbo(self, path: str, payload: dict[str, Any]) -> str:
        data = self.post(path, payload)
        task_id = ((data.get("data") or {}).get("id"))
        if not task_id:
            raise KlingAPIError(f"Kling Turbo create response missing data.id: {data}")
        return str(task_id)

    def poll_turbo(
        self,
        task_id: str,
        timeout_seconds: int = 900,
        poll_interval: float = 5.0,
    ) -> list[dict[str, Any]]:
        deadline = time.time() + timeout_seconds
        while time.time() < deadline:
            data = self.get("/tasks", params={"task_ids": task_id})
            records = data.get("data") or []
            if not records:
                raise KlingAPIError(f"Kling Turbo poll response missing data[0]: {data}")
            record = records[0]
            status = record.get("status") or record.get("task_status")
            if status == TURBO_SUCCESS_STATUS:
                outputs = record.get("outputs") or []
                if not isinstance(outputs, list):
                    raise KlingAPIError("Kling Turbo result path data[0].outputs is not a list")
                return outputs
            if status == TURBO_FAILURE_STATUS:
                message = record.get("message") or record.get("error") or "Kling Turbo task failed"
                raise KlingAPIError(str(message), code=record.get("code"), request_id=record.get("request_id"), response=data)
            if status not in TURBO_PENDING_STATUSES:
                raise KlingAPIError(f"Unexpected Kling Turbo task status {status!r}", response=data)
            time.sleep(min(poll_interval, max(0.0, deadline - time.time())))
        raise TimeoutError(f"Kling Turbo task {task_id} timed out after {timeout_seconds}s")

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        url = self._url(path)
        last_error: KlingAPIError | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = getattr(self.session, method)(url, headers=self.headers, timeout=30, **kwargs)
                self._raise_for_http_error(response)
                data = response.json()
                self._raise_for_business_error(data)
                return data
            except KlingAPIError as error:
                last_error = error
                if attempt >= self.max_retries or not is_retryable_kling_error(error):
                    raise
                time.sleep(min(2.0 * (attempt + 1), 8.0))
            except requests.RequestException as exc:
                last_error = KlingAPIError(str(exc))
                if attempt >= self.max_retries:
                    raise last_error from exc
                time.sleep(min(2.0 * (attempt + 1), 8.0))
        raise last_error or KlingAPIError("Kling API request failed")

    def _url(self, path: str) -> str:
        if path.startswith("http://") or path.startswith("https://"):
            return path
        return urljoin(f"{self.base_url}/", path.lstrip("/"))

    def _raise_for_http_error(self, response: Any) -> None:
        status = getattr(response, "status_code", None)
        if status is not None and 200 <= int(status) < 300:
            return
        code = None
        message = None
        request_id = None
        body: dict[str, Any] | None = None
        try:
            body = response.json()
            code = body.get("code")
            message = body.get("message") or body.get("msg")
            request_id = body.get("request_id") or body.get("requestId")
        except Exception:
            text = getattr(response, "text", "")
            message = text[:500] if text else f"HTTP {status}"
        raise self._format_error(
            code=code,
            message=message or f"HTTP {status}",
            request_id=request_id,
            http_status=int(status) if status is not None else None,
            response=body,
        )

    def _raise_for_business_error(self, data: dict[str, Any]) -> None:
        code = data.get("code")
        if code in (None, 0, "0"):
            return
        raise self._format_error(
            code=code,
            message=str(data.get("message") or data.get("msg") or "Kling API returned an error"),
            request_id=data.get("request_id") or data.get("requestId"),
            response=data,
        )

    @staticmethod
    def _format_error(
        *,
        code: str | int | None,
        message: str,
        request_id: str | None = None,
        http_status: int | None = None,
        response: dict[str, Any] | None = None,
    ) -> KlingAPIError:
        if str(code) == "1303" and "并发/资源包限制" not in message:
            message = f"{message} (并发/资源包限制: parallel task over resource pack limit)"
        return KlingAPIError(
            message=message,
            code=code,
            request_id=request_id,
            http_status=http_status,
            response=response,
        )
