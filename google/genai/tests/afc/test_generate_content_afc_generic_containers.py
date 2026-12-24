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

"""AFC end-to-end tests for set/frozenset/tuple parameter annotations.

Regression tests for https://github.com/googleapis/python-genai/issues/2013.
The model response is injected at the HTTP transport, so the whole
generate_content AFC loop (argument conversion, invocation, function response)
runs as it does for a real user.
"""

import json
from typing import Annotated, Any, Literal, Optional, Union

import httpx2 as httpx
import pydantic
import pytest

from ... import client as google_genai_client_module
from ... import types


class Item(pydantic.BaseModel):
  name: str
  qty: int


class FrozenItem(pydantic.BaseModel):
  model_config = pydantic.ConfigDict(frozen=True)
  name: str
  qty: int


# (annotation, JSON value the model sends, Python value the tool must receive)
POSITIVE_CASES = [
    pytest.param(set[str], ['a', 'b', 'a'], {'a', 'b'}, id='set_str'),
    pytest.param(frozenset[int], [1, 2, 2], frozenset({1, 2}), id='frozenset'),
    pytest.param(tuple[str, ...], ['a', 'b'], ('a', 'b'), id='tuple_var'),
    pytest.param(tuple[int, str], [1, 'x'], (1, 'x'), id='tuple_fixed'),
    pytest.param(Optional[set[str]], ['a'], {'a'}, id='optional_set'),
    pytest.param(set[str] | None, ['a'], {'a'}, id='pep604_set_or_none'),
    pytest.param(Union[set[str], int], ['a'], {'a'}, id='union_set_int'),
    pytest.param(
        tuple[Item, ...],
        [{'name': 'x', 'qty': 1}, {'name': 'y', 'qty': 2}],
        (Item(name='x', qty=1), Item(name='y', qty=2)),
        id='tuple_of_models',
    ),
    pytest.param(
        set[FrozenItem],
        [{'name': 'x', 'qty': 1}],
        {FrozenItem(name='x', qty=1)},
        id='set_of_frozen_models',
    ),
    pytest.param(
        list[set[str]], [['a', 'a'], ['b']], [{'a'}, {'b'}], id='list_of_sets'
    ),
    # Same isinstance() failure for other non-class annotations.
    pytest.param(Literal['a', 'b'], 'b', 'b', id='literal'),
    pytest.param(
        dict[str, Any], {'a': 1, 'b': [2]}, {'a': 1, 'b': [2]},
        id='dict_str_any',
    ),
    pytest.param(list[Any], [1, 'x'], [1, 'x'], id='list_any'),
    # Annotated[T, ...] must behave like T; metadata is ignored.
    pytest.param(Annotated[int, 'n'], 3, 3, id='annotated_int'),
    pytest.param(
        Annotated[set[str], 'z'], ['a', 'a'], {'a'}, id='annotated_set'
    ),
    pytest.param(
        Annotated[Literal['a', 'b'], 'x'], 'a', 'a', id='annotated_literal'
    ),
    pytest.param(
        Annotated[Item, 'm'],
        {'name': 'x', 'qty': 1},
        Item(name='x', qty=1),
        id='annotated_model',
    ),
    pytest.param(
        list[Annotated[int, 'n']], [1, 2], [1, 2], id='list_of_annotated'
    ),
    pytest.param(
        dict[str, Annotated[float, 'f']],
        {'a': 1.5},
        {'a': 1.5},
        id='dict_of_annotated',
    ),
    pytest.param(
        Optional[Annotated[list[str], 'q']],
        ['a'],
        ['a'],
        id='optional_annotated_list',
    ),
    pytest.param(
        Annotated[int, 'n'] | None, None, None, id='annotated_or_none_given_none'
    ),
    # Controls: these already work and must keep working.
    pytest.param(list[str], ['a', 'b'], ['a', 'b'], id='control_list'),
    pytest.param(dict[str, int], {'a': 1}, {'a': 1}, id='control_dict'),
    pytest.param(int, 3, 3, id='control_int'),
    pytest.param(
        Item, {'name': 'x', 'qty': 1}, Item(name='x', qty=1),
        id='control_model',
    ),
    pytest.param(
        list[Item],
        [{'name': 'x', 'qty': 1}],
        [Item(name='x', qty=1)],
        id='control_list_of_models',
    ),
]

# (annotation, JSON value that does not fit the annotation)
NEGATIVE_CASES = [
    pytest.param(set[str], 'abc', id='set_given_string'),
    pytest.param(frozenset[int], 5, id='frozenset_given_int'),
    pytest.param(tuple[int, str], 'abc', id='tuple_given_string'),
    pytest.param(set[int], ['a'], id='set_bad_item_type'),
    pytest.param(tuple[int, str], ['x', 1], id='tuple_fixed_bad_item_types'),
    pytest.param(tuple[int, str], [1, 'x', 2], id='tuple_fixed_wrong_length'),
    pytest.param(Optional[set[str]], 5, id='optional_set_given_int'),
    pytest.param(
        set[FrozenItem], [{'name': 'x'}], id='set_of_models_invalid_model'
    ),
    pytest.param(Literal['a', 'b'], 'c', id='literal_not_allowed'),
    pytest.param(Annotated[int, 'n'], 'abc', id='annotated_int_given_string'),
    pytest.param(
        list[Annotated[int, 'n']], ['x'], id='list_of_annotated_bad_item'
    ),
    pytest.param(
        Annotated[Item, 'm'], {'name': 'x'}, id='annotated_model_invalid'
    ),
]


