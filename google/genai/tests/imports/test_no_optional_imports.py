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

import asyncio
import contextlib
import os
import sys
import pytest

IS_NOT_GITHUB_ACTIONS = os.getenv('GITHUB_ACTIONS') != 'true'


@pytest.mark.skipif(IS_NOT_GITHUB_ACTIONS,
                    reason='This test is only run on GitHub Actions.')
def test_library_can_be_imported_without_optional_dependencies():
  """Tests that the library works without optional dependencies (including httpx)."""
  with pytest.raises(ImportError):
    import httpx  # pylint: disable=g-import-not-at-top,unused-import
  assert 'httpx' not in sys.modules

  from google import genai
  from google.genai import errors
  from google.genai import interactions
  from google.genai import types
  import httpx2

  assert interactions is not None

  def handler(request: httpx2.Request) -> httpx2.Response:
    path = request.url.path
    if path.endswith(':streamGenerateContent'):
      return httpx2.Response(
          status_code=200,
          content=(
              b'data: {"candidates": [{"content": {"parts": [{"text": "Hello "}], "role": "model"}}]}\n\n'
              b'data: {"candidates": [{"content": {"parts": [{"text": "world"}], "role": "model"}}]}\n\n'
          ),
          headers={'content-type': 'text/event-stream'},
      )
    if path.endswith('/models/bad-model:generateContent'):
      return httpx2.Response(
          status_code=400,
          json={'error': {'code': 400, 'message': 'Bad request', 'status': 'INVALID_ARGUMENT'}},
      )
    if '/interactions/' in path:
      return httpx2.Response(
          status_code=200,
          headers={'content-type': 'application/json'},
          content=b'{"id": "test-id", "status": "completed"}',
      )
    return httpx2.Response(
        status_code=200,
        json={
            'candidates': [{
                'content': {'parts': [{'text': 'ok'}], 'role': 'model'},
                'finishReason': 'STOP',
            }]
        },
    )

  transport = httpx2.MockTransport(handler)
  client = genai.Client(
      api_key='test-api-key',
      http_options=types.HttpOptions(
          client_args={'transport': transport},
          async_client_args={'transport': transport},
      ),
  )
  assert isinstance(client._api_client._httpx_client, httpx2.Client)
  assert isinstance(client._api_client._async_httpx_client, httpx2.AsyncClient)

  # Sync generate_content, streaming, error handling, and interactions.
  resp = client.models.generate_content(model='gemini-2.5-flash', contents='hi')
  assert resp.text == 'ok'

  chunks = list(
      client.models.generate_content_stream(
          model='gemini-2.5-flash', contents='hi'
      )
  )
  assert ''.join(c.text for c in chunks) == 'Hello world'

  with pytest.raises(errors.ClientError):
    client.models.generate_content(model='bad-model', contents='hi')

  interaction = client.interactions.get(id='test-id')
  assert interaction.status == 'completed'

  # Async generate_content, streaming, error handling, and interactions.
  async def _run_async() -> None:
    async_resp = await client.aio.models.generate_content(
        model='gemini-2.5-flash', contents='hi'
    )
    assert async_resp.text == 'ok'

    async_chunks = [
        c
        async for c in await client.aio.models.generate_content_stream(
            model='gemini-2.5-flash', contents='hi'
        )
    ]
    assert ''.join(c.text for c in async_chunks) == 'Hello world'

    with pytest.raises(errors.ClientError):
      await client.aio.models.generate_content(model='bad-model', contents='hi')

    async_interaction = await client.aio.interactions.get(id='test-id')
    assert async_interaction.status == 'completed'

  asyncio.run(_run_async())
  assert 'httpx' not in sys.modules


def _resolve_sdk_package_name() -> str:
  import importlib.util  # pylint: disable=g-import-not-at-top

  if __package__ and __package__.count('.') >= 2:
    return __package__.rsplit('.', 2)[0]
  if 'genai' in sys.modules or importlib.util.find_spec('genai') is not None:
    return 'genai'
  return 'google.genai'


@contextlib.contextmanager
def _fresh_genai_package():
  """Pops SDK modules and yields (pkg_name, freshly imported genai)."""
  import importlib  # pylint: disable=g-import-not-at-top

  pkg_name = _resolve_sdk_package_name()
  tests_prefix = f'{pkg_name}.tests'

  def _is_sdk_module(name: str) -> bool:
    return name == pkg_name or (
        name.startswith(f'{pkg_name}.')
        and name != tests_prefix
        and not name.startswith(f'{tests_prefix}.')
    )

  saved = {
      k: sys.modules.pop(k) for k in list(sys.modules) if _is_sdk_module(k)
  }
  parent_name, _, leaf_name = pkg_name.rpartition('.')
  parent_pkg = sys.modules.get(parent_name) if parent_name else None
  had_parent_attr = parent_pkg is not None and leaf_name in parent_pkg.__dict__
  saved_parent_attr = (
      parent_pkg.__dict__[leaf_name] if had_parent_attr else None
  )
  try:
    yield pkg_name, importlib.import_module(pkg_name)
  finally:
    for k in [k for k in list(sys.modules) if _is_sdk_module(k)]:
      sys.modules.pop(k, None)
    sys.modules.update(saved)
    if parent_name:
      current_parent = sys.modules.get(parent_name)
      if current_parent is not None:
        if had_parent_attr:
          setattr(current_parent, leaf_name, saved_parent_attr)
        elif leaf_name in current_parent.__dict__:
          delattr(current_parent, leaf_name)


