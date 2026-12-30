"""Regression test for HTTP 503 diagnostics on gemini-4-neon audio/mp4 payloads."""

import pytest
from google.genai import errors


def test_neon_audio_mp4_503_server_error_preserves_message() -> None:
    payload = {
        "error": {
            "code": 503,
            "message": "Model isn't available right now. Please wait a minute and try again.",
            "status": "UNAVAILABLE",
        }
    }
    err = errors.ServerError(503, payload)
    assert err.code == 503
    assert err.status == "UNAVAILABLE"
    assert "Model isn't available right now" in str(err)
