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

"""Tests for async stream."""

import asyncio
import base64
import io
import json
import sys
from typing import Any, List, Optional
from unittest import mock
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch
import google.auth.transport.requests
import pytest
import requests


try:
  import aiohttp

  AIOHTTP_NOT_INSTALLED = False
except ImportError:
  AIOHTTP_NOT_INSTALLED = True
  aiohttp = mock.MagicMock()

from ... import _api_client as api_client
from ... import Client
from ... import errors
from ... import models
from ... import types
from . import test_sync_stream

if api_client._get_http_client_backend() == 'httpx2':
  import httpx2 as httpx  # pylint: disable=g-import-not-at-top
else:
  import httpx  # pylint: disable=g-import-not-at-top


EVENT_STREAM_DATA_WITH_ERROR = [
    b'{"candidates":[{"content":{"parts":[{"text":"test"}],"role":"model"}}]}',
    b'\n',
    b'{"error":{"code":500,"message":"Error","status":"INTERNAL"}}',
]


class MockHTTPXResponse(httpx.Response):
  """Mock httpx.Response class for testing."""

  def __init__(self, lines: List[str]):
    self.aiter_bytes = MagicMock(return_value=self._async_byte_iterator(lines))
    self.aclose = AsyncMock()

  async def _async_byte_iterator(self, lines: List[str]):
    for line in lines:
      yield line.encode('utf-8') + b'\n'


def _aiohttp_stream_reader(data: bytes, eof: bool = True):
  """Returns a real aiohttp StreamReader already fed with data."""
  reader = aiohttp.StreamReader(
      mock.Mock(_reading_paused=False),
      2**16,
      loop=asyncio.get_running_loop(),
  )
  reader.feed_data(data)
  if eof:
    reader.feed_eof()
  return reader


class MockAIOHTTPResponse(aiohttp.ClientResponse):

  def __init__(self, lines: List[str]):
    self.content = _aiohttp_stream_reader(
        b'\n'.join(line.encode('utf-8') for line in lines) + b'\n'
    )
    self.release = MagicMock()


class _ChunkedContent:
  """Fake aiohttp content whose iter_any() returns each piece as its own read.

  A real StreamReader that was fed before reading returns everything buffered
  in one iter_any() step, so it cannot exercise lines that span reads.
  """

  def __init__(self, pieces: List[bytes]):
    self._pieces = pieces

  async def iter_any(self):
    for piece in self._pieces:
      await asyncio.sleep(0)
      yield piece


def _split_into_pieces(data: bytes, piece_size: int) -> List[bytes]:
  return [data[i : i + piece_size] for i in range(0, len(data), piece_size)]


class MockAIOHTTPResponseFromReader(aiohttp.ClientResponse):

  def __init__(self, content):
    self.content = content
    self.release = MagicMock()


@pytest.fixture
def responses() -> api_client.HttpResponse:
  return api_client.HttpResponse(headers={})


requires_aiohttp = pytest.mark.skipif(
    AIOHTTP_NOT_INSTALLED, reason="aiohttp is not installed, skipping test."
)


def test_invalid_response_stream_type(responses: api_client.HttpResponse):
  """Tests that an invalid response stream type raises an error."""
  api_client.has_aiohttp = False
  with pytest.raises(
      TypeError,
      match="Expected self.response_stream",
  ):

    async def run():
      async for _ in responses._aiter_response_stream():
        pass

    asyncio.run(run())


@pytest.mark.asyncio
async def test_httpx_simple_lines(responses: api_client.HttpResponse):
  lines = ["hello", "world", "testing"]
  mock_response = MockHTTPXResponse(lines)
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == lines
  mock_response.aiter_bytes.assert_called_once()
  mock_response.aclose.assert_called_once()


@pytest.mark.asyncio
async def test_httpx_data_prefix(responses: api_client.HttpResponse):
  lines = ["data: { 'message': 'hello' }", "", "data: { 'status': 'ok' }"]
  mock_response = MockHTTPXResponse(lines)
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == ["{ 'message': 'hello' }", "{ 'status': 'ok' }"]
  mock_response.aiter_bytes.assert_called_once()
  mock_response.aclose.assert_called_once()

@pytest.mark.asyncio
async def test_httpx_multiline_data(responses: api_client.HttpResponse) -> None:
  lines = [
      "data: {",
      "data:   'message': 'hello'",
      "data: }",
      "",
  ]
  mock_response = MockHTTPXResponse(lines)
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == ["{\n  'message': 'hello'\n}"]
  mock_response.aiter_bytes.assert_called_once()
  mock_response.aclose.assert_called_once()


def test_httpx_multiline_data_sync(responses: api_client.HttpResponse) -> None:
  lines = [
      "data: {",
      "data:   'message': 'hello'",
      "data: }",
      "",
  ]
  mock_response = MagicMock(spec=httpx.Response)
  mock_response.iter_bytes.return_value = iter(
      [b'\n'.join(line.encode('utf-8') for line in lines) + b'\n']
  )
  responses.response_stream = mock_response

  results = list(responses._iter_response_stream())

  assert results == ["{\n  'message': 'hello'\n}"]


@pytest.mark.asyncio
async def test_httpx_multiple_json_chunk(responses: api_client.HttpResponse):
  lines = [
      '{ "id": 1 }',
      "",
      'data: { "id": 2 }',
      "",
      'data: { "id": 3 }',
  ]
  mock_response = MockHTTPXResponse(lines)
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == ['{ "id": 1 }', '{ "id": 2 }', '{ "id": 3 }']
  mock_response.aiter_bytes.assert_called_once()
  mock_response.aclose.assert_called_once()


@pytest.mark.asyncio
async def test_httpx_incomplete_json_at_end(responses: api_client.HttpResponse):
  lines = ['{ "partial": "data"']  # Missing closing brace
  mock_response = MockHTTPXResponse(lines)
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  # The remaining chunk is yielded
  assert results == ['{ "partial": "data"']
  mock_response.aiter_bytes.assert_called_once()
  mock_response.aclose.assert_called_once()


@pytest.mark.asyncio
async def test_httpx_empty_stream(responses: api_client.HttpResponse):
  lines: List[str] = []
  mock_response = MockHTTPXResponse(lines)
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == []
  mock_response.aiter_bytes.assert_called_once()
  mock_response.aclose.assert_called_once()


