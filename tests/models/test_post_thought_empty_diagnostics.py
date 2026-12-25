import logging
from google.genai import types


def test_post_thought_empty_emission_logs_diagnostics(caplog):
  response = types.GenerateContentResponse(candidates=[types.Candidate(finish_reason=types.FinishReason.STOP, content=types.Content(role='model', parts=[types.Part(text='Analyzed Video for Notes...', thought=True)]))])
  with caplog.at_level(logging.WARNING):
    assert response.text is None
  diag = response.empty_emission_diagnostics
  assert diag is not None and diag['reason'] == 'POST_THOUGHT_EMPTY_EMISSION' and diag['thought_parts_count'] == 1
  assert 'POST_THOUGHT_EMPTY_EMISSION' in caplog.text
