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

"""Tests X-Goog-Upload-File-Name encoding for non-ASCII file names."""

import pathlib
import httpx2 as httpx
import pytest

from ... import Client
from ... import _extra_utils


@pytest.mark.parametrize(
    'filename,expected_header',
    [
        ('resume.pdf', 'resume.pdf'),
        ('my report.pdf', 'my report.pdf'),
        ('résumé.pdf', 'r%C3%A9sum%C3%A9.pdf'),
        ('报告.pdf', '%E6%8A%A5%E5%91%8A.pdf'),
    ],
)
def test_prepare_resumable_upload_encodes_non_ascii_filename(
    tmp_path: pathlib.Path, filename: str, expected_header: str
):
  file_path = tmp_path / filename
  file_path.write_bytes(b'%PDF-1.4 test')

  http_options, _, _ = _extra_utils.prepare_resumable_upload(str(file_path))
  assert http_options.headers is not None
  assert http_options.headers['X-Goog-Upload-File-Name'] == expected_header

  http_options_path, _, _ = _extra_utils.prepare_resumable_upload(file_path)
  assert http_options_path.headers is not None
  assert (
      http_options_path.headers['X-Goog-Upload-File-Name'] == expected_header
  )


def test_files_upload_non_ascii_filename_sync(tmp_path: pathlib.Path):
  seen_headers: list[str] = []

  def handler(req: httpx.Request) -> httpx.Response:
    if req.headers.get('x-goog-upload-command') == 'start':
      seen_headers.append(req.headers.get('x-goog-upload-file-name', ''))
      return httpx.Response(
          200,
          headers={
              'x-goog-upload-url': (
                  'https://generativelanguage.googleapis.com/upload/session/1'
              )
          },
          json={},
      )
    return httpx.Response(
        200,
        headers={'x-goog-upload-status': 'final'},
        json={'file': {'name': 'files/abc', 'mimeType': 'application/pdf'}},
    )

  client = Client(
      api_key='test-key',
      http_options={'client_args': {'transport': httpx.MockTransport(handler)}},
  )

  for name, expected in [
      ('résumé.pdf', 'r%C3%A9sum%C3%A9.pdf'),
      ('报告.pdf', '%E6%8A%A5%E5%91%8A.pdf'),
  ]:
    p = tmp_path / name
    p.write_bytes(b'%PDF-1.4 test')
    uploaded = client.files.upload(file=str(p))
    assert uploaded.name == 'files/abc'
    assert seen_headers[-1] == expected


@pytest.mark.asyncio
async def test_files_upload_non_ascii_filename_async(tmp_path: pathlib.Path):
  seen_headers: list[str] = []

  def handler(req: httpx.Request) -> httpx.Response:
    if req.headers.get('x-goog-upload-command') == 'start':
      seen_headers.append(req.headers.get('x-goog-upload-file-name', ''))
      return httpx.Response(
          200,
          headers={
              'x-goog-upload-url': (
                  'https://generativelanguage.googleapis.com/upload/session/1'
              )
          },
          json={},
      )
    return httpx.Response(
        200,
        headers={'x-goog-upload-status': 'final'},
        json={'file': {'name': 'files/abc', 'mimeType': 'application/pdf'}},
    )

  client = Client(
      api_key='test-key',
      http_options={
          'async_client_args': {'transport': httpx.MockTransport(handler)}
      },
  )

  p = tmp_path / 'résumé.pdf'
  p.write_bytes(b'%PDF-1.4 test')
  uploaded = await client.aio.files.upload(file=str(p))
  assert uploaded.name == 'files/abc'
  assert seen_headers == ['r%C3%A9sum%C3%A9.pdf']
