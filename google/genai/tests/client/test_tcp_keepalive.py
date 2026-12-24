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

"""Tests for default TCP keepalive socket options on SDK HTTP transports."""

import asyncio
import http.server
import importlib
import inspect
import json
import socket
import ssl
import threading
import types

from google.oauth2 import credentials as oauth2_credentials
import pytest

try:
  import aiohttp
except ImportError:
  aiohttp = None

try:
  import httpx
except ImportError:
  httpx = None

try:
  import httpx2
except ImportError:
  httpx2 = None

from ... import _api_client as api_client
from ... import Client

# Unwrap wrapper modules that do not re-export underscore-prefixed helpers.
api_client = getattr(api_client, 'public_api_client', api_client)

_AIOHTTP_HAS_SOCKET_FACTORY = aiohttp is not None and (
    'socket_factory'
    in inspect.signature(aiohttp.TCPConnector.__init__).parameters
)

_GENERATE_CONTENT_RESPONSE = json.dumps({
    'candidates': [{
        'content': {'role': 'model', 'parts': [{'text': 'ok'}]},
        'finishReason': 'STOP',
    }]
})


def _read_keepalive_settings(sock: socket.socket) -> dict[str, int]:
  settings = {
      'enabled': sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
  }
  idle = getattr(socket, 'TCP_KEEPIDLE', getattr(socket, 'TCP_KEEPALIVE', None))
  if idle is not None:
    settings['idle'] = sock.getsockopt(socket.IPPROTO_TCP, idle)
  for name in ('TCP_KEEPINTVL', 'TCP_KEEPCNT'):
    option = getattr(socket, name, None)
    if option is not None:
      settings[name] = sock.getsockopt(socket.IPPROTO_TCP, option)
  return settings


def _assert_keepalive_enabled(recorded: list[dict[str, int]]) -> None:
  assert recorded
  for settings in recorded:
    assert settings['enabled']
    if 'idle' in settings:
      assert settings['idle'] == 30
    if 'TCP_KEEPINTVL' in settings:
      assert settings['TCP_KEEPINTVL'] == 30
    if 'TCP_KEEPCNT' in settings:
      assert settings['TCP_KEEPCNT'] == 4


class _Handler(http.server.BaseHTTPRequestHandler):
  """Loopback HTTP server recording request paths."""

  paths: list[str] = []

  def do_POST(self) -> None:
    self.rfile.read(int(self.headers.get('Content-Length', 0)))
    self.paths.append(self.path)
    if 'streamGenerateContent' in self.path:
      content_type = 'text/event-stream'
      payload = f'data: {_GENERATE_CONTENT_RESPONSE}\r\n\r\n'.encode()
    else:
      content_type = 'application/json'
      payload = _GENERATE_CONTENT_RESPONSE.encode()
    self.send_response(200)
    self.send_header('Content-Type', content_type)
    self.send_header('Content-Length', str(len(payload)))
    self.end_headers()
    self.wfile.write(payload)

  def log_message(self, *args) -> None:
    pass


@pytest.fixture(autouse=True)
def clear_keepalive_cache(monkeypatch):
  monkeypatch.delenv('GOOGLE_GENAI_TCP_KEEPALIVE', raising=False)
  api_client._probe_tcp_keepalive_socket_options.cache_clear()
  yield
  api_client._probe_tcp_keepalive_socket_options.cache_clear()


@pytest.fixture(params=['httpx', 'httpx2'])
def backend(request, monkeypatch):
  if request.param == 'httpx' and httpx is None:
    pytest.skip('httpx is not available')
  if request.param == 'httpx2' and httpx2 is None:
    pytest.skip('httpx2 is not available')
  monkeypatch.setenv('GOOGLE_GENAI_HTTP_CLIENT', request.param)
  return request.param


@pytest.fixture
def httpx_module(backend):
  return httpx2 if backend == 'httpx2' else httpx