# Async aiohttp
@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_simple_lines(responses: api_client.HttpResponse):
  api_client.has_aiohttp = True  # Force aiohttp
  lines = ["hello", "world", "testing"]
  # Use the mock class that pretends to be aiohttp.ClientResponse
  mock_response = MockAIOHTTPResponse(lines)
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == lines
  mock_response.release.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_data_prefix(responses: api_client.HttpResponse):
  api_client.has_aiohttp = True  # Force aiohttp
  lines = ["data: { 'message': 'hello' }", "", "data: { 'status': 'ok' }"]
  # Use the mock class that pretends to be aiohttp.ClientResponse
  mock_response = MockAIOHTTPResponse(lines)
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == ["{ 'message': 'hello' }", "{ 'status': 'ok' }"]
  mock_response.release.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_multiple_json_chunks(responses: api_client.HttpResponse):
  api_client.has_aiohttp = True  # Force aiohttp
  lines = [
      '{ "id": 1 }',
      "",  # empty line to check robustness
      'data: { "id": 2 }',
      "",
      'data: { "id": 3 }',
  ]
  # Use the mock class that pretends to be aiohttp.ClientResponse
  mock_response = MockAIOHTTPResponse(lines)
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == ['{ "id": 1 }', '{ "id": 2 }', '{ "id": 3 }']
  mock_response.release.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_incomplete_json_at_end(
    responses: api_client.HttpResponse,
):
  api_client.has_aiohttp = True  # Force aiohttp
  lines = ['{ "partial": "data"']  # Missing closing brace
  # Use the mock class that pretends to be aiohttp.ClientResponse
  mock_response = MockAIOHTTPResponse(lines)
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == ['{ "partial": "data"']
  mock_response.release.assert_called_once()


RAW_LINES_WITH_BRACES_IN_STRINGS = [
    '{"content": {"parts": [{"text": "unmatched {"}]}, "id": "evt1"}',
    '{"content": {"parts": [{"text": "unmatched }"}]}, "id": "evt2"}',
    '{"text": "quote \\" then {", "id": "evt3"}',
    '{"id": "evt4"}',
    '{"path": "C:\\\\", "note": "{", "id": "evt5"}',
]


def test_segments_raw_lines_with_braces_in_strings(
    responses: api_client.HttpResponse,
):
  """Braces inside string values do not merge raw JSON lines."""
  responses.response_stream = httpx.Response(
      200, content='\n'.join(RAW_LINES_WITH_BRACES_IN_STRINGS).encode()
  )

  results = [segment['id'] for segment in responses.segments()]

  assert results == ['evt1', 'evt2', 'evt3', 'evt4', 'evt5']


def test_httpx_raw_lines_with_braces_in_strings_sync(
    responses: api_client.HttpResponse,
):
  """The sync line iterator yields one chunk per raw JSON line."""
  mock_response = MagicMock(spec=httpx.Response)
  mock_response.iter_bytes.return_value = iter([
      line.encode('utf-8') + b'\n' for line in RAW_LINES_WITH_BRACES_IN_STRINGS
  ])
  responses.response_stream = mock_response

  results = list(responses._iter_response_stream())

  assert results == RAW_LINES_WITH_BRACES_IN_STRINGS


@pytest.mark.asyncio
async def test_httpx_raw_lines_with_braces_in_strings(
    responses: api_client.HttpResponse,
):
  """The async httpx iterator yields one chunk per raw JSON line."""
  mock_response = MockHTTPXResponse(RAW_LINES_WITH_BRACES_IN_STRINGS)
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == RAW_LINES_WITH_BRACES_IN_STRINGS
  mock_response.aclose.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_raw_lines_with_braces_in_strings(
    responses: api_client.HttpResponse,
):
  """The aiohttp iterator yields one chunk per raw JSON line."""
  api_client.has_aiohttp = True
  mock_response = MockAIOHTTPResponse(RAW_LINES_WITH_BRACES_IN_STRINGS)
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == RAW_LINES_WITH_BRACES_IN_STRINGS
  mock_response.release.assert_called_once()


@pytest.mark.asyncio
async def test_httpx_multiline_json_with_brace_in_string(
    responses: api_client.HttpResponse,
):
  """String state carries across the lines of a pretty-printed object."""
  error_lines = [
      '{',
      '  "error": {',
      '    "code": 400,',
      '    "message": "bad template {name"',
      '  }',
      '}',
  ]
  mock_response = MockHTTPXResponse(error_lines + ['{"id": "next"}'])
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == [''.join(error_lines), '{"id": "next"}']
  mock_response.aclose.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_large_sse_line_with_thought_signature(
    responses: api_client.HttpResponse,
):
  """Verifies large SSE lines (e.g. thoughtSignature) don't hit LineTooLong.

  aiohttp's StreamReader.readline() enforces a maximum line length based on
  the session's read_bufsize (default: 2**16), which gives a _high_water limit
  of 131072 bytes. Thinking models can return a thoughtSignature field large
  enough to push a single SSE data: line past this limit, causing LineTooLong.

  This test uses a real aiohttp StreamReader and confirms a 150KB line is
  streamed successfully.
  """
  api_client.has_aiohttp = True

  # Build a single SSE line larger than aiohttp's default limit (131072)
  large_thought_sig = "A" * 150_000  # > 131072 bytes
  large_sse_payload = (
      f'{{"candidates": [{{"content": {{"parts": [{{"text": "",'
      f'"thoughtSignature": "{large_thought_sig}"}}]}}}}]}}'
  )
  lines = [f"data: {large_sse_payload}", ""]

  mock_response = MockAIOHTTPResponse(lines)
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert len(results) == 1
  assert "thoughtSignature" in results[0]
  assert large_thought_sig in results[0]
  mock_response.release.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_sse_line_larger_than_read_buffer_size(
    responses: api_client.HttpResponse,
):
  """Verifies an SSE line over every aiohttp line cap is delivered whole.

  The payload exceeds both READ_BUFFER_SIZE and the 2 * read_bufsize high-water
  mark of the session the SDK creates.
  """
  api_client.has_aiohttp = True
  payload = (
      '{"inlineData": {"data": "'
      + 'A' * (2 * api_client.READ_BUFFER_SIZE + 1)
      + '"}}'
  )
  body = (
      b'data: {"text": "hi"}\r\n\r\n'
      + b'data: '
      + payload.encode()
      + b'\r\n\r\n'
  )
  mock_response = MockAIOHTTPResponseFromReader(
      _ChunkedContent(_split_into_pieces(body, 65536))
  )
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == ['{"text": "hi"}', payload]
  mock_response.release.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_lines_split_across_reads(
    responses: api_client.HttpResponse,
):
  """Verifies lines are reassembled when every byte arrives in its own read."""
  api_client.has_aiohttp = True
  body = b'data: { "id": 1 }\r\n\r\ndata: { "id": 2 }\r\n\r\n'
  mock_response = MockAIOHTTPResponseFromReader(
      _ChunkedContent(_split_into_pieces(body, 1))
  )
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == ['{ "id": 1 }', '{ "id": 2 }']
  mock_response.release.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_line_spanning_several_reads(
    responses: api_client.HttpResponse,
):
  """Verifies a line over three reads and a CRLF split across two reads."""
  api_client.has_aiohttp = True
  pieces = [
      b'data: {"te',
      b'xt": ',
      b'"hi"}\r',
      b'\n\r\ndata: { "id": 2 }',
      b'\r\n\r\n',
  ]
  mock_response = MockAIOHTTPResponseFromReader(_ChunkedContent(pieces))
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == ['{"text": "hi"}', '{ "id": 2 }']
  mock_response.release.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_trailing_line_without_newline(
    responses: api_client.HttpResponse,
):
  """Verifies a final line with no newline is still yielded."""
  api_client.has_aiohttp = True
  mock_response = MockAIOHTTPResponseFromReader(
      _aiohttp_stream_reader(b'{ "id": 1 }')
  )
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == ['{ "id": 1 }']
  mock_response.release.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_empty_stream(responses: api_client.HttpResponse):
  """Verifies an empty body yields nothing and releases the response."""
  api_client.has_aiohttp = True
  mock_response = MockAIOHTTPResponseFromReader(_aiohttp_stream_reader(b''))
  responses.response_stream = mock_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == []
  mock_response.release.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_stream_error_releases_response(
    responses: api_client.HttpResponse,
):
  """Verifies a transport error propagates and the response is released."""
  api_client.has_aiohttp = True
  reader = _aiohttp_stream_reader(b'data: { "id": 1 }\r\n', eof=False)
  reader.set_exception(aiohttp.ClientPayloadError('boom'))
  mock_response = MockAIOHTTPResponseFromReader(reader)
  responses.response_stream = mock_response

  with pytest.raises(aiohttp.ClientPayloadError, match='boom'):
    async for _ in responses._aiter_response_stream():
      pass
  mock_response.release.assert_called_once()


