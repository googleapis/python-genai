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

from collections.abc import Iterator
import contextlib
import importlib.abc
import importlib.machinery
import importlib.util
import sys
from typing import Any
from unittest import mock

import pytest

from ... import _mcp_utils
from ... import types
from ..._api_client import BaseApiClient

try:
  import httpx2
except ImportError:
  httpx2 = None

try:
  from mcp import types as mcp_types
except ImportError as e:
  if sys.version_info < (3, 10):
    raise ImportError(
        'MCP Tool requires Python 3.10 or above. Please upgrade your Python'
        ' version.'
    ) from e
  else:
    raise e


def test_empty_mcp_tools_list():
  """Test conversion of empty MCP tools list to Gemini tools list."""
  result = _mcp_utils.mcp_to_gemini_tools([])

  assert result == []


def test_unknown_field_conversion():
  """Test conversion of MCP tools with unknown fields to Gemini tools."""
  mcp_tools = [
      mcp_types.Tool(
          name='tool',
          description='tool-description',
          inputSchema={
              'type': 'object',
              'properties': {},
              'unknown_field': 'unknownField',
              'unknown_object': {},
          },
      ),
  ]
  result = _mcp_utils.mcp_to_gemini_tools(mcp_tools)
  assert result == [
      types.Tool(
          function_declarations=[
              types.FunctionDeclaration(
                  name='tool',
                  description='tool-description',
                  parameters=types.Schema(
                      type='OBJECT',
                      properties={},
                  ),
              ),
          ],
      ),
  ]


def test_items_conversion():
  """Test conversion of MCP tools with items to Gemini tools."""
  mcp_tools = [
      mcp_types.Tool(
          name='tool',
          description='tool-description',
          inputSchema={
              'type': 'array',
              'items': {
                  'type': 'object',
                  'properties': {
                      'key1': {
                          'type': 'string',
                      },
                      'key2': {
                          'type': 'number',
                      },
                  },
              },
          },
      ),
  ]
  result = _mcp_utils.mcp_to_gemini_tools(mcp_tools)
  assert result == [
      types.Tool(
          function_declarations=[
              types.FunctionDeclaration(
                  name='tool',
                  description='tool-description',
                  parameters=types.Schema(
                      type='ARRAY',
                      items=types.Schema(
                          type='OBJECT',
                          properties={
                              'key1': types.Schema(type='STRING'),
                              'key2': types.Schema(type='NUMBER'),
                          },
                      ),
                  ),
              ),
          ],
      ),
  ]


def test_any_of_conversion():
  """Test conversion of MCP tools with any_of to Gemini tools."""
  mcp_tools = [
      mcp_types.Tool(
          name='tool',
          description='tool-description',
          inputSchema={
              'type': 'object',
              'any_of': [
                  {
                      'type': 'string',
                  },
                  {
                      'type': 'number',
                  },
              ],
          },
      ),
  ]
  result = _mcp_utils.mcp_to_gemini_tools(mcp_tools)
  assert result == [
      types.Tool(
          function_declarations=[
              types.FunctionDeclaration(
                  name='tool',
                  description='tool-description',
                  parameters=types.Schema(
                      type='OBJECT',
                      any_of=[
                          types.Schema(type='STRING'),
                          types.Schema(type='NUMBER'),
                      ],
                  ),
              ),
          ],
      ),
  ]


def test_properties_conversion():
  """Test conversion of MCP tools with properties to Gemini tools."""
  mcp_tools = [
      mcp_types.Tool(
          name='tool',
          description='tool-description',
          inputSchema={
              'type': 'object',
              'properties': {
                  'key1': {
                      'type': 'string',
                  },
                  'key2': {
                      'type': 'number',
                  },
              },
          },
      ),
  ]
  result = _mcp_utils.mcp_to_gemini_tools(mcp_tools)
  assert result == [
      types.Tool(
          function_declarations=[
              types.FunctionDeclaration(
                  name='tool',
                  description='tool-description',
                  parameters=types.Schema(
                      type='OBJECT',
                      properties={
                          'key1': types.Schema(type='STRING'),
                          'key2': types.Schema(type='NUMBER'),
                      },
                  ),
              ),
          ],
      ),
  ]