@pytest.fixture
def loopback_server(monkeypatch):
  for var in (
      'http_proxy',
      'https_proxy',
      'all_proxy',
      'no_proxy',
      'HTTP_PROXY',
      'HTTPS_PROXY',
      'ALL_PROXY',
      'NO_PROXY',
  ):
    monkeypatch.delenv(var, raising=False)
  handler = type('Handler', (_Handler,), {'paths': []})
  server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
  thread = threading.Thread(target=server.serve_forever, daemon=True)
  thread.start()
  try:
    yield f'http://127.0.0.1:{server.server_port}/', handler
  finally:
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _capture_sync_sockets(monkeypatch, backend: str) -> list[dict[str, int]]:
  core_name = 'httpcore2' if backend == 'httpx2' else 'httpcore'
  sync_mod = importlib.import_module(f'{core_name}._backends.sync')
  original = sync_mod.SyncBackend.connect_tcp
  recorded: list[dict[str, int]] = []

  def wrapped(self, *args, **kwargs):
    stream = original(self, *args, **kwargs)
    recorded.append(_read_keepalive_settings(stream.get_extra_info('socket')))
    return stream

  monkeypatch.setattr(sync_mod.SyncBackend, 'connect_tcp', wrapped)
  return recorded


def _capture_async_sockets(monkeypatch, backend: str) -> list[dict[str, int]]:
  core_name = 'httpcore2' if backend == 'httpx2' else 'httpcore'
  anyio_mod = importlib.import_module(f'{core_name}._backends.anyio')
  original = anyio_mod.AnyIOBackend.connect_tcp
  recorded: list[dict[str, int]] = []

  async def wrapped(self, *args, **kwargs):
    stream = await original(self, *args, **kwargs)
    recorded.append(_read_keepalive_settings(stream.get_extra_info('socket')))
    return stream

  monkeypatch.setattr(anyio_mod.AnyIOBackend, 'connect_tcp', wrapped)
  return recorded


def _capture_aiohttp_sockets(
    monkeypatch, loop: asyncio.AbstractEventLoop
) -> list[dict[str, int]]:
  original = loop.create_connection
  recorded: list[dict[str, int]] = []

  async def wrapped(*args, **kwargs):
    sock = kwargs.get('sock')
    if sock is not None:
      recorded.append(_read_keepalive_settings(sock))
    return await original(*args, **kwargs)

  monkeypatch.setattr(loop, 'create_connection', wrapped)
  return recorded


def _blocked_socket(*_args, **_kwargs):
  # Same failure shape as pytest-socket's --disable-socket guard.
  raise RuntimeError('A test tried to use socket.socket.')


@pytest.mark.parametrize('idle_name', ['TCP_KEEPIDLE', 'TCP_KEEPALIVE', None])
def test_keepalive_socket_options_platform_constants(monkeypatch, idle_name):
  class Probe:

    def __enter__(self):
      return self

    def __exit__(self, *_args):
      pass

    def setsockopt(self, *_args):
      pass

  constants = {
      'SOL_SOCKET': 1,
      'SO_KEEPALIVE': 2,
      'IPPROTO_TCP': 3,
      'AF_INET': 4,
      'SOCK_STREAM': 5,
      'socket': lambda *_: Probe(),
  }
  expected = [(1, 2, 1)]
  if idle_name is not None:
    constants.update({idle_name: 6, 'TCP_KEEPINTVL': 7, 'TCP_KEEPCNT': 8})
    expected += [(3, 6, 30), (3, 7, 30), (3, 8, 4)]
  monkeypatch.setattr(api_client, 'socket', types.SimpleNamespace(**constants))

  assert api_client._get_tcp_keepalive_socket_options() == tuple(expected)


