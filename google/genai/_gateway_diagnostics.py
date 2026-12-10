"""Diagnostic helpers for upstream gateway blocks when BLOCK_NONE is configured."""

from typing import Optional
from . import types


def format_upstream_gateway_block_warning(
    response: types.GenerateContentResponse,
    config: Optional[types.GenerateContentConfig] = None,
) -> Optional[str]:
    """Returns a structured diagnostic message if the upstream gateway blocked
    a request with OTHER / PROHIBITED_CONTENT despite BLOCK_NONE thresholds.
    """
    if not response.candidates:
        block_reason = getattr(
            getattr(response, "prompt_feedback", None), "block_reason", None
        )
        if block_reason in (
            types.BlockedReason.OTHER,
            types.BlockedReason.PROHIBITED_CONTENT,
        ):
            return (
                f"Upstream gateway terminated request before candidate generation "
                f"(prompt_feedback.block_reason={block_reason}). "
                "Verify whether an external policy classifier intercepted the payload."
            )
        return None

    candidate = response.candidates[0]
    if candidate.finish_reason != types.FinishReason.OTHER:
        return None

    finish_message = getattr(candidate, "finish_message", None)
    finish_msg_suffix = (
        f" (finish_message={finish_message!r})" if finish_message else ""
    )

    all_block_none = False
    if config and config.safety_settings:
        all_block_none = all(
            setting.threshold == types.HarmBlockThreshold.BLOCK_NONE
            for setting in config.safety_settings
        )

    if all_block_none:
        return (
            f"Candidate finished with FinishReason.OTHER{finish_msg_suffix} while all "
            "configured SafetySetting thresholds are set to BLOCK_NONE. This indicates "
            "an upstream gateway policy classification rather than a configurable "
            "HarmCategory threshold trigger."
        )

    return (
        f"Candidate finished with FinishReason.OTHER{finish_msg_suffix}. Inspect "
        "prompt_feedback and safety_ratings for upstream classification details."
    )
