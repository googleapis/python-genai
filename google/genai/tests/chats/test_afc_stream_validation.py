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

"""Tests for AFC-incompatible config validation in Chat streaming."""

from unittest import mock

import pytest

from ... import Client
from ... import types


def _sample_tool(x: int) -> int:
  return x + 1


def _fake_response(text: str = 'ok') -> types.GenerateContentResponse:
  return types.GenerateContentResponse(
      candidates=[
          types.Candidate(
              content=types.Content(
                  role='model',
                  parts=[types.Part(text=text)],
              )
          )
      ]
  )


def test_sync_chat_send_message_stream_rejects_afc_with_stream_fc_args():
  client = Client(api_key='test-key')
  chat = client.chats.create(
      model='gemini-2.5-flash',
      config=types.GenerateContentConfig(
          tools=[_sample_tool],
          tool_config=types.ToolConfig(
              function_calling_config=types.FunctionCallingConfig(
                  stream_function_call_arguments=True,
              )
          ),
      ),
  )

  with mock.patch.object(
      client._api_client, 'request_streamed'
  ) as mock_req, pytest.raises(
      ValueError, match='stream_function_call_arguments'
  ):
    list(chat.send_message_stream('hi'))

  mock_req.assert_not_called()


def test_sync_chat_send_message_stream_allows_when_afc_disabled_per_message():
  client = Client(api_key='test-key')
  chat = client.chats.create(
      model='gemini-2.5-flash',
      config=types.GenerateContentConfig(
          tools=[_sample_tool],
          tool_config=types.ToolConfig(
              function_calling_config=types.FunctionCallingConfig(
                  stream_function_call_arguments=True,
              )
          ),
      ),
  )

  with mock.patch.object(
      chat._modules,
      'generate_content_stream',
      return_value=iter([_fake_response('done')]),
  ):
    chunks = list(
        chat.send_message_stream(
            'hi',
            config=types.GenerateContentConfig(
                automatic_function_calling=types.AutomaticFunctionCallingConfig(
                    maximum_remote_calls=0,
                )
            ),
        )
    )

  assert len(chunks) == 1
  assert chunks[0].text == 'done'


def test_sync_chat_send_message_stream_allows_when_stream_fc_args_disabled_per_message():
  client = Client(api_key='test-key')
  chat = client.chats.create(
      model='gemini-2.5-flash',
      config=types.GenerateContentConfig(
          tools=[_sample_tool],
          tool_config=types.ToolConfig(
              function_calling_config=types.FunctionCallingConfig(
                  stream_function_call_arguments=True,
              )
          ),
      ),
  )

  with mock.patch.object(
      chat._modules,
      'generate_content_stream',
      return_value=iter([_fake_response('ok')]),
  ):
    chunks = list(
        chat.send_message_stream(
            'hi',
            config=types.GenerateContentConfig(
                tool_config=types.ToolConfig(
                    function_calling_config=types.FunctionCallingConfig(
                        stream_function_call_arguments=False,
                    )
                )
            ),
        )
    )

  assert len(chunks) == 1
  assert chunks[0].text == 'ok'


@pytest.mark.asyncio
async def test_async_chat_send_message_stream_rejects_afc_with_stream_fc_args():
  client = Client(api_key='test-key')
  chat = client.aio.chats.create(
      model='gemini-2.5-flash',
      config=types.GenerateContentConfig(
          tools=[_sample_tool],
          tool_config=types.ToolConfig(
              function_calling_config=types.FunctionCallingConfig(
                  stream_function_call_arguments=True,
              )
          ),
      ),
  )

  with mock.patch.object(
      client._api_client, 'async_request_streamed'
  ) as mock_req, pytest.raises(
      ValueError, match='stream_function_call_arguments'
  ):
    stream = await chat.send_message_stream('hi')
    async for _ in stream:
      pass

  mock_req.assert_not_called()


@pytest.mark.asyncio
async def test_async_chat_send_message_stream_allows_when_afc_disabled_per_message():
  client = Client(api_key='test-key')
  chat = client.aio.chats.create(
      model='gemini-2.5-flash',
      config=types.GenerateContentConfig(
          tools=[_sample_tool],
          tool_config=types.ToolConfig(
              function_calling_config=types.FunctionCallingConfig(
                  stream_function_call_arguments=True,
              )
          ),
      ),
  )

  async def _fake_stream(*args, **kwargs):
    async def _gen():
      yield _fake_response('async-ok')

    return _gen()

  with mock.patch.object(
      chat._modules,
      'generate_content_stream',
      side_effect=_fake_stream,
  ):
    stream = await chat.send_message_stream(
        'hi',
        config=types.GenerateContentConfig(
            automatic_function_calling=types.AutomaticFunctionCallingConfig(
                maximum_remote_calls=0,
            )
        ),
    )
    chunks = [c async for c in stream]

  assert len(chunks) == 1
  assert chunks[0].text == 'async-ok'