@pytest.mark.parametrize('reject_so_keepalive', [False, True])
def test_keepalive_socket_options_drops_rejected_options(
    monkeypatch, reject_so_keepalive
):
  class Probe:

    def __enter__(self):
      return self

    def __exit__(self, *_args):
      pass

    def setsockopt(self, level, _option, _value):
      if reject_so_keepalive or level == socket.IPPROTO_TCP:
        raise OSError('unsupported')

  monkeypatch.setattr(socket, 'socket', lambda *_: Probe())
  expected = (
      ()
      if reject_so_keepalive
      else ((socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1),)
  )
  assert api_client._get_tcp_keepalive_socket_options() == expected


def test_keepalive_socket_options_returns_empty_without_so_keepalive(
    monkeypatch,
):
  monkeypatch.setattr(api_client, 'socket', types.SimpleNamespace())
  assert api_client._get_tcp_keepalive_socket_options() == ()


def test_keepalive_socket_options_returns_empty_if_probe_socket_fails(
    monkeypatch,
):
  def fail_socket(*_args):
    raise OSError('no socket')

  monkeypatch.setattr(socket, 'socket', fail_socket)
  assert api_client._get_tcp_keepalive_socket_options() == ()


def test_probe_failure_is_not_fatal_or_cached(monkeypatch):
  with monkeypatch.context() as patched:
    patched.setattr(socket, 'socket', _blocked_socket)
    assert api_client._get_tcp_keepalive_socket_options() == ()

  # A failed probe is not cached: once sockets work, keepalive is back.
  assert api_client._get_tcp_keepalive_socket_options()


def test_client_constructs_when_socket_creation_is_blocked(
    monkeypatch, backend
):
  del backend
  monkeypatch.setattr(socket, 'socket', _blocked_socket)
  client = Client(vertexai=False, api_key='test-api-key')
  client.close()


@pytest.mark.parametrize('value', ['0', 'false', 'off', ' FALSE '])
def test_env_var_disables_tcp_keepalive(monkeypatch, value):
  def fail_probe():
    raise AssertionError('the probe must not run when disabled')

  with monkeypatch.context() as patched:
    patched.setenv('GOOGLE_GENAI_TCP_KEEPALIVE', value)
    patched.setattr(
        api_client, '_probe_tcp_keepalive_socket_options', fail_probe
    )
    assert api_client._get_tcp_keepalive_socket_options() == ()

  assert api_client._get_tcp_keepalive_socket_options()


def test_falls_back_to_stock_transport_when_signature_differs(
    monkeypatch, backend, httpx_module
):
  del backend
  sync_cls, _ = api_client._get_http_client_classes()

  class NarrowTransport(httpx_module.HTTPTransport):
    """Rejects the keywords httpx forwards, like a drifted dependency."""

    def __init__(self, socket_options=None):
      raise AssertionError('must not be constructed')

  monkeypatch.setattr(sync_cls, '_transport_cls', NarrowTransport)
  client = sync_cls(trust_env=False)
  try:
    assert type(client._transport) is httpx_module.HTTPTransport
  finally:
    client.close()


def test_falls_back_to_stock_transport_when_socket_options_passed(
    monkeypatch, backend, httpx_module
):
  del backend
  sync_cls, _ = api_client._get_http_client_classes()
  sentinel = object()
  seen: list[dict[str, object]] = []

  def fake_init_transport(self, **kwargs):
    del self
    seen.append(kwargs)
    return sentinel

  client = sync_cls(trust_env=False)
  try:
    monkeypatch.setattr(
        httpx_module.Client, '_init_transport', fake_init_transport
    )
    assert client._init_transport(socket_options=()) is sentinel
    assert seen == [{'socket_options': ()}]
  finally:
    client.close()


@pytest.mark.parametrize('stream', [False, True])
def test_sync_requests_apply_tcp_keepalive(
    monkeypatch, backend, loopback_server, stream
):
  base_url, _ = loopback_server
  recorded = _capture_sync_sockets(monkeypatch, backend)
  with Client(
      vertexai=False,
      api_key='test-api-key',
      http_options={'base_url': base_url},
  ) as client:
    if stream:
      chunks = list(
          client.models.generate_content_stream(
              model='gemini-2.5-flash', contents='hi'
          )
      )
      assert [c.text for c in chunks] == ['ok']
    else:
      response = client.models.generate_content(
          model='gemini-2.5-flash', contents='hi'
      )
      assert response.text == 'ok'

  _assert_keepalive_enabled(recorded)


