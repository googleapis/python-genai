"""Unit tests for upstream gateway FinishReason.OTHER diagnostics (Issue #3467)."""

from google.genai import _gateway_diagnostics
from google.genai import types


def _build_all_block_none_config() -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        safety_settings=[
            types.SafetySetting(
                category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
                threshold=types.HarmBlockThreshold.BLOCK_NONE,
            ),
            types.SafetySetting(
                category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
                threshold=types.HarmBlockThreshold.BLOCK_NONE,
            ),
            types.SafetySetting(
                category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
                threshold=types.HarmBlockThreshold.BLOCK_NONE,
            ),
            types.SafetySetting(
                category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
                threshold=types.HarmBlockThreshold.BLOCK_NONE,
            ),
        ]
    )


def test_detects_gateway_other_block_with_block_none() -> None:
    config = _build_all_block_none_config()
    response = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                finish_reason=types.FinishReason.OTHER,
                index=0,
            )
        ]
    )

    diagnostic = _gateway_diagnostics.format_upstream_gateway_block_warning(
        response=response,
        config=config,
    )

    assert diagnostic is not None
    assert "FinishReason.OTHER" in diagnostic
    assert "BLOCK_NONE" in diagnostic


def test_detects_prompt_feedback_prohibited_content_without_candidates() -> None:
    config = _build_all_block_none_config()
    response = types.GenerateContentResponse(
        candidates=[],
        prompt_feedback=types.GenerateContentResponsePromptFeedback(
            block_reason=types.BlockedReason.PROHIBITED_CONTENT,
        ),
    )

    diagnostic = _gateway_diagnostics.format_upstream_gateway_block_warning(
        response=response,
        config=config,
    )

    assert diagnostic is not None
    assert "PROHIBITED_CONTENT" in diagnostic


def test_returns_none_on_normal_stop_finish_reason() -> None:
    config = _build_all_block_none_config()
    response = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                finish_reason=types.FinishReason.STOP,
                index=0,
            )
        ]
    )

    diagnostic = _gateway_diagnostics.format_upstream_gateway_block_warning(
        response=response,
        config=config,
    )

    assert diagnostic is None
