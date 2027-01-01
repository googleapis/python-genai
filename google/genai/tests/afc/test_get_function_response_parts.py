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


"""Tests for get_function_response_parts."""

import datetime
import logging
import typing
from typing import Any
from unittest import mock
import uuid
import pytest
from ... import _api_client
from ... import models
from ... import types
from ..._extra_utils import get_function_response_parts, get_function_response_parts_async
from ...errors import UnsupportedFunctionError
from ...types import Candidate
from ...types import Content
from ...types import FunctionCall
from ...types import FunctionResponse
from ...types import GenerateContentResponse
from ...types import Part

_is_mcp_imported = False
if typing.TYPE_CHECKING:
  from mcp import types as mcp_types
  from mcp import ClientSession as McpClientSession
  from ..._adapters import McpToGenAiToolAdapter

  _is_mcp_imported = True
else:
  McpClientSession: typing.Type = Any
  McpToGenAiToolAdapter: typing.Type = Any
  try:
    from mcp import types as mcp_types
    from mcp import ClientSession as McpClientSession
    from ..._adapters import McpToGenAiToolAdapter

    _is_mcp_imported = True
  except ImportError:
    McpClientSession = None
    McpToGenAiToolAdapter = None


def test_integer_value():
  def func_under_test(a: int) -> int:
    return a + 1

  response = GenerateContentResponse(
      candidates=[
          Candidate(
              content=Content(
                  parts=[
                      Part(
                          function_call=FunctionCall(
                              name='func_under_test',
                              args={'a': 1},
                          )
                      )
                  ]
              )
          )
      ]
  )
  function_map = {'func_under_test': func_under_test}
  expected_parts = [
      Part(
          function_response=FunctionResponse(
              name='func_under_test',
              response={'result': 2},
          )
      )
  ]
  actual_parts = get_function_response_parts(response, function_map)

  for actual_part, expected_part in zip(actual_parts, expected_parts):
    assert actual_part.model_dump_json(
        exclude_none=True
    ) == expected_part.model_dump_json(exclude_none=True)


def test_float_value():
  def func_under_test(a: float) -> float:
    return a + 1.0

  response = GenerateContentResponse(
      candidates=[
          Candidate(
              content=Content(
                  parts=[
                      Part(
                          function_call=FunctionCall(
                              name='func_under_test',
                              args={'a': 1.0},
                          )
                      )
                  ]
              )
          )
      ]
  )
  function_map = {'func_under_test': func_under_test}
  expected_parts = [
      Part(
          function_response=FunctionResponse(
              name='func_under_test',
              response={'result': 2.0},
          )
      )
  ]
  actual_parts = get_function_response_parts(response, function_map)

  for actual_part, expected_part in zip(actual_parts, expected_parts):
    assert actual_part.model_dump_json(
        exclude_none=True
    ) == expected_part.model_dump_json(exclude_none=True)


def test_string_value():
  def func_under_test(a: str) -> str:
    return a + '1'

  response = GenerateContentResponse(
      candidates=[
          Candidate(
              content=Content(
                  parts=[
                      Part(
                          function_call=FunctionCall(
                              name='func_under_test',
                              args={'a': '1.0'},
                          )
                      )
                  ]
              )
          )
      ]
  )
  function_map = {'func_under_test': func_under_test}
  expected_parts = [
      Part(
          function_response=FunctionResponse(
              name='func_under_test',
              response={'result': '1.01'},
          )
      )
  ]
  actual_parts = get_function_response_parts(response, function_map)

  for actual_part, expected_part in zip(actual_parts, expected_parts):
    assert actual_part.model_dump_json(
        exclude_none=True
    ) == expected_part.model_dump_json(exclude_none=True)


def _function_call_with_id_response() -> GenerateContentResponse:
  return GenerateContentResponse(
      candidates=[
          Candidate(
              content=Content(
                  parts=[
                      Part(
                          function_call=FunctionCall(
                              id='call_1',
                              name='func_under_test',
                              args={'a': 1},
                          )
                      ),
                      Part(
                          function_call=FunctionCall(
                              id='call_2',
                              name='func_under_test',
                              args={'a': 2},
                          )
                      ),
                  ]
              )
          )
      ]
  )