@pytest.mark.parametrize('stream', [False, True])
def test_async_requests_apply_tcp_keepalive(
    monkeypatch, backend, loopback_server, stream
):
  base_url, _ = loopback_server
  monkeypatch.setattr(api_client, 'has_aiohttp', False)
  recorded = _capture_async_sockets(monkeypatch, backend)

  async def run():
    client = Client(
        vertexai=False,
        api_key='test-api-key',
        http_options={'base_url': base_url},
    )
    try:
      if stream:
        response_stream = await client.aio.models.generate_content_stream(
            model='gemini-2.5-flash', contents='hi'
        )
        assert [c.text async for c in response_stream] == ['ok']
      else:
        response = await client.aio.models.generate_content(
            model='gemini-2.5-flash', contents='hi'
        )
        assert response.text == 'ok'
    finally:
      await client.aio.aclose()

  asyncio.run(run())
  _assert_keepalive_enabled(recorded)


def test_env_proxy_routing_is_preserved(
    monkeypatch, backend, loopback_server
):
  del backend
  proxy_url, handler = loopback_server
  monkeypatch.setattr(api_client, 'has_aiohttp', False)
  monkeypatch.setenv('HTTP_PROXY', proxy_url.rstrip('/'))

  client = Client(
      vertexai=False,
      api_key='test-api-key',
      http_options={'base_url': 'http://gemini.invalid/'},
  )
  try:
    assert (
        client.models.generate_content(
            model='gemini-2.5-flash', contents='hi'
        ).text
        == 'ok'
    )

    async def run_async():
      response = await client.aio.models.generate_content(
          model='gemini-2.5-flash', contents='hi'
      )
      assert response.text == 'ok'
      await client.aio.aclose()

    asyncio.run(run_async())
  finally:
    client.close()

  assert len(handler.paths) == 2
  assert all(
      path.startswith('http://gemini.invalid/') for path in handler.paths
  )


def test_env_proxy_connections_have_no_tcp_keepalive(
    monkeypatch, backend, loopback_server
):
  proxy_url, handler = loopback_server
  monkeypatch.setattr(api_client, 'has_aiohttp', False)
  monkeypatch.setenv('HTTP_PROXY', proxy_url.rstrip('/'))
  recorded = _capture_sync_sockets(monkeypatch, backend)
  with Client(
      vertexai=False,
      api_key='test-api-key',
      http_options={'base_url': 'http://gemini.invalid/'},
  ) as client:
    response = client.models.generate_content(
        model='gemini-2.5-flash', contents='hi'
    )
    assert response.text == 'ok'

  assert handler.paths
  # _init_proxy_transport is left untouched because httpcore and httpcore2 do
  # not forward socket_options to proxy connections.
  assert recorded
  assert all(not settings['enabled'] for settings in recorded)


def test_no_proxy_bypass_still_applies_keepalive(
    monkeypatch, backend, loopback_server
):
  base_url, handler = loopback_server
  monkeypatch.setattr(api_client, 'has_aiohttp', False)
  monkeypatch.setenv('HTTP_PROXY', 'http://proxy.invalid:8080')
  monkeypatch.setenv('NO_PROXY', '127.0.0.1')
  sync_recorded = _capture_sync_sockets(monkeypatch, backend)
  async_recorded = _capture_async_sockets(monkeypatch, backend)

  client = Client(
      vertexai=False,
      api_key='test-api-key',
      http_options={'base_url': base_url},
  )
  try:
    assert (
        client.models.generate_content(
            model='gemini-2.5-flash', contents='hi'
        ).text
        == 'ok'
    )

    async def run_async():
      response = await client.aio.models.generate_content(
          model='gemini-2.5-flash', contents='hi'
      )
      assert response.text == 'ok'
      await client.aio.aclose()

    asyncio.run(run_async())
  finally:
    client.close()

  assert len(handler.paths) == 2
  assert all(path.startswith('/') for path in handler.paths)
  _assert_keepalive_enabled(sync_recorded)
  _assert_keepalive_enabled(async_recorded)