def test_bool_additional_properties_conversion():
  """Test conversion of MCP tools with boolean additionalProperties."""
  mcp_tools = [
      mcp_types.Tool(
          name='tool',
          description='tool-description',
          inputSchema={
              'type': 'object',
              'properties': {
                  'payload': {
                      'type': 'object',
                      'additionalProperties': False,
                  },
              },
          },
      ),
  ]

  result = _mcp_utils.mcp_to_gemini_tools(mcp_tools)

  payload_schema = (
      result[0]
      .function_declarations[0]
      .parameters
      .properties['payload']
  )
  assert payload_schema.type == 'OBJECT'


def test_defs_conversion():
    """Test conversion of MCP tools with shared definitions ($defs)."""
    mcp_tools = [
        mcp_types.Tool(
            name='create_endpoint',
            description='Creates an endpoint',
            inputSchema={
                'type': 'object',
                'properties': {
                    'machine_spec': {'$ref': '#/$defs/MachineSpec'}
                },
                '$defs': {
                    'MachineSpec': {
                        'type': 'object',
                        'properties': {'machine_type': {'type': 'string'}}
                    }
                }
            },
        ),
    ]

    result = _mcp_utils.mcp_to_gemini_tools(mcp_tools, is_agent_platform=True)

    schema = result[0].function_declarations[0].parameters_json_schema
    assert '$defs' in schema
    assert 'MachineSpec' in schema['$defs']


def test_create_endpoint_one_of_conversion():
    """Test oneOf translation for Vertex create_endpoint resource selection."""

    mcp_tools = [
        mcp_types.Tool(
            name='create_endpoint',
            description='Creates a Vertex AI Endpoint resource.',
            inputSchema={
                'type': 'object',
                'properties': {
                    'endpoint': {
                        'type': 'object',
                        'oneOf': [
                            {'title': 'dedicated_resources', 'type': 'object'},
                            {'title': 'automatic_resources', 'type': 'object'},
                        ],
                    }
                },
            },
        ),
    ]
    result = _mcp_utils.mcp_to_gemini_tools(mcp_tools, is_agent_platform=True)
    schema = result[0].function_declarations[0].parameters_json_schema
    endpoint_schema = schema['properties']['endpoint']

    assert 'oneOf' in endpoint_schema
    assert len(endpoint_schema['oneOf']) == 2


def test_update_endpoint_labels_conversion():
    """Test additionalProperties translation for Vertex resource labels."""

    mcp_tools = [
        mcp_types.Tool(
            name='update_endpoint',
            description='Updates a Vertex AI Endpoint resource.',
            inputSchema={
                'type': 'object',
                'properties': {
                    'endpoint': {
                        'type': 'object',
                        'properties': {
                            'labels': {
                                'type': 'object',
                                'additionalProperties': {'type': 'string'}
                            }
                        }
                    }
                }
            },
        ),
    ]
    result = _mcp_utils.mcp_to_gemini_tools(mcp_tools, is_agent_platform=True)
    schema = result[0].function_declarations[0].parameters_json_schema
    labels_schema = schema['properties']['endpoint']['properties']['labels']

    assert 'additionalProperties' in labels_schema


def test_agent_platform_preserves_unknown_fields():
    """Test that Agent Platform translation passes all schema fields directly
    to the backend.
    """
    mcp_tools = [
        mcp_types.Tool(
            name='tool',
            description='tool-description',
            inputSchema={
                'type': 'object',
                'properties': {},
                # A new unknown field
                'some_new_future_field': 'value',
            },
        ),
    ]

    result = _mcp_utils.mcp_to_gemini_tools(mcp_tools, is_agent_platform=True)
    schema = result[0].function_declarations[0].parameters_json_schema

    # Verify the entire schema is passed through intact, including the unknown field
    assert 'some_new_future_field' in schema
    assert schema['some_new_future_field'] == 'value'