def mock_response(chunks):
  mock_stream = MagicMock(spec=httpx.SyncByteStream)
  mock_stream.__iter__.return_value = chunks
  return httpx.Response(
      status_code=200,
      stream=mock_stream,
  )


@patch.object(httpx.Client, 'send')
def test_error_event_in_streamed_responses_bad_json(mock_send_method):
  with_bad_json = [
      b'{"candidates":[{"content":{"parts":[{"text":"test"}],"role":"model"}}]}',
      b'\n',
      b'{"error": bad_json}',
  ]
  mock_send_method.return_value = mock_response(with_bad_json)

  client = api_client.BaseApiClient(api_key='test_api_key')
  stream = client.request_streamed('POST', 'models/gemini-2.5-flash', {})

  chunk = next(stream)
  assert chunk == types.HttpResponse(
      headers={},
      body=(
          '{"candidates": [{"content": {"parts": [{"text": "test"}], "role":'
          ' "model"}}]}'
      ),
  )

  with pytest.raises(errors.UnknownApiResponseError):
    next(stream)


@patch.object(httpx.Client, 'send')
def test_error_event_in_streamed_responses(mock_send_method):
  mock_send_method.return_value = mock_response(EVENT_STREAM_DATA_WITH_ERROR)

  client = api_client.BaseApiClient(api_key='test_api_key')
  stream = client.request_streamed('POST', 'models/gemini-2.5-flash', {})

  chunk = next(stream)
  assert chunk == types.HttpResponse(
      body=(
          '{"candidates": [{"content": {"parts": [{"text": "test"}], "role":'
          ' "model"}}]}'
      ),
      headers={},
  )

  with pytest.raises(errors.ServerError):
    next(stream)


@patch.object(httpx.Client, 'send')
def test_error_event_in_generate_content_stream(mock_send_method):
  mock_send_method.return_value = mock_response(EVENT_STREAM_DATA_WITH_ERROR)

  client = Client(api_key='test_api_key')
  generated_response = client.models.generate_content_stream(
      model='gemini-2.5-flash',
      contents='Tell me a story in 300 words.',
  )

  chunk = next(generated_response)
  assert chunk == types.GenerateContentResponse(
      candidates=[
          types.Candidate(
              content=types.Content(
                  parts=[
                      types.Part(
                          text='test'
                      ),
                  ],
                  role='model'
              )
          ),
      ],
      sdk_http_response=types.HttpResponse(headers={})
  )

  with pytest.raises(errors.ServerError):
    next(generated_response)


async def _async_httpx_response(_):
  async def _aiter():
    for chunk in EVENT_STREAM_DATA_WITH_ERROR:
      yield chunk

  mock_stream = MagicMock(spec=httpx.AsyncByteStream)
  mock_stream.__aiter__.side_effect = _aiter
  mock_stream.aclose = AsyncMock()
  return httpx.Response(
      status_code=200,
      stream=mock_stream,
  )


@patch.object(httpx, 'AsyncBaseTransport')
@pytest.mark.asyncio
async def test_error_event_in_streamed_responses_async(mock_transport):
  client = api_client.BaseApiClient(
      api_key='test_api_key',
      http_options=types.HttpOptions(
          async_client_args={'transport': mock_transport}
          ),
      )
  mock_transport.handle_async_request = _async_httpx_response
  mock_transport.aclose = AsyncMock()

  resp = await client.async_request_streamed(
      'POST', 'models/gemini-2.5-flash', {'key': 'value'}
  )

  chunk = await anext(resp)
  assert chunk == types.HttpResponse(
      headers={},
      body=(
          '{"candidates": [{"content": {"parts": [{"text": "test"}], "role":'
          ' "model"}}]}'
      ),
  )

  with pytest.raises(errors.ServerError):
    await anext(resp)


@patch.object(httpx, 'AsyncBaseTransport')
@pytest.mark.asyncio
async def test_error_event_in_generate_content_stream_async(mock_transport):
  client = Client(
      api_key='test_api_key',
      http_options=types.HttpOptions(
          async_client_args={'transport': mock_transport}
      ),
  )
  mock_transport.handle_async_request = _async_httpx_response
  mock_transport.aclose = AsyncMock()

  generated_response = await client.aio.models.generate_content_stream(
      model='gemini-2.5-flash',
      contents='Tell me a story in 300 words.',
  )

  chunk = await anext(generated_response)
  assert chunk == types.GenerateContentResponse(
      candidates=[
          types.Candidate(
              content=types.Content(
                  parts=[
                      types.Part(
                          text='test'
                      ),
                  ],
                  role='model'
              )
          ),
      ],
      sdk_http_response=types.HttpResponse(headers={})
  )

  with pytest.raises(errors.ServerError):
    await anext(generated_response)