def _function_call_response(args: dict[str, Any]) -> dict[str, Any]:
  return {
      'candidates': [{
          'content': {
              'role': 'model',
              'parts': [{'functionCall': {'name': 'tool', 'args': args}}],
          },
          'finishReason': 'STOP',
      }]
  }


_TEXT_RESPONSE = {
    'candidates': [{
        'content': {'role': 'model', 'parts': [{'text': 'done'}]},
        'finishReason': 'STOP',
    }]
}


class _FakeServer:
  """Returns a functionCall first, then text; records request bodies."""

  def __init__(self, args: dict[str, Any]):
    self.args = args
    self.requests: list[dict[str, Any]] = []

  def __call__(self, request: httpx.Request) -> httpx.Response:
    self.requests.append(json.loads(request.content))
    if len(self.requests) == 1:
      return httpx.Response(200, json=_function_call_response(self.args))
    return httpx.Response(200, json=_TEXT_RESPONSE)

  def function_response(self) -> dict[str, Any]:
    assert len(self.requests) == 2, self.requests
    part = self.requests[1]['contents'][-1]['parts'][0]
    return part['functionResponse']['response']


def _make_tool(annotation: Any, calls: list[Any], is_async: bool = False):
  if is_async:

    async def tool(items):
      calls.append(items)
      return 'ok'

  else:

    def tool(items):
      calls.append(items)
      return 'ok'

  tool.__annotations__ = {'items': annotation, 'return': str}
  return tool


def _sync_client(server: _FakeServer) -> google_genai_client_module.Client:
  return google_genai_client_module.Client(
      api_key='test-api-key',
      http_options=types.HttpOptions(
          httpx_client=httpx.Client(transport=httpx.MockTransport(server))
      ),
  )


def _async_client(server: _FakeServer) -> google_genai_client_module.Client:
  return google_genai_client_module.Client(
      api_key='test-api-key',
      http_options=types.HttpOptions(
          httpx_async_client=httpx.AsyncClient(
              transport=httpx.MockTransport(server)
          )
      ),
  )


def _assert_same(actual: Any, expected: Any):
  assert type(actual) is type(expected), (type(actual), actual)
  assert actual == expected
  if isinstance(expected, (list, tuple)):
    for a, e in zip(actual, expected):
      _assert_same(a, e)
  elif isinstance(expected, (set, frozenset)):
    assert {type(a) for a in actual} == {type(e) for e in expected}


@pytest.mark.parametrize('annotation, json_value, expected', POSITIVE_CASES)
def test_generate_content_afc_converts_container_args(
    annotation, json_value, expected
):
  server = _FakeServer({'items': json_value})
  calls: list[Any] = []
  response = _sync_client(server).models.generate_content(
      model='gemini-2.5-flash',
      contents='call the tool',
      config=types.GenerateContentConfig(
          tools=[_make_tool(annotation, calls)]
      ),
  )

  assert server.function_response() == {'result': 'ok'}
  assert len(calls) == 1
  _assert_same(calls[0], expected)
  assert response.text == 'done'


@pytest.mark.parametrize('annotation, json_value, expected', POSITIVE_CASES)
async def test_generate_content_async_afc_converts_container_args(
    annotation, json_value, expected
):
  server = _FakeServer({'items': json_value})
  calls: list[Any] = []
  response = await _async_client(server).aio.models.generate_content(
      model='gemini-2.5-flash',
      contents='call the tool',
      config=types.GenerateContentConfig(
          tools=[_make_tool(annotation, calls, is_async=True)]
      ),
  )

  assert server.function_response() == {'result': 'ok'}
  assert len(calls) == 1
  _assert_same(calls[0], expected)
  assert response.text == 'done'


def _assert_parse_error(function_response: dict[str, Any]):
  assert set(function_response) == {'error'}, function_response
  error = function_response['error']
  assert error.startswith(
      'Failed to parse parameter items for function tool'
  ), error
  assert 'isinstance()' not in error


@pytest.mark.parametrize('annotation, json_value', NEGATIVE_CASES)
def test_generate_content_afc_rejects_mismatched_container_args(
    annotation, json_value
):
  server = _FakeServer({'items': json_value})
  calls: list[Any] = []
  _sync_client(server).models.generate_content(
      model='gemini-2.5-flash',
      contents='call the tool',
      config=types.GenerateContentConfig(
          tools=[_make_tool(annotation, calls)]
      ),
  )

  assert calls == []
  _assert_parse_error(server.function_response())


@pytest.mark.parametrize('annotation, json_value', NEGATIVE_CASES)
async def test_generate_content_async_afc_rejects_mismatched_container_args(
    annotation, json_value
):
  server = _FakeServer({'items': json_value})
  calls: list[Any] = []
  await _async_client(server).aio.models.generate_content(
      model='gemini-2.5-flash',
      contents='call the tool',
      config=types.GenerateContentConfig(
          tools=[_make_tool(annotation, calls, is_async=True)]
      ),
  )

  assert calls == []
  _assert_parse_error(server.function_response())