def test_preserves_custom_ssl_context_and_limits(monkeypatch, httpx_module):
  monkeypatch.setattr(api_client, 'has_aiohttp', False)
  ssl_ctx = ssl.create_default_context()
  limits = httpx_module.Limits(max_connections=7)
  client = Client(
      vertexai=False,
      api_key='test-api-key',
      http_options={
          'client_args': {'verify': ssl_ctx, 'limits': limits},
          'async_client_args': {'verify': ssl_ctx, 'limits': limits},
      },
  )
  try:
    sync_pool = client._api_client._httpx_client._transport._pool
    assert sync_pool._ssl_context is ssl_ctx
    assert sync_pool._max_connections == 7

    async def check_async():
      inner = client._api_client._async_httpx_client._client_for_running_loop()
      async_pool = inner._transport._pool
      assert async_pool._ssl_context is ssl_ctx
      assert async_pool._max_connections == 7
      await client.aio.aclose()

    asyncio.run(check_async())
  finally:
    client.close()


def test_preserves_caller_supplied_transport(monkeypatch, httpx_module):
  monkeypatch.setattr(api_client, 'has_aiohttp', False)
  sync_transport = httpx_module.MockTransport(
      lambda _req: httpx_module.Response(200)
  )
  async_transport = httpx_module.MockTransport(
      lambda _req: httpx_module.Response(200)
  )
  client = Client(
      vertexai=False,
      api_key='test-api-key',
      http_options={
          'client_args': {'transport': sync_transport},
          'async_client_args': {'transport': async_transport},
      },
  )
  try:
    assert client._api_client._httpx_client._transport is sync_transport
    assert client._api_client._async_httpx_client._transport is async_transport
  finally:
    client.close()


def test_caller_supplied_transports_skip_the_probe(monkeypatch, httpx_module):
  monkeypatch.setattr(api_client, 'has_aiohttp', False)

  def fail_probe():
    raise AssertionError('the probe must not run')

  monkeypatch.setattr(
      api_client, '_get_tcp_keepalive_socket_options', fail_probe
  )
  client = Client(
      vertexai=False,
      api_key='test-api-key',
      http_options={
          'client_args': {
              'transport': httpx_module.MockTransport(
                  lambda _req: httpx_module.Response(200)
              )
          },
          'async_client_args': {
              'transport': httpx_module.MockTransport(
                  lambda _req: httpx_module.Response(200)
              )
          },
      },
  )
  client.close()


def test_mounts_keep_keepalive_on_the_default_transport(
    monkeypatch, backend, httpx_module, loopback_server
):
  base_url, _ = loopback_server
  monkeypatch.setattr(api_client, 'has_aiohttp', False)
  sync_recorded = _capture_sync_sockets(monkeypatch, backend)
  async_recorded = _capture_async_sockets(monkeypatch, backend)
  sync_mount = httpx_module.MockTransport(
      lambda _req: httpx_module.Response(500)
  )
  async_mount = httpx_module.MockTransport(
      lambda _req: httpx_module.Response(500)
  )
  client = Client(
      vertexai=False,
      api_key='test-api-key',
      http_options={
          'base_url': base_url,
          'client_args': {'mounts': {'http://mounted.invalid': sync_mount}},
          'async_client_args': {
              'mounts': {'http://mounted.invalid': async_mount}
          },
      },
  )
  try:
    assert (
        client.models.generate_content(
            model='gemini-2.5-flash', contents='hi'
        ).text
        == 'ok'
    )

    async def run_async():
      response = await client.aio.models.generate_content(
          model='gemini-2.5-flash', contents='hi'
      )
      assert response.text == 'ok'
      await client.aio.aclose()

    asyncio.run(run_async())
  finally:
    client.close()

  _assert_keepalive_enabled(sync_recorded)
  _assert_keepalive_enabled(async_recorded)