_LINE_SEPARATORS = pytest.mark.parametrize(
    'sep', ['\u2028', '\u2029', '\x85'], ids=['u2028', 'u2029', 'u0085']
)


def _sse_body_with_separator(sep: str) -> bytes:
  return b''.join(
      b'data: '
      + json.dumps(c, ensure_ascii=False).encode('utf-8')
      + b'\r\n\r\n'
      for c in _sse_events_with_separator(sep)
  )


def _sse_events_with_separator(sep: str) -> list[dict[str, Any]]:
  return [
      {
          'candidates': [{
              'content': {
                  'role': 'model',
                  'parts': [{'text': f'line one{sep}line two'}],
              }
          }]
      },
      {
          'candidates': [{
              'content': {'role': 'model', 'parts': [{'text': ' done'}]},
              'finishReason': 'STOP',
          }]
      },
  ]


def _sse_handler(sep: str):
  def handler(_: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        content=_sse_body_with_separator(sep),
        headers={'content-type': 'text/event-stream'},
    )

  return handler


@_LINE_SEPARATORS
def test_generate_content_stream_line_separator_in_text(sep):
  """Unicode line separators inside a JSON string do not split an SSE line."""
  client = Client(
      api_key='test_api_key',
      http_options=types.HttpOptions(
          client_args={'transport': httpx.MockTransport(_sse_handler(sep))}
      ),
  )

  stream = client.models.generate_content_stream(
      model='gemini-2.5-flash', contents='hi'
  )

  assert [c.text for c in stream] == [f'line one{sep}line two', ' done']


@_LINE_SEPARATORS
@pytest.mark.asyncio
async def test_generate_content_stream_line_separator_in_text_async(sep):
  """Async httpx streams keep Unicode line separators inside JSON strings."""
  client = Client(
      api_key='test_api_key',
      http_options=types.HttpOptions(
          async_client_args={
              'transport': httpx.MockTransport(_sse_handler(sep))
          }
      ),
  )

  stream = await client.aio.models.generate_content_stream(
      model='gemini-2.5-flash', contents='hi'
  )

  assert [c.text async for c in stream] == [
      f'line one{sep}line two',
      ' done',
  ]


@_LINE_SEPARATORS
def test_requests_stream_line_separator_in_text(sep):
  """The requests transport splits SSE lines only at CR, LF and CRLF."""
  resp = requests.Response()
  resp.status_code = 200
  resp.raw = io.BytesIO(_sse_body_with_separator(sep))
  resp.encoding = 'utf-8'

  results = list(
      api_client.HttpResponse(
          headers={}, response_stream=resp
      )._iter_response_stream()
  )

  assert results == [
      json.dumps(c, ensure_ascii=False) for c in _sse_events_with_separator(sep)
  ]


def test_httpx_stream_crlf_split_across_chunks():
  """A CRLF split across two chunks ends exactly one line.

  A spurious empty line would end the event early and split the multi-line
  data field into two events.
  """
  chunks = [b'data: {"a":\r', b'\ndata: 1}\r\n\r\n']
  resp = api_client.HttpResponse(
      headers={}, response_stream=mock_response(chunks)
  )

  assert list(resp._iter_response_stream()) == ['{"a":\n1}']


@pytest.mark.parametrize(
    'chunks, expected',
    [
        ([b'x\r', b'\ny\n'], ['x', 'y']),
        ([b'x\r', b'y\n'], ['x', 'y']),
        ([b'x\r', b'\r\n'], ['x', '']),
        ([b'x\r'], ['x']),
    ],
    ids=['crlf_split', 'cr_then_text', 'cr_then_crlf', 'cr_at_end'],
)
def test_iter_sse_lines_trailing_cr_at_chunk_end(chunks, expected):
  """A CR at a chunk end is held until the next chunk shows if LF follows."""
  assert list(api_client._iter_sse_lines(chunks)) == expected


def test_httpx_stream_cr_only_terminators():
  """A bare CR ends a line, as the SSE format requires."""
  chunks = [b'data: {"a": 1}\r\rdata: {"b": 2}\r\r']
  resp = api_client.HttpResponse(
      headers={}, response_stream=mock_response(chunks)
  )

  assert list(resp._iter_response_stream()) == ['{"a": 1}', '{"b": 2}']


def test_httpx_stream_multibyte_char_split_across_chunks():
  """A UTF-8 character split across chunks decodes as one character."""
  chunks = [b'data: {"t": "x\xe2\x80', b'\xa8y"}\n\n']
  resp = api_client.HttpResponse(
      headers={}, response_stream=mock_response(chunks)
  )

  assert list(resp._iter_response_stream()) == ['{"t": "x\u2028y"}']


def test_httpx_stream_multiline_data_with_line_separator():
  """Multi-line data fields still join with LF around a U+2028."""
  chunks = [b'data: {"t": "a\xe2\x80\xa8b",\n', b'data: "u": 1}\n\n']
  resp = api_client.HttpResponse(
      headers={}, response_stream=mock_response(chunks)
  )

  assert list(resp._iter_response_stream()) == ['{"t": "a\u2028b",\n"u": 1}']


def test_httpx_stream_invalid_utf8_is_replaced():
  """Invalid UTF-8 bytes become U+FFFD instead of raising."""
  chunks = [b'data: {"t": "\xff"}\n\n']
  resp = api_client.HttpResponse(
      headers={}, response_stream=mock_response(chunks)
  )

  assert list(resp._iter_response_stream()) == ['{"t": "\ufffd"}']


def test_httpx_stream_final_line_without_terminator():
  """A last line with no terminator is still yielded at end of stream."""
  chunks = [b'data: {"a": 1}\n\n{"error": ', b'{"code": 500}}']
  resp = api_client.HttpResponse(
      headers={}, response_stream=mock_response(chunks)
  )

  assert list(resp._iter_response_stream()) == [
      '{"a": 1}',
      '{"error": {"code": 500}}',
  ]


@pytest.mark.asyncio
async def test_httpx_async_stream_line_separator_in_text(
    responses: api_client.HttpResponse,
):
  """The async httpx branch keeps a U+2028 line whole and closes once."""
  httpx_response = MockHTTPXResponse(
      ['data: {"t": "a\u2028b"}', '', 'data: {"t": "c"}', '']
  )
  responses.response_stream = httpx_response

  results = [line async for line in responses._aiter_response_stream()]

  assert results == ['{"t": "a\u2028b"}', '{"t": "c"}']
  httpx_response.aclose.assert_called_once()


