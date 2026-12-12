# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#


"""Tests for the generated converters in the models module."""

import base64
import collections

import pytest

from ... import models
from ... import types

# pylint: disable=protected-access


def test_request_converter_reads_each_field_once():
  """Converting a model reads each of its fields exactly once."""
  field_reads: collections.Counter[str] = collections.Counter()

  class CountsFieldReads(types.Part):

    def __getattribute__(self, name):
      if name in types.Part.model_fields:
        field_reads[name] += 1
      return super().__getattribute__(name)

  part = CountsFieldReads(text='hi', thought=True)
  field_reads.clear()

  assert models._Part_to_mldev(part) == {'text': 'hi', 'thought': True}
  assert {'text', 'thought'} <= set(field_reads)
  assert max(field_reads.values()) == 1


def test_content_converts_the_same_from_model_dict_and_mixed():
  """A model, a dict and a dict of models convert to the same request."""
  call = {'name': 'f', 'args': {'a': 1}}
  as_model = types.Content(
      role='model',
      parts=[
          types.Part(
              function_call=types.FunctionCall(**call), thought_signature=b's'
          ),
          types.Part(text=''),
      ],
  )
  as_dict = {
      'role': 'model',
      'parts': [
          {'function_call': call, 'thought_signature': b's'},
          {'text': ''},
      ],
  }
  mixed = {
      'role': 'model',
      'parts': [
          types.Part(function_call=call, thought_signature=b's'),
          {'text': ''},
      ],
  }
  expected = {
      'parts': [{'functionCall': call, 'thoughtSignature': b's'}, {'text': ''}],
      'role': 'model',
  }

  for content in (as_model, as_dict, mixed):
    assert models._Content_to_mldev(content) == expected


@pytest.mark.parametrize(
    'function_call',
    [types.FunctionCall(will_continue=False), {'will_continue': False}],
)
def test_unsupported_field_is_rejected_from_model_and_dict(function_call):
  with pytest.raises(ValueError, match='will_continue parameter is only'):
    models._FunctionCall_to_mldev(function_call)


def test_response_converter_renames_and_drops_unknown_fields():
  """Known response fields are renamed; unknown and None ones are dropped."""
  content = {'role': 'model', 'parts': [{'text': 'hi'}]}
  response = {
      'candidates': [{
          'content': content,
          'citationMetadata': {'citationSources': [{'uri': 'u'}]},
          'finishReason': 'STOP',
          'avgLogprobs': None,
          'index': 0,
          'unknownField': 1,
      }],
      'modelVersion': 'gemini-2.5-flash',
      'unknownField': 1,
  }

  assert models._GenerateContentResponse_from_mldev(response) == {
      'candidates': [{
          'content': content,
          'citation_metadata': {'citations': [{'uri': 'u'}]},
          'finish_reason': 'STOP',
          'index': 0,
      }],
      'model_version': 'gemini-2.5-flash',
  }


@pytest.mark.parametrize('from_object', [None, [], 'text'])
def test_response_that_is_not_a_dict_has_no_fields(from_object):
  assert not models._Candidate_from_mldev(from_object)


@pytest.mark.parametrize(
    'convert',
    [
        models._GenerateContentResponse_from_mldev,
        models._GenerateContentResponse_from_vertex,
    ],
    ids=['mldev', 'vertex'],
)
def test_continuation_checkpoint_converts_and_validates(convert):
  """Empty-text checkpoint token and usage survive conversion and validation."""
  wire_response = {
      'candidates': [{
          'index': 0,
          'content': {'role': 'model', 'parts': [{'text': ''}]},
          'continuationToken': base64.b64encode(b'checkpoint-2').decode(),
          'unknownField': 1,
      }],
      'usageMetadata': {
          'promptTokenCount': 10,
          'candidatesTokenCount': 5,
          'totalTokenCount': 15,
      },
      'unknownField': 1,
  }

  converted = convert(wire_response)
  validated = types.GenerateContentResponse._from_response(
      response=converted, kwargs={}
  )

  assert validated.candidates is not None
  assert len(validated.candidates) == 1
  candidate = validated.candidates[0]
  assert candidate.content is not None
  assert candidate.content.parts == [types.Part(text='')]
  assert validated.text is not None and not validated.text
  assert candidate.finish_reason is None
  assert candidate.continuation_token == b'checkpoint-2'
  assert validated.prompt_feedback is None
  assert validated.usage_metadata is not None
  assert validated.usage_metadata.prompt_token_count == 10
  assert validated.usage_metadata.candidates_token_count == 5
  assert validated.usage_metadata.total_token_count == 15


@pytest.mark.parametrize(
    'convert',
    [
        models._GenerateContentResponse_from_mldev,
        models._GenerateContentResponse_from_vertex,
    ],
    ids=['mldev', 'vertex'],
)
def test_prompt_feedback_without_candidates_converts_and_validates(convert):
  """promptFeedback without candidates survives conversion and validation."""
  wire_response = {
      'promptFeedback': {'blockReason': 'SAFETY'},
      'usageMetadata': {
          'promptTokenCount': 10,
          'candidatesTokenCount': 0,
          'totalTokenCount': 10,
      },
      'unknownField': 1,
  }

  converted = convert(wire_response)
  validated = types.GenerateContentResponse._from_response(
      response=converted, kwargs={}
  )

  assert validated.candidates is None
  assert validated.prompt_feedback is not None
  assert validated.prompt_feedback.block_reason == types.BlockedReason.SAFETY
  assert validated.usage_metadata is not None
  assert validated.usage_metadata.prompt_token_count == 10
  assert validated.usage_metadata.candidates_token_count == 0
  assert validated.usage_metadata.total_token_count == 10
