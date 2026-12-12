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

"""Tests for synchronous streaming responses."""

import io
import json
from unittest import mock

import pytest
import requests

from ... import _api_client as api_client
from ... import Client
from ... import errors
from ... import models
from ... import types

STREAM_DIFF_CHUNKS = [
    {},
    {
        'candidates': [{
            'content': {
                'role': 'model',
                'parts': [
                    {'text': 'hi', 'thoughtSignature': 'AQID'},
                    {
                        'functionCall': {
                            'name': 'fn',
                            'args': {'n': 2**62, 'empty': None, 'm': {'a': 1}},
                        }
                    },
                ],
            },
            'index': 0,
            'unknownCand': True,
        }],
        'usageMetadata': {'promptTokenCount': -(2**62)},
    },
    {'candidates': [], 'error': {'code': 500, 'message': 'not first key'}},
    ['error'],
]


def test_requests_sse_stream_without_charset_decodes_as_utf8() -> None:
  expected = 'café'
  payload = json.dumps({'text': expected}, ensure_ascii=False).encode('utf-8')

  resp = requests.Response()
  resp.status_code = 200
  resp.headers['Content-Type'] = 'text/event-stream'
  # Matches what requests.adapters.HTTPAdapter.build_response() sets -> 'ISO-8859-1'
  resp.encoding = requests.utils.get_encoding_from_headers(resp.headers)
  resp.raw = io.BytesIO(b'data: ' + payload + b'\n\n')

  chunk = next(api_client.HttpResponse(resp.headers, resp).segments())
  assert chunk['text'] == expected, (
      f"Expected {expected!r}, got {chunk['text']!r}"
  )


def test_requests_stream_with_none_encoding_decodes_as_utf8() -> None:
  expected = 'café'
  payload = json.dumps({'text': expected}, ensure_ascii=False).encode('utf-8')

  resp = requests.Response()
  resp.status_code = 200
  resp.encoding = None
  resp.raw = io.BytesIO(b'data: ' + payload + b'\n\n')

  chunk = next(api_client.HttpResponse(resp.headers, resp).segments())
  assert chunk['text'] == expected


def test_requests_sse_stream_multibyte_utf8_across_chunk_boundary() -> None:
  # Place a 4-byte UTF-8 sequence ("🎉") across requests' 512-byte chunk size.
  prefix = 'a' * (requests.models.ITER_CHUNK_SIZE - len('data: {"text": "') - 1)
  expected = prefix + '🎉'
  payload = json.dumps({'text': expected}, ensure_ascii=False).encode('utf-8')

  resp = requests.Response()
  resp.status_code = 200
  resp.headers['Content-Type'] = 'text/event-stream'
  resp.encoding = requests.utils.get_encoding_from_headers(resp.headers)
  resp.raw = io.BytesIO(b'data: ' + payload + b'\n\n')

  chunk = next(api_client.HttpResponse(resp.headers, resp).segments())
  assert chunk['text'] == expected


# pylint: disable=protected-access
def test_sync_streamed_chunks_match_request_streamed():
  """Parsed sync chunk streaming matches request_streamed."""
  client = Client(api_key='test-key')
  headers = {'content-type': 'text/event-stream', 'x-test': '1'}
  encoded = [json.dumps(c) for c in STREAM_DIFF_CHUNKS]

  def make_http_response(*_args, **_kwargs):
    return api_client.HttpResponse(headers=headers, response_stream=encoded)

  with mock.patch.object(
      client._api_client, '_request', side_effect=make_http_response
  ):
    via_public = [
        (r.headers, {} if not r.body else json.loads(r.body))
        for r in client._api_client.request_streamed('post', 'p', {})
    ]
    via_direct = list(
        api_client._request_streamed_chunks(client._api_client, 'post', 'p', {})
    )
  assert via_direct == via_public

  err_segments = [
      encoded[1],
      json.dumps({'error': {'code': 503, 'message': 'boom'}}),
  ]

  def make_err_response(*_args, **_kwargs):
    return api_client.HttpResponse(
        headers=headers, response_stream=err_segments
    )

  with mock.patch.object(
      client._api_client, '_request', side_effect=make_err_response
  ):
    stream = api_client._request_streamed_chunks(
        client._api_client, 'post', 'p', {}
    )
    assert next(stream) == (headers, STREAM_DIFF_CHUNKS[1])
    with pytest.raises(errors.ServerError):
      next(stream)