def test_function_call_id_is_propagated():
  """Each function response preserves its corresponding function call id."""

  def func_under_test(a: int) -> int:
    return a + 1

  function_map = {'func_under_test': func_under_test}
  actual_parts = get_function_response_parts(
      _function_call_with_id_response(), function_map
  )

  assert len(actual_parts) == 2
  assert actual_parts[0].function_response.id == 'call_1'
  assert actual_parts[0].function_response.name == 'func_under_test'
  assert actual_parts[0].function_response.response == {'result': 2}
  assert actual_parts[1].function_response.id == 'call_2'
  assert actual_parts[1].function_response.name == 'func_under_test'
  assert actual_parts[1].function_response.response == {'result': 3}


@pytest.mark.asyncio
async def test_function_call_id_is_propagated_async():
  """The async path preserves each corresponding function call id."""

  def func_under_test(a: int) -> int:
    return a + 1

  function_map = {'func_under_test': func_under_test}
  actual_parts = await get_function_response_parts_async(
      _function_call_with_id_response(), function_map
  )

  assert len(actual_parts) == 2
  assert actual_parts[0].function_response.id == 'call_1'
  assert actual_parts[0].function_response.name == 'func_under_test'
  assert actual_parts[0].function_response.response == {'result': 2}
  assert actual_parts[1].function_response.id == 'call_2'
  assert actual_parts[1].function_response.name == 'func_under_test'
  assert actual_parts[1].function_response.response == {'result': 3}


def _datetime_and_uuid_response() -> GenerateContentResponse:
  return GenerateContentResponse(
      candidates=[
          Candidate(
              content=Content(
                  parts=[
                      Part(
                          function_call=FunctionCall(
                              name='func_under_test',
                              args={
                                  'when': '2026-11-10T09:30:00Z',
                                  'job_id': (
                                      '12345678-1234-5678-1234-567812345678'
                                  ),
                              },
                          )
                      )
                  ]
              )
          )
      ]
  )


def _datetime_and_uuid_func(when: datetime.datetime, job_id: uuid.UUID) -> str:
  assert isinstance(when, datetime.datetime)
  assert isinstance(job_id, uuid.UUID)
  return f'{when.isoformat()} {job_id}'


def test_datetime_and_uuid_values():
  """The tool receives datetime and UUID objects parsed from JSON strings."""
  function_map = {'func_under_test': _datetime_and_uuid_func}
  actual_parts = get_function_response_parts(
      _datetime_and_uuid_response(), function_map
  )

  assert len(actual_parts) == 1
  assert actual_parts[0].function_response.response == {
      'result': '2026-11-10T09:30:00+00:00 12345678-1234-5678-1234-567812345678'
  }


@pytest.mark.asyncio
async def test_datetime_and_uuid_values_async():
  """The async path parses datetime and UUID strings the same way."""
  function_map = {'func_under_test': _datetime_and_uuid_func}
  actual_parts = await get_function_response_parts_async(
      _datetime_and_uuid_response(), function_map
  )

  assert len(actual_parts) == 1
  assert actual_parts[0].function_response.response == {
      'result': '2026-11-10T09:30:00+00:00 12345678-1234-5678-1234-567812345678'
  }


