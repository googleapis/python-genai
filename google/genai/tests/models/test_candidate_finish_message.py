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

"""Unit tests for Candidate.finish_message on Gemini Developer API."""

import json
from unittest import mock

from ... import _api_client
from ... import batches
from ... import models
from ... import types


FINISH_MESSAGE = 'Malformed function call: call:default_api:x{'


def _make_mldev_api_client(response_body: dict[str, object]) -> mock.MagicMock:
  api_client = mock.MagicMock(spec=_api_client.BaseApiClient)
  api_client.vertexai = False
  setattr(api_client, '_http_options', {'headers': {}})
  setattr(api_client, '_ws_connection', None)
  setattr(api_client, '_async_ws_connection', None)
  setattr(api_client, 'tls_connection', None)
  api_client.request.return_value = types.HttpResponse(
      headers={'content-type': 'application/json'},
      body=json.dumps(response_body),
  )
  return api_client


def test_generate_content_preserves_finish_message_on_mldev():
  """Verifies models.generate_content keeps Candidate.finish_message."""
  api_client = _make_mldev_api_client({
      'candidates': [
          {
              'content': {'role': 'model', 'parts': []},
              'finishReason': 'MALFORMED_FUNCTION_CALL',
              'finishMessage': FINISH_MESSAGE,
              'index': 0,
          },
      ],
  })

  response = models.Models(api_client).generate_content(
      model='gemini-2.5-flash',
      contents='hi',
  )

  assert response.candidates is not None
  assert (
      response.candidates[0].finish_reason
      == types.FinishReason.MALFORMED_FUNCTION_CALL
  )
  assert response.candidates[0].finish_message == FINISH_MESSAGE


def test_generate_content_omits_finish_message_when_absent_on_mldev():
  """Verifies models.generate_content leaves finish_message None when absent."""
  api_client = _make_mldev_api_client({
      'candidates': [
          {
              'content': {'role': 'model', 'parts': [{'text': 'hello'}]},
              'finishReason': 'STOP',
              'index': 0,
          },
      ],
  })

  response = models.Models(api_client).generate_content(
      model='gemini-2.5-flash',
      contents='hi',
  )

  assert response.candidates is not None
  assert response.candidates[0].finish_message is None


def test_batches_get_preserves_finish_message_on_mldev():
  """Verifies batches.get keeps Candidate.finish_message on inlined outputs."""
  api_client = _make_mldev_api_client({
      'name': 'batches/inline-name',
      'metadata': {
          '@type': (
              'type.googleapis.com/'
              'google.ai.generativelanguage.v1main.GenerateContentBatch'
          ),
          'model': 'models/gemini-2.5-flash',
          'state': 'BATCH_STATE_SUCCEEDED',
          'output': {
              'inlinedResponses': {
                  'inlinedResponses': [
                      {
                          'response': {
                              'candidates': [
                                  {
                                      'content': {'role': 'model', 'parts': []},
                                      'finishReason': 'MALFORMED_FUNCTION_CALL',
                                      'finishMessage': FINISH_MESSAGE,
                                      'index': 0,
                                  },
                              ],
                          },
                      },
                      {
                          'response': {
                              'candidates': [
                                  {
                                      'content': {
                                          'role': 'model',
                                          'parts': [{'text': 'ok'}],
                                      },
                                      'finishReason': 'STOP',
                                      'index': 0,
                                  },
                              ],
                          },
                      },
                  ],
              },
          },
      },
      'done': True,
  })

  job = batches.Batches(api_client).get(name='batches/inline-name')

  assert job.dest is not None
  assert job.dest.inlined_responses is not None
  first_response = job.dest.inlined_responses[0].response
  second_response = job.dest.inlined_responses[1].response
  assert first_response is not None and first_response.candidates is not None
  assert second_response is not None and second_response.candidates is not None
  assert first_response.candidates[0].finish_message == FINISH_MESSAGE
  assert second_response.candidates[0].finish_message is None
