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

"""Unit tests for Live API hot-path optimizations and task cleanup."""

import asyncio
import json
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest

from ... import _common
from ... import _live_converters as live_converters
from ... import live
from ... import types


def _make_session(vertexai: bool):
  api_client = MagicMock()
  api_client.vertexai = vertexai
  ws = AsyncMock()
  return live.AsyncSession(api_client=api_client, websocket=ws), ws


@pytest.mark.parametrize('vertexai', [False, True])
def test_send_realtime_input_audio_fast_path_matches_converter(vertexai: bool):
  session, ws = _make_session(vertexai=vertexai)
  blob = types.Blob(data=b'\x00\x01\xff\xfe', mime_type='audio/pcm;rate=16000')

  asyncio.run(session.send_realtime_input(audio=blob))

  ws.send.assert_awaited_once()
  actual = ws.send.call_args.args[0]

  ri = types.LiveSendRealtimeInputParameters.model_validate({'audio': blob})
  if vertexai:
    expected_dict = live_converters._LiveSendRealtimeInputParameters_to_vertex(
        from_object=ri
    )
  else:
    expected_dict = live_converters._LiveSendRealtimeInputParameters_to_mldev(
        from_object=ri
    )
  expected_dict = _common.convert_to_dict(expected_dict)
  expected_dict = _common.encode_unserializable_types(expected_dict)
  expected = json.dumps({'realtime_input': expected_dict})

  assert actual == expected


@pytest.mark.parametrize('mime_type', [None, 'image/png'])
def test_send_realtime_input_audio_invalid_mime_raises(mime_type: str | None):
  session, ws = _make_session(vertexai=False)
  blob = types.Blob(data=b'\x00\x01', mime_type=mime_type)

  with pytest.raises(ValueError, match='Unsupported mime type'):
    asyncio.run(session.send_realtime_input(audio=blob))
  ws.send.assert_not_awaited()


def test_send_realtime_input_audio_with_display_name_uses_full_path():
  session, ws = _make_session(vertexai=False)
  blob = types.Blob(
      data=b'\x00\x01', mime_type='audio/pcm;rate=16000', display_name='mic'
  )

  asyncio.run(session.send_realtime_input(audio=blob))

  ws.send.assert_awaited_once()
  payload = json.loads(ws.send.call_args.args[0])
  assert payload['realtime_input']['audio']['display_name'] == 'mic'


def test_receive_parses_message_without_dummy_model_dump():
  session, ws = _make_session(vertexai=False)
  ws.recv.return_value = json.dumps(
      {'serverContent': {'modelTurn': {'parts': [{'text': 'hello'}]}}}
  )

  msg = asyncio.run(session._receive())

  assert msg.server_content is not None
  assert msg.text == 'hello'
