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

"""Unit tests for AsyncOperations.get response verification."""

from unittest import mock

import pytest

from ... import operations as operations_module


@pytest.mark.parametrize('vertexai', [True, False])
@pytest.mark.asyncio
async def test_async_operations_get_verifies_response(vertexai: bool) -> None:
  api_client = mock.MagicMock()
  api_client.vertexai = vertexai
  async_ops = operations_module.AsyncOperations(api_client)

  expected_operation = mock.MagicMock()
  operation = mock.MagicMock()
  operation.name = 'models/veo-2.0-generate-001/operations/op-123'
  operation.from_api_response.return_value = expected_operation

  fetch_target = (
      '_fetch_predict_videos_operation'
      if vertexai
      else '_get_videos_operation'
  )
  with mock.patch.object(
      async_ops,
      fetch_target,
      new=mock.AsyncMock(return_value={'name': operation.name, 'done': True}),
  ):
    result = await async_ops.get(operation)

  assert result is expected_operation
  operation.from_api_response.assert_called_once_with(
      {'name': operation.name, 'done': True},
      is_vertex_ai=vertexai,
  )
  api_client._verify_response.assert_called_once_with(expected_operation)