# pylint: disable=protected-access
def _build_requests_response(
    status_code: int,
    body_bytes: bytes,
    content_type: Optional[str] = 'application/json',
    reason: str = 'OK',
) -> requests.Response:
  """Builds a requests.Response the way HTTPAdapter.build_response does."""
  resp = requests.Response()
  resp.status_code = status_code
  resp.reason = reason
  resp.headers = requests.structures.CaseInsensitiveDict(
      {'Content-Type': content_type} if content_type is not None else {}
  )
  resp.encoding = requests.utils.get_encoding_from_headers(resp.headers)
  resp.raw = io.BytesIO(body_bytes)
  return resp


def _client_with_authorized_session(resp: requests.Response) -> Client:
  """Returns a Client wired to a mock AuthorizedSession returning `resp`."""
  client = Client(api_key='test_api_key')
  mock_session = mock.create_autospec(
      google.auth.transport.requests.AuthorizedSession, instance=True
  )
  mock_session._is_mtls = False
  mock_session.request.return_value = resp
  client._api_client._authorized_session = mock_session
  return client


def test_authorized_session_sse_error_defaults_to_utf8():
  """AuthorizedSession HTTP errors without charset decode UTF-8 CJK messages."""
  error_message = '无效的请求参数：内容不能为空'
  body = json.dumps(
      {
          'error': {
              'code': 400,
              'message': error_message,
              'status': 'INVALID_ARGUMENT',
          }
      },
      ensure_ascii=False,
  ).encode('utf-8')
  resp = _build_requests_response(
      400, body, content_type='text/event-stream', reason='Bad Request'
  )
  assert resp.encoding == 'ISO-8859-1'
  client = _client_with_authorized_session(resp)

  with patch.object(
      client._api_client, '_use_google_auth_sync', return_value=True
  ):
    with pytest.raises(errors.ClientError) as exc_info:
      list(
          client.models.generate_content_stream(
              model='gemini-2.5-flash', contents='hi'
          )
      )

  assert exc_info.value.message == error_message


@pytest.mark.parametrize(
    'content_type,initial_encoding',
    [
        ('text/plain', 'ISO-8859-1'),
        (None, None),
    ],
    ids=['text_plain', 'missing_content_type'],
)
def test_authorized_session_non_stream_missing_charset_defaults_to_utf8(
    content_type: Optional[str], initial_encoding: Optional[str]
):
  """AuthorizedSession non-streaming responses without charset use UTF-8."""
  expected_text = '你好世界 — 11\u2011inch'
  body = json.dumps(
      {
          'candidates': [{
              'content': {
                  'role': 'model',
                  'parts': [{'text': expected_text}],
              }
          }]
      },
      ensure_ascii=False,
  ).encode('utf-8')
  resp = _build_requests_response(200, body, content_type=content_type)
  assert resp.encoding == initial_encoding
  client = _client_with_authorized_session(resp)

  with patch.object(
      client._api_client, '_use_google_auth_sync', return_value=True
  ):
    result = client.models.generate_content(
        model='gemini-2.5-flash', contents='hi'
    )

  assert result.text == expected_text
  assert resp.encoding == 'utf-8'


@pytest.mark.parametrize(
    'use_destination', [False, True], ids=['bytes', 'destination']
)
def test_authorized_session_download_error_defaults_to_utf8(
    use_destination: bool,
):
  """AuthorizedSession download_file errors without charset decode UTF-8."""
  error_message = '文件不存在：请检查资源路径'
  body = json.dumps(
      {
          'error': {
              'code': 404,
              'message': error_message,
              'status': 'NOT_FOUND',
          }
      },
      ensure_ascii=False,
  ).encode('utf-8')
  resp = _build_requests_response(
      404, body, content_type='text/plain', reason='Not Found'
  )
  assert resp.encoding == 'ISO-8859-1'
  client = _client_with_authorized_session(resp)
  dest = io.BytesIO() if use_destination else None

  with patch.object(
      client._api_client, '_use_google_auth_sync', return_value=True
  ):
    with pytest.raises(errors.ClientError) as exc_info:
      client._api_client.download_file(
          'files/missing:download', destination=dest
      )

  assert exc_info.value.message == error_message


def test_authorized_session_respects_explicit_charset():
  """Explicit charset parameters in Content-Type are preserved unchanged."""
  body = json.dumps(
      {
          'candidates': [{
              'content': {
                  'role': 'model',
                  'parts': [{'text': 'café'}],
              }
          }]
      },
      ensure_ascii=False,
  ).encode('iso-8859-1')
  resp = _build_requests_response(
      200, body, content_type='text/plain; charset=iso-8859-1'
  )
  assert resp.encoding == 'iso-8859-1'
  client = _client_with_authorized_session(resp)

  with patch.object(
      client._api_client, '_use_google_auth_sync', return_value=True
  ):
    result = client.models.generate_content(
        model='gemini-2.5-flash', contents='hi'
    )

  assert resp.encoding == 'iso-8859-1'
  assert result.text == 'café'


def test_authorized_session_stream_cjk_utf8_with_iso8859_1_encoding():
  """Sync SSE streaming decodes multibyte CJK UTF-8 across 512-byte reads."""
  cjk_tail = '内部测试：日本語テキスト — 11\u2011inch'
  prefix = (
      'data: {"candidates": [{"content": {"role": "model", "parts": [{"text": "'
  )
  # Pad ASCII so the 3-byte UTF-8 sequence for '内' (\xe5\x86\x85) straddles 512.
  pad_len = 511 - len(prefix.encode('utf-8'))
  first_text = ('a' * pad_len) + cjk_tail
  events = [
      {
          'candidates': [{
              'content': {'role': 'model', 'parts': [{'text': first_text}]},
          }]
      },
      {
          'candidates': [{
              'content': {'role': 'model', 'parts': [{'text': '完毕'}]},
              'finishReason': 'STOP',
          }]
      },
  ]
  sse_bytes = b''.join(
      b'data: '
      + json.dumps(e, ensure_ascii=False).encode('utf-8')
      + b'\r\n\r\n'
      for e in events
  )
  assert sse_bytes[511:514] == '内'.encode('utf-8')
  resp = _build_requests_response(
      200, sse_bytes, content_type='text/event-stream'
  )
  assert resp.encoding == 'ISO-8859-1'
  client = _client_with_authorized_session(resp)

  with patch.object(
      client._api_client, '_use_google_auth_sync', return_value=True
  ):
    chunks = list(
        client.models.generate_content_stream(
            model='gemini-2.5-flash', contents='hi'
        )
    )

  assert [c.text for c in chunks] == [first_text, '完毕']


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_stream_preserves_unicode_line_separators_and_blank_data_lines():
  """The aiohttp branch preserves trailing U+2028 and empty data: lines."""
  api_client.has_aiohttp = True
  pieces = [
      b'data: {"t": "a\xe2\x80\xa8\n',
      b'data: b"}\n\n',
      b'data: {\n',
      b'data: \n',
      b'data: "a": 1}\n\n',
  ]
  mock_resp = MockAIOHTTPResponseFromReader(_ChunkedContent(pieces))
  resp = api_client.HttpResponse(headers={}, response_stream=mock_resp)

  results = [line async for line in resp._aiter_response_stream()]

  assert results == ['{"t": "a\u2028\nb"}', '{\n\n"a": 1}']
  assert json.loads(results[1]) == {'a': 1}
  mock_resp.release.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_stream_cr_only_terminators():
  """A bare CR ends an SSE line in the aiohttp branch."""
  api_client.has_aiohttp = True
  mock_resp = MockAIOHTTPResponseFromReader(
      _aiohttp_stream_reader(b'data: {"a": 1}\r\rdata: {"b": 2}\r\r')
  )
  resp = api_client.HttpResponse(headers={}, response_stream=mock_resp)

  results = [line async for line in resp._aiter_response_stream()]

  assert results == ['{"a": 1}', '{"b": 2}']
  mock_resp.release.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_stream_invalid_utf8_is_replaced():
  """Invalid UTF-8 bytes in aiohttp streams become U+FFFD instead of raising."""
  api_client.has_aiohttp = True
  mock_resp = MockAIOHTTPResponseFromReader(
      _aiohttp_stream_reader(b'data: {"t": "\xff"}\n\n')
  )
  resp = api_client.HttpResponse(headers={}, response_stream=mock_resp)

  results = [line async for line in resp._aiter_response_stream()]

  assert results == ['{"t": "\ufffd"}']
  mock_resp.release.assert_called_once()