@pytest.mark.asyncio
async def test_mcp_tool():
  if not _is_mcp_imported:
    return

  class MockMcpClientSession(McpClientSession):

    def __init__(self):
      self._read_stream = None
      self._write_stream = None

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
      return mcp_types.CallToolResult(
          content=[mcp_types.TextContent(type='text', text='1.01')]
      )

  mcp_to_genai_tool_adapter = McpToGenAiToolAdapter(
      session=MockMcpClientSession(),
      list_tools_result=mcp_types.ListToolsResult(tools=[]),
  )
  response = GenerateContentResponse(
      candidates=[
          Candidate(
              content=Content(
                  parts=[
                      Part(
                          function_call=FunctionCall(
                              name='tool',
                              args={'key1': 'value1', 'key2': 1},
                          )
                      )
                  ]
              )
          )
      ]
  )
  function_map = {'tool': mcp_to_genai_tool_adapter}
  actual_parts = await get_function_response_parts_async(response, function_map)
  actual_part = actual_parts[0]
  assert actual_part.function_response.name == 'tool'
  assert 'result' in actual_part.function_response.response
  assert (
      actual_part.function_response.response['result'].content[0].text
      == '1.01'
  )
  is_error = getattr(
      actual_part.function_response.response['result'],
      'isError',
      getattr(
          actual_part.function_response.response['result'], 'is_error', False
      ),
  )
  assert is_error == False



@pytest.mark.asyncio
async def test_mcp_tool_error():
  if not _is_mcp_imported:
    return

  class MockMcpClientSession(McpClientSession):

    def __init__(self):
      self._read_stream = None
      self._write_stream = None

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
      return mcp_types.CallToolResult(
          content=[mcp_types.TextContent(type='text', text='Internal error')],
          isError=True,
      )

  mcp_to_genai_tool_adapter = McpToGenAiToolAdapter(
      session=MockMcpClientSession(),
      list_tools_result=mcp_types.ListToolsResult(tools=[]),
  )
  response = GenerateContentResponse(
      candidates=[
          Candidate(
              content=Content(
                  parts=[
                      Part(
                          function_call=FunctionCall(
                              name='tool',
                              args={'key1': 'value1', 'key2': 1},
                          )
                      )
                  ]
              )
          )
      ]
  )
  function_map = {'tool': mcp_to_genai_tool_adapter}
  actual_parts = await get_function_response_parts_async(response, function_map)
  actual_part = actual_parts[0]
  assert actual_part.function_response.name == 'tool'
  assert 'error' in actual_part.function_response.response
  assert (
      actual_part.function_response.response['error'].content[0].text
      == 'Internal error'
  )
  is_error = getattr(
      actual_part.function_response.response['error'],
      'isError',
      getattr(
          actual_part.function_response.response['error'], 'is_error', False
      ),
  )
  assert is_error == True


def test_unknown_function_returns_error(caplog):
  """An unknown function call logs a warning and returns an error response."""
  response = GenerateContentResponse(
      candidates=[
          Candidate(
              content=Content(
                  parts=[
                      Part(
                          function_call=FunctionCall(
                              id='call_missing',
                              name='unknown_func',
                              args={'a': 1},
                          )
                      ),
                      Part(
                          function_call=FunctionCall(
                              id='call_missing_no_args',
                              name='unknown_no_args',
                          )
                      ),
                      Part(
                          function_call=FunctionCall(
                              id='call_empty_name',
                              name='',
                          )
                      ),
                  ]
              )
          )
      ]
  )
  with caplog.at_level(logging.WARNING, logger='google_genai.models'):
    actual_parts = get_function_response_parts(response, {})

  assert len(actual_parts) == 3
  assert actual_parts[0].function_response.id == 'call_missing'
  assert actual_parts[0].function_response.name == 'unknown_func'
  assert actual_parts[0].function_response.response == {
      'error': "Function 'unknown_func' is not found in the tools list."
  }
  assert actual_parts[1].function_response.id == 'call_missing_no_args'
  assert actual_parts[1].function_response.name == 'unknown_no_args'
  assert actual_parts[1].function_response.response == {
      'error': "Function 'unknown_no_args' is not found in the tools list."
  }
  assert actual_parts[2].function_response == FunctionResponse(
      id='call_empty_name',
      name='',
      response={'error': "Function '' is not found in the tools list."},
  )
  assert (
      "Function 'unknown_func' is not found in the tools list." in caplog.text
  )
  assert "Function '' is not found in the tools list." in caplog.text


