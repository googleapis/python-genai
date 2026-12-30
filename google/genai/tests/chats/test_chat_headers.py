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

"""Regression tests for custom headers and usage suffixes in chats/AFC."""

import pytest

from ... import Client
from ... import _api_client
from ... import types
from ... import version

if _api_client._get_http_client_backend() == 'httpx2':
  import httpx2 as httpx  # pylint: disable=g-import-not-at-top
else:
  import httpx  # pylint: disable=g-import-not-at-top


def _make_text_response(text: str = 'ok') -> dict:
  return {
      'candidates': [{
          'content': {
              'role': 'model',
              'parts': [{'text': text}],
          },
          'finishReason': 'STOP',
      }]
  }


def _add_one(x: int) -> int:
  """Adds one to x."""
  return x + 1


def test_chat_preserves_custom_headers_and_avoids_mutating_caller_config():
  captured_headers: list[httpx.Headers] = []

  def handler(request: httpx.Request) -> httpx.Response:
    captured_headers.append(request.headers)
    return httpx.Response(200, json=_make_text_response())

  httpx_client = httpx.Client(transport=httpx.MockTransport(handler))
  client = Client(
      api_key='test-api-key',
      http_options=types.HttpOptions(
          headers={
              'User-Agent': 'my-app/1.2.3',
              'x-goog-api-client': 'my-app/1.2.3',
          },
          httpx_client=httpx_client,
      ),
  )

  caller_config = types.GenerateContentConfig(temperature=0.3)
  chat = client.chats.create(model='gemini-2.5-flash', config=caller_config)

  # chats.create() must not mutate the caller's config.
  assert caller_config.http_options is None

  # Non-tool message: preserves custom headers, includes +chat, excludes +afc.
  chat.send_message('hello')
  assert len(captured_headers) == 1
  ua = captured_headers[0]['user-agent']
  api_client_hdr = captured_headers[0]['x-goog-api-client']
  sdk_label = f'google-genai-sdk/{version.__version__}'

  assert 'my-app/1.2.3' in ua
  assert f'{sdk_label}+chat' in ua
  assert '+afc' not in ua
  assert ua.count(sdk_label) == 1

  assert 'my-app/1.2.3' in api_client_hdr
  assert f'{sdk_label}+chat' in api_client_hdr
  assert '+afc' not in api_client_hdr
  assert api_client_hdr.count(sdk_label) == 1

  # Tool (AFC) message: preserves custom headers, includes +chat+afc.
  chat.send_message('add one', config={'tools': [_add_one]})
  assert len(captured_headers) == 2
  ua_afc = captured_headers[1]['user-agent']
  api_client_afc = captured_headers[1]['x-goog-api-client']

  assert 'my-app/1.2.3' in ua_afc
  assert '+chat' in ua_afc
  assert '+afc' in ua_afc
  assert ua_afc.count(sdk_label) == 1

  assert 'my-app/1.2.3' in api_client_afc
  assert '+chat' in api_client_afc
  assert '+afc' in api_client_afc
  assert api_client_afc.count(sdk_label) == 1

  # Subsequent non-tool message must not inherit +afc from the previous call.
  chat.send_message('follow-up without tools')
  assert len(captured_headers) == 3
  assert '+chat' in captured_headers[2]['user-agent']
  assert '+afc' not in captured_headers[2]['user-agent']
  assert '+chat' in captured_headers[2]['x-goog-api-client']
  assert '+afc' not in captured_headers[2]['x-goog-api-client']


@pytest.mark.asyncio
async def test_async_chat_preserves_custom_headers_and_gates_afc():
  captured_headers: list[httpx.Headers] = []

  async def handler(request: httpx.Request) -> httpx.Response:
    captured_headers.append(request.headers)
    return httpx.Response(200, json=_make_text_response())

  httpx_async_client = httpx.AsyncClient(
      transport=httpx.MockTransport(handler)
  )
  client = Client(
      api_key='test-api-key',
      http_options=types.HttpOptions(
          headers={
              'User-Agent': 'my-async-app/2.0',
              'x-goog-api-client': 'my-async-app/2.0',
          },
          httpx_async_client=httpx_async_client,
      ),
  )

  caller_headers = {'X-Caller': 'keep-me'}
  caller_config = types.GenerateContentConfig(
      http_options=types.HttpOptions(headers=caller_headers)
  )
  chat = client.aio.chats.create(model='gemini-2.5-flash', config=caller_config)
  assert caller_config.http_options.headers == {'X-Caller': 'keep-me'}

  await chat.send_message('hello')
  await chat.send_message('with tool', config={'tools': [_add_one]})
  await chat.send_message('without tool again')

  assert len(captured_headers) == 3
  assert 'my-async-app/2.0' in captured_headers[0]['user-agent']
  assert '+chat' in captured_headers[0]['user-agent']
  assert '+afc' not in captured_headers[0]['user-agent']

  assert 'my-async-app/2.0' in captured_headers[1]['user-agent']
  assert '+chat' in captured_headers[1]['user-agent']
  assert '+afc' in captured_headers[1]['user-agent']

  assert '+chat' in captured_headers[2]['user-agent']
  assert '+afc' not in captured_headers[2]['user-agent']