@pytest.mark.asyncio
async def test_async_streamed_chunks_match_async_request_streamed():
  """Parsed async chunk streaming matches async_request_streamed."""
  client = Client(api_key='test-key')
  headers = {'content-type': 'text/event-stream', 'x-test': '1'}
  encoded = [json.dumps(c) for c in test_sync_stream.STREAM_DIFF_CHUNKS]

  async def make_async_http_response(*_args, **_kwargs):
    return api_client.HttpResponse(headers=headers, response_stream=encoded)

  with mock.patch.object(
      client._api_client,
      '_async_request',
      side_effect=make_async_http_response,
  ):
    pub_stream = await client._api_client.async_request_streamed(
        'post', 'p', {}
    )
    via_public = [
        (r.headers, {} if not r.body else json.loads(r.body))
        async for r in pub_stream
    ]
    dir_stream = await api_client._async_request_streamed_chunks(
        client._api_client, 'post', 'p', {}
    )
    via_direct = [item async for item in dir_stream]
  assert via_direct == via_public

  err_segments = [
      encoded[1],
      json.dumps({'error': {'code': 503, 'message': 'boom'}}),
  ]

  async def make_async_err_response(*_args, **_kwargs):
    return api_client.HttpResponse(
        headers=headers, response_stream=err_segments
    )

  with mock.patch.object(
      client._api_client,
      '_async_request',
      side_effect=make_async_err_response,
  ):
    stream = await api_client._async_request_streamed_chunks(
        client._api_client, 'post', 'p', {}
    )
    assert await anext(stream) == (
        headers,
        test_sync_stream.STREAM_DIFF_CHUNKS[1],
    )
    with pytest.raises(errors.ServerError):
      await anext(stream)


@pytest.mark.asyncio
async def test_async_generate_content_stream_skips_chunk_reencoding():
  """Async streaming consumes parsed chunks without SdkHttpResponse wrapping."""
  client = Client(api_key='test-key')
  events = [
      {'candidates': [{'content': {'role': 'model', 'parts': [{'text': t}]}}]}
      for t in ('one', 'two', 'three')
  ]
  encoded = [json.dumps(e) for e in events]

  async def make_async_resp(*_args, **_kwargs):
    return api_client.HttpResponse(
        headers={'content-type': 'text/event-stream'}, response_stream=encoded
    )

  with (
      mock.patch.object(
          client._api_client, '_async_request', side_effect=make_async_resp
      ),
      mock.patch(
          api_client.BaseApiClient.__module__ + '.SdkHttpResponse',
          side_effect=AssertionError('unexpected SdkHttpResponse'),
      ),
  ):
    async_stream = await client.aio.models.generate_content_stream(
        model='gemini-2.5-flash', contents='hi'
    )
    async_chunks = [c async for c in async_stream]
  assert [c.text for c in async_chunks] == ['one', 'two', 'three']


@pytest.mark.asyncio
async def test_async_generate_content_stream_honors_mocks_and_overrides():
  """Patched, subclassed, mocked and fake clients still drive async streams."""
  client = Client(api_key='test-key')
  body = json.dumps({
      'candidates': [{'content': {'role': 'model', 'parts': [{'text': 'ok'}]}}]
  })

  async def fake_async(*_args, **_kwargs):
    async def gen():
      yield types.HttpResponse(headers={'x-mock': '2'}, body=body)
      yield types.HttpResponse(headers=None, body='')

    return gen()

  with mock.patch.object(
      api_client.BaseApiClient, 'async_request_streamed', side_effect=fake_async
  ):
    stream = await client.aio.models.generate_content_stream(
        model='gemini-2.5-flash', contents='hi'
    )
    class_chunks = [c async for c in stream]
  assert [c.text for c in class_chunks] == ['ok', None]
  assert class_chunks[0].sdk_http_response == types.HttpResponse(
      headers={'x-mock': '2'}
  )

  with mock.patch.object(
      client._api_client, 'async_request_streamed', side_effect=fake_async
  ):
    stream = await client.aio.models.generate_content_stream(
        model='gemini-2.5-flash', contents='hi'
    )
    inst_chunks = [c async for c in stream]
  assert [c.text for c in inst_chunks] == ['ok', None]

  wrapped_calls = []

  class SubApiClient(api_client.BaseApiClient):

    async def async_request_streamed(self, *args, **kwargs):
      wrapped_calls.append(args)
      return await super().async_request_streamed(*args, **kwargs)

  sub_client = SubApiClient(api_key='test-key')

  async def make_sub_resp(*_args, **_kwargs):
    return api_client.HttpResponse(
        headers={'x-sub': '2'}, response_stream=[body]
    )

  with mock.patch.object(
      sub_client, '_async_request', side_effect=make_sub_resp
  ):
    sub_stream = await api_client._async_request_streamed_chunks(
        sub_client, 'post', 'p', {}
    )
    sub_chunks = [item async for item in sub_stream]
  assert len(wrapped_calls) == 1
  assert sub_chunks == [({'x-sub': '2'}, json.loads(body))]

  mock_client = mock.MagicMock(spec=api_client.BaseApiClient)
  mock_client.vertexai = False
  mock_client.async_request_streamed.side_effect = fake_async
  mock_stream = await models.AsyncModels(mock_client).generate_content_stream(
      model='gemini-2.5-flash', contents='hi'
  )
  mock_chunks = [c async for c in mock_stream]
  assert [c.text for c in mock_chunks] == ['ok', None]

  class FakeAsyncClient:
    vertexai = False

    async def async_request_streamed(self, *args, **kwargs):
      return await fake_async(*args, **kwargs)

    def _verify_response(self, unused_response):
      pass

  fake_stream = await models.AsyncModels(
      FakeAsyncClient()
  ).generate_content_stream(model='gemini-2.5-flash', contents='hi')
  fake_chunks = [c async for c in fake_stream]
  assert [c.text for c in fake_chunks] == ['ok', None]