def test_known_function_with_none_args_skipped():
  """Sync path skips known function calls whose args are None."""
  called = False

  def func_under_test() -> int:
    nonlocal called
    called = True
    return 1

  response = GenerateContentResponse(
      candidates=[
          Candidate(
              content=Content(
                  parts=[
                      Part(
                          function_call=FunctionCall(
                              id='call_no_args',
                              name='func_under_test',
                              args=None,
                          )
                      )
                  ]
              )
          )
      ]
  )
  actual_parts = get_function_response_parts(
      response, {'func_under_test': func_under_test}
  )

  assert not actual_parts
  assert not called


def test_mixed_known_and_unknown_functions():
  """Known functions still run when paired with an unknown function call."""

  def func_under_test(a: int) -> int:
    return a + 1

  response = GenerateContentResponse(
      candidates=[
          Candidate(
              content=Content(
                  parts=[
                      Part(
                          function_call=FunctionCall(
                              id='call_ok',
                              name='func_under_test',
                              args={'a': 1},
                          )
                      ),
                      Part(
                          function_call=FunctionCall(
                              id='call_missing',
                              name='unknown_func',
                          )
                      ),
                  ]
              )
          )
      ]
  )
  actual_parts = get_function_response_parts(
      response, {'func_under_test': func_under_test}
  )

  assert len(actual_parts) == 2
  assert actual_parts[0].function_response.id == 'call_ok'
  assert actual_parts[0].function_response.name == 'func_under_test'
  assert actual_parts[0].function_response.response == {'result': 2}
  assert actual_parts[1].function_response.id == 'call_missing'
  assert actual_parts[1].function_response.name == 'unknown_func'
  assert actual_parts[1].function_response.response == {
      'error': "Function 'unknown_func' is not found in the tools list."
  }


@pytest.mark.asyncio
async def test_unknown_function_returns_error_async(caplog):
  """The async path logs a warning and returns an error for unknown calls."""
  response = GenerateContentResponse(
      candidates=[
          Candidate(
              content=Content(
                  parts=[
                      Part(
                          function_call=FunctionCall(
                              id='call_missing',
                              name='unknown_func',
                          )
                      )
                  ]
              )
          )
      ]
  )
  with caplog.at_level(logging.WARNING, logger='google_genai.models'):
    actual_parts = await get_function_response_parts_async(response, {})

  assert len(actual_parts) == 1
  assert actual_parts[0].function_response.id == 'call_missing'
  assert actual_parts[0].function_response.name == 'unknown_func'
  assert actual_parts[0].function_response.response == {
      'error': "Function 'unknown_func' is not found in the tools list."
  }
  assert (
      "Function 'unknown_func' is not found in the tools list." in caplog.text
  )


@pytest.mark.asyncio
async def test_mixed_known_and_unknown_functions_async():
  """Known functions still run when paired with an unknown function call."""

  def func_under_test(a: int) -> int:
    return a + 1

  response = GenerateContentResponse(
      candidates=[
          Candidate(
              content=Content(
                  parts=[
                      Part(
                          function_call=FunctionCall(
                              id='call_ok',
                              name='func_under_test',
                              args={'a': 1},
                          )
                      ),
                      Part(
                          function_call=FunctionCall(
                              id='call_missing',
                              name='unknown_func',
                              args={},
                          )
                      ),
                  ]
              )
          )
      ]
  )
  actual_parts = await get_function_response_parts_async(
      response, {'func_under_test': func_under_test}
  )

  assert len(actual_parts) == 2
  assert actual_parts[0].function_response.id == 'call_ok'
  assert actual_parts[0].function_response.name == 'func_under_test'
  assert actual_parts[0].function_response.response == {'result': 2}
  assert actual_parts[1].function_response.id == 'call_missing'
  assert actual_parts[1].function_response.name == 'unknown_func'
  assert actual_parts[1].function_response.response == {
      'error': "Function 'unknown_func' is not found in the tools list."
  }


def _make_mock_api_client():
  api_client = mock.MagicMock(spec=_api_client.BaseApiClient)
  api_client.api_key = 'TEST_API_KEY'
  setattr(api_client, '_host', lambda: 'test_host')
  setattr(api_client, '_http_options', {'headers': {}})
  api_client.vertexai = False
  setattr(api_client, '_ws_connection', None)
  setattr(api_client, '_async_ws_connection', None)
  api_client.tls_connection = None
  return api_client


