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

"""Unit tests for FileSearchStores.download_media path validation."""

from unittest import mock
import pytest

from ... import Client

_CONTENT = b'hello media'

_VALID_MEDIA_IDS = [
    (
        'fileSearchStores/store-1/media/blob-1',
        'fileSearchStores/store-1/media/blob-1?alt=media',
    ),
    (
        '/fileSearchStores/store-1/media/blob-1',
        'fileSearchStores/store-1/media/blob-1?alt=media',
    ),
    (
        'fileSearchStores/store-1/media/genai-api/blobref/abc_123:456.png',
        'fileSearchStores/store-1/media/genai-api/blobref/abc_123:456.png?alt=media',
    ),
    (
        'fileSearchStores/store-1/media/blob..v1.png',
        'fileSearchStores/store-1/media/blob..v1.png?alt=media',
    ),
    (
        'https://example.com/fileSearchStores/store-1/media/blob-1',
        'fileSearchStores/store-1/media/blob-1?alt=media',
    ),
    (
        'https://example.com/foo/media/bar?token=ignored',
        'foo/media/bar?alt=media',
    ),
]

_INVALID_MEDIA_IDS = [
    'https://example.com/foo/media/../../../../v1beta/models',
    'fileSearchStores/store-1/media/../../../v1beta/models',
    'https://example.com/foo/media/%2e%2e/%2e%2e/v1beta/models',
    'https://example.com/foo/media/%2E%2E/%2E%2E/v1beta/models',
    'fileSearchStores/store-1/media/.%2e/models',
    'fileSearchStores/store-1/media/..%2f..%2fv1beta/models',
    'fileSearchStores/store-1/media/%252e%252e/%252e%252e/models',
    'fileSearchStores/store-1/media/..%5c..%5cmodels',
    'fileSearchStores/store-1/media/..\\..\\models',
    'fileSearchStores/store-1/media/./blob',
    'fileSearchStores/store-1/media/..',
    'fileSearchStores/store-1/media/.',
    'fileSearchStores/store-1/media/..;jsessionid=1/models',
    'fileSearchStores/store-1/media//blob',
    'https://example.com//foo/media/bar',
    'fileSearchStores/store-1/media/',
    'fileSearchStores/store-1/media',
    'https://example.com/v1beta/models?x=/media/blob',
    'fileSearchStores/store-1/media/blob%3Fextra=1',
    'fileSearchStores/store-1/media/blob%23frag',
    'file:///foo/media/bar',
    '//evil.com/foo/media/bar',
    '',
]


@pytest.mark.parametrize('media_id,expected_path', _VALID_MEDIA_IDS)
def test_download_media_valid(media_id: str, expected_path: str) -> None:
  client = Client(api_key='fake-api-key')
  with mock.patch.object(
      client._api_client, 'download_file', return_value=_CONTENT
  ) as mock_download:
    result = client.file_search_stores.download_media(media_id=media_id)
    assert result == _CONTENT
    mock_download.assert_called_once_with(expected_path, http_options=None)


@pytest.mark.parametrize('media_id', _INVALID_MEDIA_IDS)
def test_download_media_invalid_rejected(media_id: str) -> None:
  client = Client(api_key='fake-api-key')
  with mock.patch.object(
      client._api_client, 'download_file', return_value=_CONTENT
  ) as mock_download:
    with pytest.raises(ValueError):
      client.file_search_stores.download_media(media_id=media_id)
    mock_download.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize('media_id,expected_path', _VALID_MEDIA_IDS)
async def test_async_download_media_valid(
    media_id: str, expected_path: str
) -> None:
  client = Client(api_key='fake-api-key')
  with mock.patch.object(
      client._api_client,
      'async_download_file',
      new=mock.AsyncMock(return_value=_CONTENT),
  ) as mock_download:
    result = await client.aio.file_search_stores.download_media(
        media_id=media_id
    )
    assert result == _CONTENT
    mock_download.assert_awaited_once_with(expected_path, http_options=None)


@pytest.mark.asyncio
@pytest.mark.parametrize('media_id', _INVALID_MEDIA_IDS)
async def test_async_download_media_invalid_rejected(media_id: str) -> None:
  client = Client(api_key='fake-api-key')
  with mock.patch.object(
      client._api_client,
      'async_download_file',
      new=mock.AsyncMock(return_value=_CONTENT),
  ) as mock_download:
    with pytest.raises(ValueError):
      await client.aio.file_search_stores.download_media(media_id=media_id)
    mock_download.assert_not_awaited()
