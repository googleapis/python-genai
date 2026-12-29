# Copyright 2025 Google LLC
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

"""Tests for the tokens converters."""

from unittest import mock

from ... import _tokens_converters as tokens_converters
from ... import types


_MODEL = 'models/gemini-live-2.5-flash-preview'


def _create_auth_token_request_dict(context_window_compression):
  parameters = types.CreateAuthTokenParameters(
      config=types.CreateAuthTokenConfig(
          live_connect_constraints=types.LiveConnectConstraints(
              model=_MODEL,
              config=types.LiveConnectConfig(
                  context_window_compression=context_window_compression,
              ),
          ),
      ),
  )
  api_client = mock.MagicMock()
  api_client.vertexai = False

  return tokens_converters._CreateAuthTokenParameters_to_mldev(
      api_client, parameters
  )


def test_live_connect_constraints_context_window_compression():
  request_dict = _create_auth_token_request_dict(
      types.ContextWindowCompressionConfig(
          trigger_tokens=1000,
          sliding_window=types.SlidingWindow(target_tokens=10),
      )
  )

  assert request_dict['bidiGenerateContentSetup']['setup'][
      'contextWindowCompression'
  ] == {
      'triggerTokens': 1000,
      'slidingWindow': {'targetTokens': 10},
  }


def test_live_connect_constraints_partial_context_window_compression():
  request_dict = _create_auth_token_request_dict(
      types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow())
  )

  # The tokens converter receives the pydantic models rather than a dumped
  # dict, so an explicitly set empty sliding window is kept as an empty object.
  assert (
      request_dict['bidiGenerateContentSetup']['setup'][
          'contextWindowCompression'
      ]
      == {'slidingWindow': {}}
  )