def test_vertex_mode_requests_apply_tcp_keepalive(
    monkeypatch, backend, loopback_server
):
  base_url, handler = loopback_server
  recorded = _capture_sync_sockets(monkeypatch, backend)
  with Client(
      vertexai=True,
      project='test-project',
      location='us-central1',
      credentials=oauth2_credentials.Credentials(token='test-token'),
      http_options={'base_url': base_url},
  ) as client:
    response = client.models.generate_content(
        model='gemini-2.5-flash', contents='hi'
    )
    assert response.text == 'ok'

  assert '/projects/test-project/locations/us-central1/' in handler.paths[0]
  _assert_keepalive_enabled(recorded)


def test_empty_keepalive_options_falls_back_cleanly(
    monkeypatch, backend, loopback_server
):
  base_url, _ = loopback_server
  monkeypatch.setattr(
      api_client, '_get_tcp_keepalive_socket_options', lambda: ()
  )
  recorded = _capture_sync_sockets(monkeypatch, backend)
  with Client(
      vertexai=False,
      api_key='test-api-key',
      http_options={'base_url': base_url},
  ) as client:
    response = client.models.generate_content(
        model='gemini-2.5-flash', contents='hi'
    )
    assert response.text == 'ok'

  assert recorded
  assert all(not settings['enabled'] for settings in recorded)


def test_async_empty_keepalive_options_falls_back_cleanly(
    monkeypatch, backend, loopback_server
):
  base_url, _ = loopback_server
  monkeypatch.setattr(api_client, 'has_aiohttp', False)
  monkeypatch.setattr(
      api_client, '_get_tcp_keepalive_socket_options', lambda: ()
  )
  recorded = _capture_async_sockets(monkeypatch, backend)

  async def run():
    client = Client(
        vertexai=False,
        api_key='test-api-key',
        http_options={'base_url': base_url},
    )
    try:
      response = await client.aio.models.generate_content(
          model='gemini-2.5-flash', contents='hi'
      )
      assert response.text == 'ok'
    finally:
      await client.aio.aclose()

  asyncio.run(run())
  assert recorded
  assert all(not settings['enabled'] for settings in recorded)


def test_create_keepalive_socket_ignores_rejected_options(monkeypatch):
  calls = []

  class PickySocket:

    def setsockopt(self, *args):
      calls.append(args)
      raise OSError('unsupported')

    def close(self):
      raise AssertionError('the socket must stay open')

  options = (
      (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1),
      (socket.IPPROTO_TCP, 0, 30),
  )
  monkeypatch.setattr(
      api_client, '_get_tcp_keepalive_socket_options', lambda: options
  )
  sock = PickySocket()
  monkeypatch.setattr(socket, 'socket', lambda **_kwargs: sock)
  addr_info = (socket.AF_INET, socket.SOCK_STREAM, 0, '', ('127.0.0.1', 80))

  assert api_client._create_keepalive_socket(addr_info) is sock
  assert calls == list(options)


def test_create_keepalive_socket_on_ipv6():
  addr_info = (socket.AF_INET6, socket.SOCK_STREAM, 0, '', ('::1', 80, 0, 0))
  try:
    sock = api_client._create_keepalive_socket(addr_info)
  except OSError:
    pytest.skip('IPv6 sockets are not available')
  with sock:
    _assert_keepalive_enabled([_read_keepalive_settings(sock)])