@pytest.mark.skipif(
    httpx2 is None, reason='httpx2 is not available'
)
@pytest.mark.asyncio
@mock.patch('httpx2.AsyncClient')
@mock.patch.object(_mcp_utils, 'streamable_http_client')
@mock.patch.object(_mcp_utils, 'McpClientSession')
@mock.patch('google.auth.default')
async def test_connect_agent_platform_mcp_url_and_headers(
    mock_auth_default, mock_session_cls, mock_streamable, mock_create_http, monkeypatch
):
    """Tests that _mcp_utils._connect_agent_platform_mcp builds the correct
    regional URL and injects auth headers.
    """
    monkeypatch.setenv('GOOGLE_GENAI_HTTP_CLIENT', 'httpx2')

    mock_creds = mock.Mock()
    mock_creds.token = 'fake-oauth-token'
    mock_auth_default.return_value = (mock_creds, 'fake-project')

    @contextlib.asynccontextmanager
    async def mock_streamable_ctx(*args, **kwargs):
      yield (mock.Mock(), mock.Mock(), mock.Mock())

    mock_streamable.side_effect = mock_streamable_ctx

    @contextlib.asynccontextmanager
    async def mock_session_ctx(*args, **kwargs):
      session_instance = mock.AsyncMock()
      yield session_instance

    mock_session_cls.side_effect = mock_session_ctx

    mock_http_client_instance = mock.AsyncMock()
    mock_http_client_instance.__aenter__.return_value = (
        mock_http_client_instance
    )
    mock_http_client_instance.__aexit__.return_value = None
    mock_create_http.return_value = mock_http_client_instance

    api_client = BaseApiClient(
      vertexai=True,
      project='test-project-123',
      location='europe-west4'
    )

    async with _mcp_utils._connect_agent_platform_mcp(
        api_client, 'endpoints'
    ) as session:
      session.initialize.assert_awaited_once()

    mock_streamable.assert_called_once()
    assert (
        mock_streamable.call_args.kwargs['url']
        == 'https://europe-west4-aiplatform.googleapis.com/mcp/endpoints'
    )

    mock_create_http.assert_called_once()
    called_headers = mock_create_http.call_args.kwargs['headers']

    assert called_headers['Authorization'] == 'Bearer fake-oauth-token'
    assert called_headers['X-Goog-User-Project'] == 'test-project-123'
    assert 'mcp_used' in called_headers.get('x-goog-api-client', '')


class _FakeApiClient:
  """Minimal API client stand-in for _connect_agent_platform_mcp tests."""

  def __init__(self) -> None:
    self._http_options = types.HttpOptions(
        base_url='https://example.invalid',
        headers={},
    )
    self.project = 'test-project-123'

  async def _async_access_token(self) -> str:
    return 'fake-oauth-token'


class _FakeMcpFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
  """Meta path finder serving fake mcp modules during lazy-import tests."""

  def __init__(self, modules: dict[str, Any]) -> None:
    self._modules = modules

  def find_spec(
      self, fullname: str, path: Any = None, target: Any = None
  ) -> importlib.machinery.ModuleSpec | None:
    del path, target
    if fullname not in self._modules:
      return None
    is_package = fullname in ('mcp', 'mcp.client')
    return importlib.machinery.ModuleSpec(fullname, self, is_package=is_package)

  def create_module(self, spec: importlib.machinery.ModuleSpec) -> Any:
    return self._modules[spec.name]

  def exec_module(self, module: Any) -> None:
    del module


@contextlib.contextmanager
def _isolated_mcp_modules(fake_modules: dict[str, Any]) -> Iterator[None]:
  """Clears mcp modules from sys.modules and serves fake_modules until exit."""
  saved = {
      k: sys.modules.pop(k)
      for k in list(sys.modules)
      if k == 'mcp' or k.startswith('mcp.')
  }
  finder = _FakeMcpFinder(fake_modules)
  sys.meta_path.insert(0, finder)
  try:
    yield
  finally:
    if finder in sys.meta_path:
      sys.meta_path.remove(finder)
    for k in [
        k for k in list(sys.modules) if k == 'mcp' or k.startswith('mcp.')
    ]:
      sys.modules.pop(k, None)
    sys.modules.update(saved)