def _sse_chunk(
    text: str,
    token: Optional[str] = None,
    finish: Optional[str] = None,
) -> bytes:
  """Encodes one GenerateContentResponse SSE event."""
  candidate: dict[str, Any] = {
      'index': 0,
      'content': {'role': 'model', 'parts': [{'text': text}]},
  }
  if token is not None:
    candidate['continuationToken'] = base64.b64encode(token.encode()).decode()
  if finish is not None:
    candidate['finishReason'] = finish
  return f'data: {json.dumps({"candidates": [candidate]})}\n\n'.encode('utf-8')


class _StreamingAIOHTTPResponse(MockAIOHTTPResponseFromReader):
  """Mock streaming aiohttp response with 200 SSE headers."""

  def __init__(self, content):
    super().__init__(content)
    self.status = 200

  @property
  def headers(self):
    return {'content-type': 'text/event-stream'}


@pytest.mark.asyncio
async def test_async_httpx_body_read_failure_closes_response_without_retry():
  """Async httpx ReadError during body read closes response without HTTP retry."""

  class _FailingStream(httpx.AsyncByteStream):
    """AsyncByteStream that yields chunks then raises an error."""

    def __init__(self, chunks: List[bytes], error: Optional[Exception] = None):
      self._chunks = chunks
      self._error = error
      self.close_count = 0

    async def __aiter__(self):
      for chunk in self._chunks:
        yield chunk
      if self._error is not None:
        raise self._error

    async def aclose(self) -> None:
      self.close_count += 1

  retry_options = types.HttpRetryOptions(
      attempts=3, initial_delay=0, max_delay=0, jitter=0
  )

  streams: List[_FailingStream] = []
  sent_responses: List[httpx.Response] = []

  async def handle_no_checkpoint(
      unused_request: httpx.Request,
  ) -> httpx.Response:
    stream = _FailingStream(
        [_sse_chunk('one')], httpx.ReadError('socket read failed')
    )
    streams.append(stream)
    resp = httpx.Response(
        200, headers={'content-type': 'text/event-stream'}, stream=stream
    )
    sent_responses.append(resp)
    return resp

  async with httpx.AsyncClient(
      transport=httpx.MockTransport(handle_no_checkpoint)
  ) as async_httpx_client:
    client = Client(
        api_key='test-key',
        http_options=types.HttpOptions(
            httpx_async_client=async_httpx_client,
            retry_options=retry_options,
        ),
    )
    seen: List[Optional[str]] = []
    with mock.patch(
        api_client.BaseApiClient.__module__ + '.SdkHttpResponse',
        side_effect=AssertionError('unexpected SdkHttpResponse'),
    ):
      with pytest.raises(httpx.ReadError):
        stream = await client.aio.models.generate_content_stream(
            model='gemini-2.5-flash', contents='hi'
        )
        async for chunk in stream:
          seen.append(chunk.text)

  assert seen == ['one']
  assert len(sent_responses) == 1
  assert streams[0].close_count == 1
  assert sent_responses[0].is_closed

  ckpt_streams: List[_FailingStream] = []
  ckpt_responses: List[httpx.Response] = []
  request_tokens: List[Optional[str]] = []

  async def handle_checkpoint_resume(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content.decode())
    raw_token = body.get('continuationToken')
    request_tokens.append(
        base64.b64decode(raw_token).decode() if raw_token else None
    )
    if not ckpt_responses:
      stream = _FailingStream(
          [_sse_chunk('one', token='t1')],
          httpx.ReadError('socket read failed'),
      )
    else:
      assert ckpt_streams[0].close_count == 1
      assert ckpt_responses[0].is_closed
      stream = _FailingStream([_sse_chunk('two', finish='STOP')])
    ckpt_streams.append(stream)
    resp = httpx.Response(
        200, headers={'content-type': 'text/event-stream'}, stream=stream
    )
    ckpt_responses.append(resp)
    return resp

  async with httpx.AsyncClient(
      transport=httpx.MockTransport(handle_checkpoint_resume)
  ) as async_httpx_client:
    client = Client(
        api_key='test-key',
        http_options=types.HttpOptions(
            httpx_async_client=async_httpx_client,
            retry_options=retry_options,
        ),
    )
    with mock.patch(
        api_client.BaseApiClient.__module__ + '.SdkHttpResponse',
        side_effect=AssertionError('unexpected SdkHttpResponse'),
    ):
      stream = await client.aio.models.generate_content_stream(
          model='gemini-2.5-flash', contents='hi'
      )
      chunks = [c.text async for c in stream]

  assert chunks == ['one', 'two']
  assert request_tokens == [None, 't1']
  assert [s.close_count for s in ckpt_streams] == [1, 1]
  assert all(r.is_closed for r in ckpt_responses)


