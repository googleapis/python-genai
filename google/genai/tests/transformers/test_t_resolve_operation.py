# Copyright 2025 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the 'License');
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an '"AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#


from unittest import mock

import pytest

from google.genai import _transformers as t


class _FakeClient:
  """Returns canned operation dicts and counts polls."""

  def __init__(self, responses):
    self._responses = list(responses)
    self.calls = 0

  def request(self, http_method, path, request_dict):
    self.calls += 1
    if self._responses:
      return self._responses.pop(0)
    return {'done': False, 'name': path}


def test_t_resolve_operation_times_out(monkeypatch):
  # Regression test for #3611: elapsed time must accumulate the slept
  # delay, otherwise the polling timeout can never fire.
  monkeypatch.setattr(t, 'LRO_POLLING_TIMEOUT_SECONDS', 3.0)
  client = _FakeClient([])
  with mock.patch.object(t.time, 'sleep', lambda seconds: None):
    with pytest.raises(RuntimeError, match='timed out'):
      t.t_resolve_operation(
          client, {'name': 'models/x/operations/op1', 'done': False}
      )
  # Delays 1.0 + 1.5 + 2.25 exceed the 3.0s budget on the fourth check.
  assert client.calls == 3


def test_t_resolve_operation_returns_response_when_done():
  client = _FakeClient([{'done': True, 'response': {'ok': True}}])
  with mock.patch.object(t.time, 'sleep', lambda seconds: None):
    result = t.t_resolve_operation(
        client, {'name': 'models/x/operations/op1', 'done': False}
    )
  assert result == {'ok': True}


def test_t_resolve_operation_raises_on_error():
  client = _FakeClient([{'done': True, 'error': {'message': 'boom'}}])
  with mock.patch.object(t.time, 'sleep', lambda seconds: None):
    with pytest.raises(RuntimeError, match='failed'):
      t.t_resolve_operation(
          client, {'name': 'models/x/operations/op1', 'done': False}
      )