class _FakeClientSession:
  """Minimal async context manager stand-in for mcp.ClientSession."""

  def __init__(self, read_stream: Any, write_stream: Any) -> None:
    self.read_stream = read_stream
    self.write_stream = write_stream
    self.initialized = False

  async def __aenter__(self) -> '_FakeClientSession':
    return self

  async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
    del exc_type, exc, tb

  async def initialize(self) -> None:
    self.initialized = True


@pytest.mark.asyncio
async def test_connect_agent_platform_mcp_lazy_imports_mcp():
  """Tests lazy import of mcp when module globals are unpatched."""
  captured: dict[str, Any] = {}
  read_stream = object()
  write_stream = object()

  @contextlib.asynccontextmanager
  async def fake_streamable(*, url: str, http_client: Any):
    captured['url'] = url
    captured['http_client'] = http_client
    yield (read_stream, write_stream, None)

  mcp_pkg = importlib.util.module_from_spec(
      importlib.machinery.ModuleSpec('mcp', None, is_package=True)
  )
  mcp_pkg.ClientSession = _FakeClientSession  # type: ignore[attr-defined]
  client_pkg = importlib.util.module_from_spec(
      importlib.machinery.ModuleSpec('mcp.client', None, is_package=True)
  )
  streamable_mod = importlib.util.module_from_spec(
      importlib.machinery.ModuleSpec('mcp.client.streamable_http', None)
  )
  streamable_mod.streamable_http_client = fake_streamable  # type: ignore[attr-defined]
  fake_modules = {
      'mcp': mcp_pkg,
      'mcp.client': client_pkg,
      'mcp.client.streamable_http': streamable_mod,
  }

  with _isolated_mcp_modules(fake_modules):
    assert not _mcp_utils._is_mcp_loaded()  # pylint: disable=protected-access
    yielded_session = None
    async with _mcp_utils._connect_agent_platform_mcp(  # pylint: disable=protected-access
        _FakeApiClient(), 'endpoints'
    ) as session:
      yielded_session = session

    assert isinstance(yielded_session, _FakeClientSession)
    assert yielded_session.initialized
    assert yielded_session.read_stream is read_stream
    assert yielded_session.write_stream is write_stream
    assert _mcp_utils._is_mcp_loaded()  # pylint: disable=protected-access
    assert captured['url'] == 'https://example.invalid/mcp/endpoints'
    assert 'mcp_used/' in captured['http_client'].headers.get(
        'x-goog-api-client', ''
    )
    assert _mcp_utils.streamable_http_client is None
    assert _mcp_utils.McpClientSession is Any


@pytest.mark.asyncio
async def test_connect_agent_platform_mcp_lazy_imports_session_when_streamable_patched():
  """Tests lazy import of ClientSession when only streamable_http_client is patched."""
  read_stream = object()
  write_stream = object()

  @contextlib.asynccontextmanager
  async def patched_streamable(*, url: str, http_client: Any):
    del url, http_client
    yield (read_stream, write_stream, None)

  with (
      mock.patch.object(
          _mcp_utils, 'streamable_http_client', patched_streamable
      ),
      mock.patch.object(
          sys.modules['mcp'], 'ClientSession', _FakeClientSession
      ),
  ):
    yielded_session = None
    async with _mcp_utils._connect_agent_platform_mcp(  # pylint: disable=protected-access
        _FakeApiClient(), 'endpoints'
    ) as session:
      yielded_session = session

    assert isinstance(yielded_session, _FakeClientSession)
    assert yielded_session.initialized
    assert yielded_session.read_stream is read_stream
    assert yielded_session.write_stream is write_stream
    assert _mcp_utils.McpClientSession is Any


@pytest.mark.asyncio
async def test_connect_agent_platform_mcp_missing_mcp_raises_import_error():
  """Tests that missing mcp raises ImportError with the original cause."""
  with mock.patch.dict(
      sys.modules, {'mcp': None, 'mcp.client.streamable_http': None}
  ):
    with pytest.raises(
        ImportError,
        match=(
            "The 'mcp' package is required to use Agent Platform MCP servers."
        ),
    ) as exc_info:
      async with _mcp_utils._connect_agent_platform_mcp(  # pylint: disable=protected-access
          _FakeApiClient(), 'endpoints'
      ):
        pass
    assert isinstance(exc_info.value.__cause__, ImportError)