def test_lazy_package_exports():
  """Verifies genai package defers Client and submodule imports until access."""
  import importlib  # pylint: disable=g-import-not-at-top
  from unittest import mock  # pylint: disable=g-import-not-at-top

  with _fresh_genai_package() as (pkg_name, genai):
    assert f'{pkg_name}.client' not in sys.modules
    assert f'{pkg_name}.types' not in sys.modules
    assert f'{pkg_name}.voices' not in sys.modules

    genai_dir = dir(genai)
    for name in ('Client', 'types', 'interactions', 'voices'):
      assert name in genai_dir
      assert name in genai.__all__
    for name in ('errors', 'models', 'files', 'client'):
      assert name in genai_dir
      assert f'{pkg_name}.{name}' not in sys.modules
    assert 'local_tokenizer' not in genai_dir

    with mock.patch.object(
        importlib, 'import_module', side_effect=AssertionError('patched')
    ):
      assert genai.errors is sys.modules[f'{pkg_name}.errors']
    assert f'{pkg_name}.client' not in sys.modules

    assert genai.types is sys.modules[f'{pkg_name}.types']
    assert f'{pkg_name}.client' not in sys.modules

    assert genai._transformers is sys.modules[f'{pkg_name}._transformers']  # pylint: disable=protected-access
    assert genai.voices is sys.modules[f'{pkg_name}.voices']
    assert genai.Client is sys.modules[f'{pkg_name}.client'].Client
    for attr in (
        'local_tokenizer',
        '_local_tokenizer_loader',
        'tests',
        'docs',
        'packaging',
        '_nonexistent_genai_attr',
        '',
        'a.b',
    ):
      with pytest.raises(AttributeError):
        getattr(genai, attr)
      assert not hasattr(genai, attr)
    assert f'{pkg_name}.local_tokenizer' not in sys.modules


def test_lazy_package_create_autospec():
  """Verifies create_autospec sees lazy exports before attribute access."""
  from unittest import mock  # pylint: disable=g-import-not-at-top

  with _fresh_genai_package() as (pkg_name, genai):
    assert f'{pkg_name}.client' not in sys.modules
    assert f'{pkg_name}.errors' not in sys.modules
    assert 'Client' not in vars(genai)
    assert 'errors' not in vars(genai)

    spec_genai = mock.create_autospec(genai)
    assert hasattr(spec_genai, 'Client')
    assert hasattr(spec_genai, 'errors')
    assert hasattr(spec_genai.errors, 'ClientError')
    assert not hasattr(spec_genai, 'local_tokenizer')
    assert f'{pkg_name}.local_tokenizer' not in sys.modules


def test_ssl_context_skips_certifi_when_ssl_cert_file_set(monkeypatch):
  """Verifies SSL context builders do not call certifi.where() when SSL_CERT_FILE is set."""
  import importlib  # pylint: disable=g-import-not-at-top
  from unittest import mock  # pylint: disable=g-import-not-at-top

  import certifi  # pylint: disable=g-import-not-at-top

  pkg_name = _resolve_sdk_package_name()

  api_client = importlib.import_module(f'{pkg_name}._api_client')
  types = importlib.import_module(f'{pkg_name}.types')

  real_cafile = certifi.where()
  monkeypatch.setenv('SSL_CERT_FILE', real_cafile)
  monkeypatch.delenv('SSL_CERT_DIR', raising=False)
  if api_client.httpx is not None:
    monkeypatch.setenv('GOOGLE_GENAI_HTTP_CLIENT', 'httpx')

  with mock.patch.object(
      api_client.certifi,
      'where',
      side_effect=FileNotFoundError('certifi unavailable'),
  ):
    api_client.BaseApiClient._ensure_httpx_ssl_ctx(types.HttpOptions())  # pylint: disable=protected-access
    if api_client.has_aiohttp:
      api_client.BaseApiClient._ensure_aiohttp_ssl_ctx(types.HttpOptions())  # pylint: disable=protected-access
    api_client.BaseApiClient._ensure_websocket_ssl_ctx(types.HttpOptions())  # pylint: disable=protected-access


def test_lazy_client_does_not_cache_patched_client():
  """Verifies patching client.Client before genai.Client lookup does not leak."""
  import importlib  # pylint: disable=g-import-not-at-top
  from unittest import mock  # pylint: disable=g-import-not-at-top

  with _fresh_genai_package() as (pkg_name, genai):
    client_mod = importlib.import_module(f'{pkg_name}.client')
    real_client = client_mod.Client

    with mock.patch.object(client_mod, 'Client') as mock_client:
      assert genai.Client is mock_client
      assert 'Client' not in vars(genai)

    class FakeClient:
      pass

    with mock.patch.object(client_mod, 'Client', FakeClient):
      assert genai.Client is FakeClient
      assert 'Client' not in vars(genai)

    assert genai.Client is real_client
    assert vars(genai)['Client'] is real_client