def test_sync_generate_content_stream_skips_chunk_reencoding():
  """Sync streaming consumes parsed chunks without SdkHttpResponse wrapping."""
  client = Client(api_key='test-key')
  events = [
      {'candidates': [{'content': {'role': 'model', 'parts': [{'text': t}]}}]}
      for t in ('one', 'two', 'three')
  ]
  encoded = [json.dumps(e) for e in events]

  def make_resp(*_args, **_kwargs):
    return api_client.HttpResponse(
        headers={'content-type': 'text/event-stream'}, response_stream=encoded
    )

  with (
      mock.patch.object(client._api_client, '_request', side_effect=make_resp),
      mock.patch(
          api_client.BaseApiClient.__module__ + '.SdkHttpResponse',
          side_effect=AssertionError('unexpected SdkHttpResponse'),
      ),
  ):
    sync_chunks = list(
        client.models.generate_content_stream(
            model='gemini-2.5-flash', contents='hi'
        )
    )
  assert [c.text for c in sync_chunks] == ['one', 'two', 'three']


def test_sync_generate_content_stream_honors_mocks_and_overrides():
  """Patched, subclassed, mocked and fake clients still drive sync streams."""
  client = Client(api_key='test-key')
  body = json.dumps({
      'candidates': [{'content': {'role': 'model', 'parts': [{'text': 'ok'}]}}]
  })

  def fake_sync(*_args, **_kwargs):
    yield types.HttpResponse(headers={'x-mock': '1'}, body=body)
    yield types.HttpResponse(headers=None, body='')

  with mock.patch.object(
      api_client.BaseApiClient, 'request_streamed', side_effect=fake_sync
  ):
    chunks = list(
        client.models.generate_content_stream(
            model='gemini-2.5-flash', contents='hi'
        )
    )
  assert [c.text for c in chunks] == ['ok', None]
  assert chunks[0].sdk_http_response == types.HttpResponse(
      headers={'x-mock': '1'}
  )
  assert chunks[1].sdk_http_response == types.HttpResponse(headers=None)

  with mock.patch.object(
      client._api_client, 'request_streamed', side_effect=fake_sync
  ):
    inst_chunks = list(
        client.models.generate_content_stream(
            model='gemini-2.5-flash', contents='hi'
        )
    )
  assert [c.text for c in inst_chunks] == ['ok', None]

  wrapped_calls = []

  class SubApiClient(api_client.BaseApiClient):

    def request_streamed(self, *args, **kwargs):
      wrapped_calls.append(args)
      return super().request_streamed(*args, **kwargs)

  sub_client = SubApiClient(api_key='test-key')
  with mock.patch.object(
      sub_client,
      '_request',
      return_value=api_client.HttpResponse(
          headers={'x-sub': '1'}, response_stream=[body]
      ),
  ):
    sub_chunks = list(
        api_client._request_streamed_chunks(sub_client, 'post', 'p', {})
    )
  assert len(wrapped_calls) == 1
  assert sub_chunks == [({'x-sub': '1'}, json.loads(body))]

  mock_client = mock.MagicMock(spec=api_client.BaseApiClient)
  mock_client.vertexai = False
  mock_client.request_streamed.return_value = fake_sync()
  mock_chunks = list(
      models.Models(mock_client).generate_content_stream(
          model='gemini-2.5-flash', contents='hi'
      )
  )
  assert [c.text for c in mock_chunks] == ['ok', None]

  class FakeSyncClient:
    vertexai = False

    def request_streamed(self, *args, **kwargs):
      return fake_sync(*args, **kwargs)

    def _verify_response(self, unused_response):
      pass

  fake_chunks = list(
      models.Models(FakeSyncClient()).generate_content_stream(
          model='gemini-2.5-flash', contents='hi'
      )
  )
  assert [c.text for c in fake_chunks] == ['ok', None]


# pylint: enable=protected-access