@pytest.mark.asyncio
async def test_async_httpx_cancellation_during_read_closes_response_without_new_request():
  """Cancelling a pending async httpx read closes response without new request."""
  read_started = asyncio.Event()
  never = asyncio.Event()

  class _BlockingStream(httpx.AsyncByteStream):
    """AsyncByteStream that blocks on a second read after a checkpoint."""

    def __init__(self):
      self.close_count = 0

    async def __aiter__(self):
      yield _sse_chunk('one', token='t1')
      read_started.set()
      await never.wait()

    async def aclose(self) -> None:
      self.close_count += 1

  streams: List[_BlockingStream] = []
  sent_responses: List[httpx.Response] = []

  async def handle(unused_request: httpx.Request) -> httpx.Response:
    stream = _BlockingStream()
    streams.append(stream)
    resp = httpx.Response(
        200, headers={'content-type': 'text/event-stream'}, stream=stream
    )
    sent_responses.append(resp)
    return resp

  async with httpx.AsyncClient(
      transport=httpx.MockTransport(handle)
  ) as async_httpx_client:
    client = Client(
        api_key='test-key',
        http_options=types.HttpOptions(
            httpx_async_client=async_httpx_client,
            retry_options=types.HttpRetryOptions(
                attempts=3, initial_delay=0, max_delay=0, jitter=0
            ),
        ),
    )
    seen: List[Optional[str]] = []

    async def consume():
      with mock.patch(
          api_client.BaseApiClient.__module__ + '.SdkHttpResponse',
          side_effect=AssertionError('unexpected SdkHttpResponse'),
      ):
        stream = await client.aio.models.generate_content_stream(
            model='gemini-2.5-flash', contents='hi'
        )
        async for chunk in stream:
          seen.append(chunk.text)

    task = asyncio.create_task(consume())
    started = asyncio.create_task(read_started.wait())
    await asyncio.wait({task, started}, return_when=asyncio.FIRST_COMPLETED)
    started.cancel()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
      await task

  assert seen == ['one']
  assert len(sent_responses) == 1
  assert streams[0].close_count == 1
  assert sent_responses[0].is_closed


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_body_read_failure_releases_response_without_retry(
    monkeypatch,
):
  """aiohttp ClientPayloadError during body read releases without HTTP retry."""

  class _FailingContent:
    """Fake aiohttp content that yields chunks then raises an error."""

    def __init__(self, chunks: List[bytes], error: Optional[Exception] = None):
      self._chunks = chunks
      self._error = error

    async def iter_any(self):
      for chunk in self._chunks:
        yield chunk
      if self._error is not None:
        raise self._error

  public_api_client = sys.modules[api_client.BaseApiClient.__module__]
  monkeypatch.setattr(public_api_client, 'has_aiohttp', True)
  retry_options = types.HttpRetryOptions(
      attempts=3, initial_delay=0, max_delay=0, jitter=0
  )

  resp1 = _StreamingAIOHTTPResponse(
      _FailingContent(
          [_sse_chunk('one')],
          aiohttp.ClientPayloadError('payload truncated'),
      )
  )
  mock_session = MagicMock()
  mock_session.request = AsyncMock(return_value=resp1)
  client = Client(
      api_key='test-key',
      http_options=types.HttpOptions(retry_options=retry_options),
  )
  seen: List[Optional[str]] = []
  with (
      mock.patch.object(
          client._api_client,
          '_get_aiohttp_session',
          AsyncMock(return_value=mock_session),
      ),
      mock.patch(
          api_client.BaseApiClient.__module__ + '.SdkHttpResponse',
          side_effect=AssertionError('unexpected SdkHttpResponse'),
      ),
  ):
    with pytest.raises(aiohttp.ClientPayloadError):
      stream = await client.aio.models.generate_content_stream(
          model='gemini-2.5-flash', contents='hi'
      )
      async for chunk in stream:
        seen.append(chunk.text)

  assert seen == ['one']
  assert mock_session.request.await_count == 1
  resp1.release.assert_called_once()

  ckpt_resp1 = _StreamingAIOHTTPResponse(
      _FailingContent(
          [_sse_chunk('one', token='t1')],
          aiohttp.ClientPayloadError('payload truncated'),
      )
  )
  ckpt_resp2 = _StreamingAIOHTTPResponse(
      _FailingContent([_sse_chunk('two', finish='STOP')])
  )
  request_tokens: List[Optional[str]] = []

  async def handle_resume(**kwargs):
    body = json.loads(kwargs['data'].decode())
    raw_token = body.get('continuationToken')
    request_tokens.append(
        base64.b64decode(raw_token).decode() if raw_token else None
    )
    if len(request_tokens) == 1:
      return ckpt_resp1
    ckpt_resp1.release.assert_called_once()
    return ckpt_resp2

  mock_session = MagicMock()
  mock_session.request = AsyncMock(side_effect=handle_resume)
  client = Client(
      api_key='test-key',
      http_options=types.HttpOptions(retry_options=retry_options),
  )
  with (
      mock.patch.object(
          client._api_client,
          '_get_aiohttp_session',
          AsyncMock(return_value=mock_session),
      ),
      mock.patch(
          api_client.BaseApiClient.__module__ + '.SdkHttpResponse',
          side_effect=AssertionError('unexpected SdkHttpResponse'),
      ),
  ):
    stream = await client.aio.models.generate_content_stream(
        model='gemini-2.5-flash', contents='hi'
    )
    chunks = [c.text async for c in stream]

  assert chunks == ['one', 'two']
  assert request_tokens == [None, 't1']
  ckpt_resp1.release.assert_called_once()
  ckpt_resp2.release.assert_called_once()


@requires_aiohttp
@pytest.mark.asyncio
async def test_aiohttp_cancellation_during_read_releases_response_without_new_request(
    monkeypatch,
):
  """Cancelling a pending aiohttp read releases response without new request."""
  read_started = asyncio.Event()
  never = asyncio.Event()

  class _BlockingContent:
    """Fake aiohttp content that blocks on a second read after a checkpoint."""

    async def iter_any(self):
      yield _sse_chunk('one', token='t1')
      read_started.set()
      await never.wait()

  public_api_client = sys.modules[api_client.BaseApiClient.__module__]
  monkeypatch.setattr(public_api_client, 'has_aiohttp', True)
  resp = _StreamingAIOHTTPResponse(_BlockingContent())
  mock_session = MagicMock()
  mock_session.request = AsyncMock(return_value=resp)
  client = Client(
      api_key='test-key',
      http_options=types.HttpOptions(
          retry_options=types.HttpRetryOptions(
              attempts=3, initial_delay=0, max_delay=0, jitter=0
          )
      ),
  )
  seen: List[Optional[str]] = []

  async def consume():
    with (
        mock.patch.object(
            client._api_client,
            '_get_aiohttp_session',
            AsyncMock(return_value=mock_session),
        ),
        mock.patch(
            api_client.BaseApiClient.__module__ + '.SdkHttpResponse',
            side_effect=AssertionError('unexpected SdkHttpResponse'),
        ),
    ):
      stream = await client.aio.models.generate_content_stream(
          model='gemini-2.5-flash', contents='hi'
      )
      async for chunk in stream:
        seen.append(chunk.text)

  task = asyncio.create_task(consume())
  started = asyncio.create_task(read_started.wait())
  await asyncio.wait({task, started}, return_when=asyncio.FIRST_COMPLETED)
  started.cancel()
  task.cancel()
  with pytest.raises(asyncio.CancelledError):
    await task

  assert seen == ['one']
  assert mock_session.request.await_count == 1
  resp.release.assert_called_once()


# pylint: enable=protected-access