def test_afc_unknown_function_recovers_on_next_turn():
  """An unknown function call feeds back an error and recovers on next turn."""

  def func_under_test(a: int) -> int:
    return a + 1

  responses = iter([
      GenerateContentResponse(
          candidates=[
              Candidate(
                  content=Content(
                      role='model',
                      parts=[
                          Part(
                              function_call=FunctionCall(
                                  id='call_missing',
                                  name='unknown_func',
                                  args={'a': 1},
                              )
                          )
                      ],
                  )
              )
          ]
      ),
      GenerateContentResponse(
          candidates=[
              Candidate(
                  content=Content(
                      role='model',
                      parts=[
                          Part(
                              function_call=FunctionCall(
                                  id='call_ok',
                                  name='func_under_test',
                                  args={'a': 1},
                              )
                          )
                      ],
                  )
              )
          ]
      ),
      GenerateContentResponse(
          candidates=[
              Candidate(
                  content=Content(
                      role='model',
                      parts=[Part(text='The answer is 2.')],
                  )
              )
          ]
      ),
  ])
  seen_contents = []

  def fake_generate_content(*, model, contents, config):
    del model, config
    seen_contents.append(
        list(contents) if isinstance(contents, list) else contents
    )
    return next(responses)

  with mock.patch.object(
      models.Models, '_generate_content', side_effect=fake_generate_content
  ):
    result = models.Models(
        api_client_=_make_mock_api_client()
    ).generate_content(
        model='test_model',
        contents='compute 1 + 1',
        config=types.GenerateContentConfig(tools=[func_under_test]),
    )

  assert len(seen_contents) == 3
  assert seen_contents[1][-1].parts[0].function_response == FunctionResponse(
      id='call_missing',
      name='unknown_func',
      response={
          'error': "Function 'unknown_func' is not found in the tools list."
      },
  )
  assert seen_contents[2][-1].parts[0].function_response == FunctionResponse(
      id='call_ok',
      name='func_under_test',
      response={'result': 2},
  )
  assert result.text == 'The answer is 2.'
  assert len(result.automatic_function_calling_history) == 5


def test_afc_repeated_unknown_function_stops_at_max_remote_calls():
  """Repeated unknown function calls stop cleanly at maximum_remote_calls."""

  def func_under_test(a: int) -> int:
    return a + 1

  unknown_call_response = GenerateContentResponse(
      candidates=[
          Candidate(
              content=Content(
                  role='model',
                  parts=[
                      Part(
                          function_call=FunctionCall(
                              id='call_missing',
                              name='unknown_func',
                              args={'a': 1},
                          )
                      )
                  ],
              )
          )
      ]
  )

  with mock.patch.object(
      models.Models, '_generate_content', return_value=unknown_call_response
  ) as mock_generate_content:
    result = models.Models(
        api_client_=_make_mock_api_client()
    ).generate_content(
        model='test_model',
        contents='run the tool',
        config=types.GenerateContentConfig(
            tools=[func_under_test],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(
                maximum_remote_calls=3
            ),
        ),
    )

  assert mock_generate_content.call_count == 3
  assert (
      result.candidates[0].content.parts[0].function_call.name == 'unknown_func'
  )
  # 1 user prompt + 2 completed (model call, user error response) turns;
  # the 3rd call hits maximum_remote_calls and exits without executing.
  assert len(result.automatic_function_calling_history) == 5
  for history_index in (2, 4):
    assert result.automatic_function_calling_history[history_index].parts[
        0
    ].function_response.response == {
        'error': "Function 'unknown_func' is not found in the tools list."
    }


def test_empty_candidates_returns_no_parts():
  response = GenerateContentResponse(candidates=[])
  assert get_function_response_parts(response, {}) == []


@pytest.mark.asyncio
async def test_empty_candidates_returns_no_parts_async():
  response = GenerateContentResponse(candidates=[])
  assert await get_function_response_parts_async(response, {}) == []
