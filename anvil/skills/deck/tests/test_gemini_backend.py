"""Tests for the Gemini imagegen backend (`anvil/skills/deck/lib/gemini_backend.py`)."""

from __future__ import annotations

import base64
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import pytest

_HERE = Path(__file__).resolve().parent
_SKILL_ROOT = _HERE.parent
_LIB = _SKILL_ROOT / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from imagegen import _looks_like_backend_error, load_adapter  # noqa: E402


_FAKE_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x00\x01\x00\x18\xdd\x8d\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_gemini_backend_load_adapter_resolves():
    import gemini_backend

    adapter = load_adapter("gemini_backend:GeminiBackend")
    assert isinstance(adapter, gemini_backend.GeminiBackend)
    assert callable(adapter.generate)


def test_gemini_backend_generate_content_returns_png_bytes(monkeypatch):
    import gemini_backend

    monkeypatch.setenv("GEMINI_API_KEY", "test-gem-key")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    captured: dict = {}

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self) -> bytes:
            b64 = base64.b64encode(_FAKE_PNG).decode("ascii")
            return json.dumps(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "inlineData": {
                                            "mimeType": "image/png",
                                            "data": b64,
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                }
            ).encode("utf-8")

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["headers"] = dict(req.header_items())
        captured["body"] = json.loads(req.data.decode("utf-8"))
        captured["timeout"] = timeout
        return _FakeResp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    backend = gemini_backend.GeminiBackend()
    out = backend.generate("A sleek hardware unit", "editorial-photography", None)
    assert out == _FAKE_PNG
    assert ":generateContent" in captured["url"]
    assert captured["headers"].get("X-goog-api-key") == "test-gem-key"
    assert captured["timeout"] > 0


def test_gemini_backend_imagen_predict_model(monkeypatch):
    import gemini_backend

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("GOOGLE_API_KEY", "test-google-key")

    captured: dict = {}

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self) -> bytes:
            b64 = base64.b64encode(_FAKE_PNG).decode("ascii")
            return json.dumps(
                {"predictions": [{"bytesBase64Encoded": b64}]}
            ).encode("utf-8")

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["headers"] = dict(req.header_items())
        return _FakeResp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    backend = gemini_backend.GeminiBackend(model="imagen-3.0-generate-002")
    out = backend.generate("A sleek hardware unit", "raw", 20)
    assert out == _FAKE_PNG
    assert "imagen-3.0-generate-002:predict" in captured["url"]
    assert captured["headers"].get("X-goog-api-key") == "test-google-key"


def test_gemini_backend_missing_api_key_raises_backend_error(monkeypatch):
    import gemini_backend

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    backend = gemini_backend.GeminiBackend()
    with pytest.raises(gemini_backend.BackendError) as exc_info:
        backend.generate("prompt", "raw", None)
    assert _looks_like_backend_error(exc_info.value)


def test_gemini_backend_http_error_raises_backend_error(monkeypatch):
    import io
    import gemini_backend

    monkeypatch.setenv("GEMINI_API_KEY", "secret-key-must-not-leak")

    err = urllib.error.HTTPError(
        url="https://generativelanguage.googleapis.com/v1beta/models/x:generateContent",
        code=429,
        msg="Too Many Requests",
        hdrs=None,  # type: ignore[arg-type]
        fp=io.BytesIO(b'{"error": {"message": "rate limited"}}'),
    )
    with mock.patch.object(urllib.request, "urlopen", side_effect=err):
        backend = gemini_backend.GeminiBackend()
        with pytest.raises(gemini_backend.BackendError) as exc_info:
            backend.generate("prompt", "raw", None)
    assert "secret-key-must-not-leak" not in str(exc_info.value)
    assert _looks_like_backend_error(exc_info.value)