@pytest.mark.skipif(
    not _AIOHTTP_HAS_SOCKET_FACTORY,
    reason='aiohttp < 3.12 has no TCPConnector socket_factory',
)
@pytest.mark.parametrize('stream', [False, True])
def test_aiohttp_requests_apply_tcp_keepalive(
    monkeypatch, loopback_server, stream
):
  base_url, _ = loopback_server
  monkeypatch.setattr(api_client, 'has_aiohttp', True)
  recorded: list[dict[str, int]] = []

  async def run():
    nonlocal recorded
    recorded = _capture_aiohttp_sockets(monkeypatch, asyncio.get_running_loop())
    client = Client(
        vertexai=False,
        api_key='test-api-key',
        http_options={'base_url': base_url},
    )
    try:
      if stream:
        response_stream = await client.aio.models.generate_content_stream(
            model='gemini-2.5-flash', contents='hi'
        )
        assert [c.text async for c in response_stream] == ['ok']
      else:
        response = await client.aio.models.generate_content(
            model='gemini-2.5-flash', contents='hi'
        )
        assert response.text == 'ok'
    finally:
      await client.aio.aclose()

  asyncio.run(run())
  _assert_keepalive_enabled(recorded)


@pytest.mark.skipif(
    not _AIOHTTP_HAS_SOCKET_FACTORY,
    reason='aiohttp < 3.12 has no TCPConnector socket_factory',
)
def test_aiohttp_env_proxy_connections_apply_tcp_keepalive(
    monkeypatch, loopback_server
):
  proxy_url, handler = loopback_server
  monkeypatch.setattr(api_client, 'has_aiohttp', True)
  monkeypatch.setenv('HTTP_PROXY', proxy_url.rstrip('/'))
  recorded: list[dict[str, int]] = []

  async def run():
    nonlocal recorded
    recorded = _capture_aiohttp_sockets(monkeypatch, asyncio.get_running_loop())
    client = Client(
        vertexai=False,
        api_key='test-api-key',
        http_options={'base_url': 'http://gemini.invalid/'},
    )
    try:
      response = await client.aio.models.generate_content(
          model='gemini-2.5-flash', contents='hi'
      )
      assert response.text == 'ok'
    finally:
      await client.aio.aclose()

  asyncio.run(run())
  assert handler.paths
  assert all(
      path.startswith('http://gemini.invalid/') for path in handler.paths
  )
  _assert_keepalive_enabled(recorded)


@pytest.mark.skipif(aiohttp is None, reason='aiohttp is not available')
def test_aiohttp_without_socket_factory_support_still_works(
    monkeypatch, loopback_server
):
  base_url, _ = loopback_server
  monkeypatch.setattr(api_client, 'has_aiohttp', True)

  class OldTCPConnector(aiohttp.TCPConnector):
    """Has the constructor shape of aiohttp < 3.12: no socket_factory."""

    def __init__(self, *, limit=100):
      super().__init__(limit=limit)

  monkeypatch.setattr(aiohttp, 'TCPConnector', OldTCPConnector)

  async def run():
    client = Client(
        vertexai=False,
        api_key='test-api-key',
        http_options={'base_url': base_url},
    )
    try:
      session = await client._api_client._get_aiohttp_session()
      assert getattr(session.connector, '_socket_factory', None) is None
      response = await client.aio.models.generate_content(
          model='gemini-2.5-flash', contents='hi'
      )
      assert response.text == 'ok'
    finally:
      await client.aio.aclose()

  asyncio.run(run())


@pytest.mark.skipif(aiohttp is None, reason='aiohttp is not available')
def test_aiohttp_empty_keepalive_options_omits_socket_factory(
    monkeypatch, loopback_server
):
  base_url, _ = loopback_server
  monkeypatch.setattr(api_client, 'has_aiohttp', True)
  monkeypatch.setattr(
      api_client, '_get_tcp_keepalive_socket_options', lambda: ()
  )

  async def run():
    client = Client(
        vertexai=False,
        api_key='test-api-key',
        http_options={'base_url': base_url},
    )
    try:
      session = await client._api_client._get_aiohttp_session()
      assert getattr(session.connector, '_socket_factory', None) is None
      response = await client.aio.models.generate_content(
          model='gemini-2.5-flash', contents='hi'
      )
      assert response.text == 'ok'
    finally:
      await client.aio.aclose()

  asyncio.run(run())
