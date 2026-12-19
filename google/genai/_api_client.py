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


"""Base client for calling HTTP APIs sending and receiving JSON.

The BaseApiClient is intended to be a private module and is subject to change.
"""

import asyncio
from collections.abc import AsyncIterable
from collections.abc import Generator
from collections.abc import Iterable
import copy
from dataclasses import dataclass
import inspect
import io
import json
import logging
import math
import os
import random
import re
import ssl
import sys
import threading
import time
from types import FrameType
from typing import Any, AsyncIterator, Iterator, Optional, TYPE_CHECKING, Tuple, Union, cast, overload
from urllib.parse import unquote
from urllib.parse import urlparse
from urllib.parse import urlunparse
import warnings
import weakref

import anyio
import certifi
import google.auth
from google.auth import exceptions as auth_exceptions
import google.auth.credentials
from google.auth.credentials import Credentials
from google.auth.transport import mtls
from pydantic import BaseModel
from pydantic import ValidationError
import tenacity

from . import _common
from . import errors
from . import version
from .types import HttpOptions
from .types import HttpOptionsOrDict
from .types import HttpResponse as SdkHttpResponse
from .types import HttpRetryOptions
from .types import ResourceScope


try:
  from websockets.asyncio.client import connect as ws_connect
except ModuleNotFoundError:
  # This try/except is for TAP, mypy complains about it which is why we have the type: ignore
  from websockets.client import connect as ws_connect  # type: ignore


has_aiohttp = False
# aiohttp connection errors that HttpRetryOptions retries, like httpx.
_AIOHTTP_TRANSIENT_EXC: tuple[type[Exception], ...] = ()
try:
  import aiohttp

  has_aiohttp = True
  _AIOHTTP_TRANSIENT_EXC = (
      aiohttp.ClientConnectorError,
      aiohttp.ClientOSError,
      aiohttp.ServerDisconnectedError,
      # ClientTimeout and aiohttp's ServerTimeoutError family raise this.
      asyncio.TimeoutError,
      # google.auth.aio converts aiohttp timeouts into this.
      auth_exceptions.TimeoutError,
  )
except ImportError:
  pass


if TYPE_CHECKING:
  from google.auth.transport.requests import AuthorizedSession  # pylint: disable=g-import-not-at-top
  import httpx
  import httpx2
  from multidict import CIMultiDictProxy
  from requests.structures import CaseInsensitiveDict  # pylint: disable=g-import-not-at-top

  _HTTPX_RESPONSE_TYPES = (httpx.Response, httpx2.Response)
  _HTTPX_HEADERS_TYPES = (httpx.Headers, httpx2.Headers)
  _HTTPX_TRANSIENT_EXC = (
      httpx.TimeoutException,
      httpx.ConnectError,
      httpx2.TimeoutException,
      httpx2.ConnectError,
  )
else:
  try:
    import httpx
  except ImportError:
    httpx = None  # type: ignore[assignment]

  try:
    import httpx2
  except ImportError:
    httpx2 = None  # type: ignore[assignment]

  # httpx2 (https://github.com/pydantic/httpx2) is a drop-in fork of httpx under a
  # separate import namespace, so its classes are not instances of the httpx
  # equivalents. Widen the runtime type checks to accept either when httpx or
  # httpx2 is installed.
  _HTTPX_RESPONSE_TYPES = tuple(
      cls
      for cls in (
          getattr(httpx, 'Response', None),
          getattr(httpx2, 'Response', None),
      )
      if cls is not None
  )
  _HTTPX_HEADERS_TYPES = tuple(
      cls
      for cls in (
          getattr(httpx, 'Headers', None),
          getattr(httpx2, 'Headers', None),
      )
      if cls is not None
  )
  _HTTPX_TRANSIENT_EXC = tuple(
      cls
      for cls in (
          getattr(httpx, 'TimeoutException', None),
          getattr(httpx, 'ConnectError', None),
          getattr(httpx2, 'TimeoutException', None),
          getattr(httpx2, 'ConnectError', None),
      )
      if cls is not None
  )


logger = logging.getLogger('google_genai._api_client')
CHUNK_SIZE = 8 * 1024 * 1024  # 8 MB chunk size
READ_BUFFER_SIZE = 2**22
MAX_RETRY_COUNT = 3
INITIAL_RETRY_DELAY = 1  # second
DELAY_MULTIPLIER = 2
GOOGLE_AI_API_DEFAULT_VERSION = 'v1'

_MULTI_REGIONAL_LOCATIONS = {'us', 'eu'}


class EphemeralTokenAPIKeyError(ValueError):
  """Error raised when the API key is invalid."""


# This method checks for the API key in the environment variables. Google API
# key is precedenced over Gemini API key.
def get_env_api_key() -> Optional[str]:
  """Gets the API key from environment variables, prioritizing GOOGLE_API_KEY.

  Returns:
      The API key string if found, otherwise None. Empty string is considered
      invalid.
  """
  env_google_api_key = os.environ.get('GOOGLE_API_KEY', None)
  env_gemini_api_key = os.environ.get('GEMINI_API_KEY', None)
  # Update the warning in BaseApiClient.__init__ if this precedence changes.
  return env_google_api_key or env_gemini_api_key or None


def collapse_header_case_variants(
    headers: dict[str, str], header_key: str
) -> None:
  """Merges every case variant of `header_key` into the lowercase key."""
  variant_keys = [k for k in headers if k.lower() == header_key]
  if variant_keys:
    values = dict.fromkeys(headers.pop(k) for k in variant_keys)
    headers[header_key] = ' '.join(values)


def append_library_version_headers(headers: dict[str, str]) -> None:
  """Appends the telemetry header to the headers dict."""
  collapse_header_case_variants(headers, 'user-agent')
  collapse_header_case_variants(headers, 'x-goog-api-client')
  library_label = f'google-genai-sdk/{version.__version__}'
  language_label = 'gl-python/' + sys.version.split()[0]
  version_header_value = f'{library_label} {language_label}'
  if (
      'user-agent' in headers
      and library_label not in headers['user-agent']
  ):
    headers['user-agent'] = f'{version_header_value} ' + headers['user-agent']
  elif 'user-agent' in headers and language_label not in headers['user-agent']:
    headers['user-agent'] = f'{headers["user-agent"]} {language_label}'
  elif 'user-agent' not in headers:
    headers['user-agent'] = version_header_value
  if (
      'x-goog-api-client' in headers
      and library_label not in headers['x-goog-api-client']
  ):
    headers['x-goog-api-client'] = (
        f'{version_header_value} ' + headers['x-goog-api-client']
    )
  elif (
      'x-goog-api-client' in headers
      and language_label not in headers['x-goog-api-client']
  ):
    headers['x-goog-api-client'] = (
        f"{headers['x-goog-api-client']} {language_label}"
    )
  elif 'x-goog-api-client' not in headers:
    headers['x-goog-api-client'] = version_header_value


def patch_http_options(
    options: HttpOptions, patch_options: HttpOptions
) -> HttpOptions:
  copy_option = options.model_copy()

  options_headers = copy_option.headers or {}
  patch_options_headers = patch_options.headers or {}
  copy_option.headers = {
      **options_headers,
      **patch_options_headers,
  }

  http_options_keys = HttpOptions.model_fields.keys()

  for key in http_options_keys:
    if key == 'headers':
      continue
    patch_value = getattr(patch_options, key, None)
    if patch_value is not None:
      setattr(copy_option, key, patch_value)
    else:
      setattr(copy_option, key, getattr(options, key))

  if copy_option.headers is not None:
    append_library_version_headers(copy_option.headers)
  return copy_option


def populate_server_timeout_header(
    headers: dict[str, str], timeout_in_seconds: Optional[Union[float, int]]
) -> None:
  """Populates the server timeout header in the headers dict."""
  if timeout_in_seconds and 'X-Server-Timeout' not in headers:
    headers['X-Server-Timeout'] = str(math.ceil(timeout_in_seconds))


def join_url_path(base_url: str, path: str) -> str:
  parsed_base = urlparse(base_url)
  base_path = (
      parsed_base.path[:-1]
      if parsed_base.path.endswith('/')
      else parsed_base.path
  )
  path = path[1:] if path.startswith('/') else path
  return urlunparse(parsed_base._replace(path=base_path + '/' + path))


_API_VERSION_PLACEHOLDER = '{api_version}'


def _resolve_api_version_in_path(path: str, api_version: Optional[str]) -> str:
  """Substitutes `{api_version}` in a path template.

  For example, `upload/{api_version}/files` becomes `upload/v1/files`. If
  `api_version` is empty or `None`, the `{api_version}` segment is omitted
  without leaving a double slash (e.g. `upload/files`).

  Args:
    path: A request path template containing `{api_version}`.
    api_version: The resolved API version for the request.

  Returns:
    The path with `{api_version}` resolved.
  """
  if api_version:
    return path.replace(_API_VERSION_PLACEHOLDER, api_version)
  return (
      path.replace(f'{_API_VERSION_PLACEHOLDER}/', '')
      .replace(f'/{_API_VERSION_PLACEHOLDER}', '')
      .replace(_API_VERSION_PLACEHOLDER, '')
  )


_MULTI_REGIONAL_REP_SUFFIXES = tuple(
    f'.{loc}.rep.{domain}'
    for loc in _MULTI_REGIONAL_LOCATIONS
    for domain in ('sandbox.googleapis.com', 'googleapis.com')
)


def to_mtls_url(url: str) -> str:
  """Rewrites a googleapis.com URL to its mTLS endpoint.

  For example, `aiplatform.googleapis.com` becomes
  `aiplatform.mtls.googleapis.com` and `foo.sandbox.googleapis.com` becomes
  `foo.mtls.sandbox.googleapis.com`. URLs on other hosts, URLs that already
  point at an mTLS endpoint, and multi-regional `.rep.googleapis.com` endpoints
  (which do not publish `.rep.mtls.googleapis.com` DNS records) are returned
  unchanged.
  """
  parsed = urlparse(url)
  netloc = parsed.netloc
  hostname = parsed.hostname or ''
  if hostname.endswith(
      ('.mtls.googleapis.com', '.mtls.sandbox.googleapis.com')
  ):
    return url
  if hostname.endswith(_MULTI_REGIONAL_REP_SUFFIXES):
    return url
  for domain in ('sandbox.googleapis.com', 'googleapis.com'):
    if netloc.endswith('.' + domain):
      netloc = netloc[: -len(domain)] + 'mtls.' + domain
      return urlunparse(parsed._replace(netloc=netloc))
  return url


# SSL contexts that google-auth loaded the default client certificate into. A
# transport switches to the mTLS endpoint only when the SSL context it actually
# uses is one of these.
_client_cert_ssl_contexts: 'weakref.WeakSet[ssl.SSLContext]' = weakref.WeakSet()


def _get_client_cert_ssl_ctx() -> Optional[ssl.SSLContext]:
  """Returns an SSL context with the default client certificate loaded.

  Returns None if no client certificate is configured, or if google-auth fails
  to load it.
  """
  get_ctx_fn = getattr(mtls, 'get_default_ssl_context', None)
  if get_ctx_fn is None:
    return None
  try:
    ctx = get_ctx_fn()
  except Exception as e:  # pylint: disable=broad-except
    logger.warning('Failed to get default SSL context from google-auth: %s', e)
    return None
  if ctx is not None:
    _client_cert_ssl_contexts.add(ctx)
  return ctx  # type: ignore[no-any-return]


def _has_client_cert(ctx: Any) -> bool:
  """Returns whether `ctx` is an SSL context from `_get_client_cert_ssl_ctx`."""
  return isinstance(ctx, ssl.SSLContext) and ctx in _client_cert_ssl_contexts


def load_auth(*, project: Union[str, None]) -> Tuple[Credentials, str]:
  """Loads google auth credentials and project id."""
  credentials, loaded_project_id = google.auth.default(  # type: ignore[no-untyped-call]
      scopes=['https://www.googleapis.com/auth/cloud-platform'],
  )

  if not project:
    project = loaded_project_id

  if not project:
    raise ValueError(
        'Could not resolve project using application default credentials.'
    )

  return credentials, project


def refresh_auth(credentials: Credentials) -> Credentials:
  from google.auth.transport.requests import Request
  credentials.refresh(Request())  # type: ignore[no-untyped-call]
  return credentials


def get_timeout_in_seconds(
    timeout: Optional[Union[float, int]],
) -> Optional[float]:
  """Converts the timeout to seconds."""
  if timeout:
    # HttpOptions.timeout is in milliseconds. But httpx.Client.request()
    # expects seconds.
    timeout_in_seconds = timeout / 1000.0
  else:
    timeout_in_seconds = None
  return timeout_in_seconds


_AGENT_MESSAGE_HEADER = 'agent-message'
_AGENT_MESSAGE_PREFIX = '[Gemini API] '
_AGENT_MESSAGE_TOKEN_RE = re.compile(
    r"^[A-Za-z*][A-Za-z0-9!#$%&'*+.^_`|~:/-]*$"
)
# Bounds memory and output if the server ever puts per-request values in
# messages. Real message codes number in the single digits.
_MAX_SEEN_AGENT_MESSAGES = 1000
_SEEN_AGENT_MESSAGES: set[str] = set()
_SEEN_AGENT_MESSAGES_LOCK = threading.Lock()


def clear_seen_agent_messages() -> None:
  """Forgets which Agent-Message warnings were already shown. For tests."""
  with _SEEN_AGENT_MESSAGES_LOCK:
    _SEEN_AGENT_MESSAGES.clear()


_GENAI_PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__)) + os.sep


def _external_stacklevel() -> int:
  """Returns a `warnings.warn` stacklevel pointing outside this package.

  The level is relative to the function that calls this helper (which is
  stacklevel=1 for its own `warnings.warn` call). Frames inside the google.genai
  package (including the embedded Interactions SDK and its hooks) are skipped
  so the warning is attributed to user code rather than SDK internals.
  """
  level = 1
  frame: Optional[FrameType] = sys._getframe(1)  # pylint: disable=protected-access
  while frame is not None and frame.f_code.co_filename.startswith(
      _GENAI_PACKAGE_DIR
  ):
    frame = frame.f_back
    level += 1
  return level


def _split_unquoted(text: str, delimiter: str) -> Optional[list[str]]:
  """Splits text on delimiter outside double-quoted strings."""
  parts: list[str] = []
  start = 0
  in_quotes = False
  is_display_string = False
  escaped = False

  for i, ch in enumerate(text):
    if in_quotes:
      if not is_display_string:
        if escaped:
          escaped = False
          continue
        if ch == '\\':
          escaped = True
          continue
      if ch == '"':
        in_quotes = False
        is_display_string = False
    else:
      if ch == '"':
        in_quotes = True
        is_display_string = i > 0 and text[i - 1] == '%'
      elif ch == delimiter:
        parts.append(text[start:i])
        start = i + 1

  if in_quotes:
    return None
  parts.append(text[start:])
  return parts


def _unescape_quoted_string(inner: str) -> Optional[str]:
  """Unescapes RFC 9651 quoted-string inner content."""
  out: list[str] = []
  escaped = False
  for ch in inner:
    if escaped:
      if ch not in ('"', '\\'):
        return None
      out.append(ch)
      escaped = False
    elif ch == '\\':
      escaped = True
    elif ch == '"':
      return None
    else:
      out.append(ch)
  if escaped:
    return None
  return ''.join(out)


def _parse_structured_agent_message_item(raw_item: str) -> Optional[str]:
  """Parses a single RFC 9651 parameterized item and returns its msg value."""
  item = raw_item.strip()
  if not item:
    return None

  parts = _split_unquoted(item, ';')
  if not parts or len(parts) < 2:
    return None

  code = parts[0].strip()
  if not _AGENT_MESSAGE_TOKEN_RE.match(code):
    return None

  msg_value: Optional[str] = None
  for raw_param in parts[1:]:
    param = raw_param.strip()
    if not param:
      return None
    if '=' not in param:
      if not _AGENT_MESSAGE_TOKEN_RE.match(param):
        return None
      continue

    key, val = param.split('=', 1)
    key = key.strip()
    val = val.strip()
    if not _AGENT_MESSAGE_TOKEN_RE.match(key) or not val:
      return None

    if key == 'msg':
      if val.startswith('%"') and val.endswith('"') and len(val) >= 3:
        inner = val[2:-1]
        if '"' in inner:
          return None
        msg_value = unquote(inner, encoding='utf-8', errors='replace')
      elif val.startswith('"') and val.endswith('"') and len(val) >= 2:
        msg_value = _unescape_quoted_string(val[1:-1])
        if msg_value is None:
          return None
      else:
        return None

  return msg_value if msg_value else None


def parse_agent_message_header(header_value: str) -> list[str]:
  """Parses an Agent-Message response header into warning strings."""
  if not isinstance(header_value, str):
    return []
  stripped = header_value.strip()
  if not stripped:
    return []

  # Plain-text fallback for headers that aren't RFC 9651 structured items.
  if ';' not in stripped and '=' not in stripped and ' ' in stripped:
    if not stripped.startswith('"') and not stripped.endswith('"'):
      return [stripped]

  items = _split_unquoted(stripped, ',')
  if items is None:
    return []

  messages: list[str] = []
  for raw_item in items:
    msg = _parse_structured_agent_message_item(raw_item)
    if msg:
      messages.append(msg)
  return messages


def warn_from_agent_message_headers(headers: Any) -> None:
  """Emits deduplicated UserWarnings from Agent-Message response headers."""
  if not headers:
    return
  try:
    values: list[str] = []
    if isinstance(headers, dict):
      for key, val in headers.items():
        if isinstance(key, str) and key.lower() == _AGENT_MESSAGE_HEADER:
          if isinstance(val, str):
            values.append(val)
          elif isinstance(val, (list, tuple)):
            values.extend(v for v in val if isinstance(v, str))
    elif hasattr(headers, 'get_list'):
      for key in headers.keys():
        if isinstance(key, str) and key.lower() == _AGENT_MESSAGE_HEADER:
          values.extend(
              v for v in headers.get_list(key) if isinstance(v, str)
          )
    elif hasattr(headers, 'getall'):
      for key in headers.keys():
        if isinstance(key, str) and key.lower() == _AGENT_MESSAGE_HEADER:
          values.extend(v for v in headers.getall(key) if isinstance(v, str))
    elif hasattr(headers, 'items'):
      for key, val in headers.items():
        if isinstance(key, str) and key.lower() == _AGENT_MESSAGE_HEADER:
          if isinstance(val, str):
            values.append(val)

    for header_val in values:
      for msg in parse_agent_message_header(header_val):
        with _SEEN_AGENT_MESSAGES_LOCK:
          if (
              msg in _SEEN_AGENT_MESSAGES
              or len(_SEEN_AGENT_MESSAGES) >= _MAX_SEEN_AGENT_MESSAGES
          ):
            continue
          _SEEN_AGENT_MESSAGES.add(msg)
        warnings.warn(
            f'{_AGENT_MESSAGE_PREFIX}{msg}',
            UserWarning,
            stacklevel=_external_stacklevel(),
        )
  except Exception:  # pylint: disable=broad-exception-caught
    pass


@dataclass
class HttpRequest:
  headers: dict[str, str]
  url: str
  method: str
  data: Union[dict[str, object], bytes]
  timeout: Optional[float] = None


class _RawJsonLineBuffer:
  """Buffers raw JSON lines until their braces balance outside strings."""

  def __init__(self) -> None:
    self._lines: list[str] = []
    self._depth = 0
    self._in_string = False
    self._escaped = False

  def add_line(self, line: str) -> Optional[str]:
    """Adds a line and returns the buffered chunk once it is complete."""
    for c in line:
      if self._in_string:
        if self._escaped:
          self._escaped = False
        elif c == '\\':
          self._escaped = True
        elif c == '"':
          self._in_string = False
      elif c == '"':
        self._in_string = True
      elif c == '{':
        self._depth += 1
      elif c == '}':
        self._depth -= 1
    self._lines.append(line)
    if self._depth == 0:
      return self.flush()
    return None

  def flush(self) -> str:
    """Returns all buffered lines and resets the buffer."""
    chunk = ''.join(self._lines)
    self._lines = []
    self._depth = 0
    self._in_string = False
    self._escaped = False
    return chunk


class _SseLineDecoder:
  """Splits a byte stream into lines at CR, LF or CRLF only.

  The SSE format allows no other line terminators. str.splitlines(), which
  httpx and requests use, also breaks at U+2028, U+2029 and U+0085, and these
  may appear unescaped inside JSON strings.
  """

  def __init__(self) -> None:
    self._buffer: list[bytes] = []
    self._trailing_cr = False

  def decode(self, chunk: bytes) -> list[str]:
    """Returns the lines that `chunk` completes."""
    if self._trailing_cr:
      chunk = b'\r' + chunk
      self._trailing_cr = False
    # Hold a trailing CR until the next chunk shows whether LF follows.
    if chunk.endswith(b'\r'):
      self._trailing_cr = True
      chunk = chunk[:-1]
    if not chunk:
      return []

    # bytes.splitlines() breaks only at \r, \n and \r\n.
    lines = chunk.splitlines()
    tail = None if chunk.endswith((b'\r', b'\n')) else lines.pop()
    if lines:
      self._buffer.append(lines[0])
      lines[0] = b''.join(self._buffer)
      self._buffer = []
    if tail is not None:
      self._buffer.append(tail)
    return [line.decode('utf-8', errors='replace') for line in lines]

  def flush(self) -> list[str]:
    """Returns the buffered line at the end of the stream, if any."""
    if not self._buffer and not self._trailing_cr:
      return []
    line = b''.join(self._buffer)
    self._buffer = []
    self._trailing_cr = False
    return [line.decode('utf-8', errors='replace')]


def _iter_sse_lines(chunks: Iterable[bytes]) -> Iterator[str]:
  """Yields the lines of an SSE byte stream."""
  decoder = _SseLineDecoder()
  for chunk in chunks:
    yield from decoder.decode(chunk)
  yield from decoder.flush()


async def _aiter_sse_lines(
    chunks: AsyncIterable[bytes],
) -> AsyncIterator[str]:
  """Yields the lines of an async SSE byte stream."""
  decoder = _SseLineDecoder()
  async for chunk in chunks:
    for line in decoder.decode(chunk):
      yield line
  for line in decoder.flush():
    yield line


def _ensure_requests_utf8_default(response: Any) -> None:
  """Defaults requests.Response encoding to UTF-8 without explicit charset."""
  requests_module = _common.loaded_requests()
  if (
      requests_module is not None
      and isinstance(response, requests_module.Response)
      and isinstance(
          getattr(response, 'headers', None),
          (dict, requests_module.structures.CaseInsensitiveDict),
      )
      and 'charset' not in (response.headers.get('content-type') or '').lower()
  ):
    response.encoding = 'utf-8'


class HttpResponse:

  def __init__(
      self,
      headers: Union[
          dict[str, str],
          'httpx.Headers',
          'httpx2.Headers',
          'CIMultiDictProxy[str]',
          'CaseInsensitiveDict[Any]',
      ],
      response_stream: Union[Any, str] = None,
      byte_stream: Union[Any, bytes] = None,
  ):
    if isinstance(headers, dict):
      self.headers = headers
    elif isinstance(headers, _HTTPX_HEADERS_TYPES) or hasattr(
        headers, 'get_list'
    ):
      self.headers = {
          key: ', '.join(headers.get_list(key)) for key in headers.keys()  # type: ignore[attr-defined]
      }
    elif (
        requests_module := _common.loaded_requests()
    ) is not None and isinstance(
        headers, requests_module.structures.CaseInsensitiveDict
    ):
      self.headers = {key: value for key, value in headers.items()}
    elif type(headers).__name__ == 'CIMultiDictProxy':
      self.headers = {
          key: ', '.join(headers.getall(key))  # type: ignore[union-attr]
          for key in headers.keys()  # type: ignore[union-attr]
      }

    self.status_code: int = 200
    self.response_stream = response_stream
    self.byte_stream = byte_stream
    warn_from_agent_message_headers(getattr(self, 'headers', headers))

  # Async iterator for async streaming.
  def __aiter__(self) -> 'HttpResponse':
    self.segment_iterator = self.async_segments()
    return self

  async def __anext__(self) -> Any:
    try:
      return await self.segment_iterator.__anext__()
    except StopIteration:
      raise StopAsyncIteration

  @property
  def json(self) -> Any:
    # Handle case where response_stream is not a list (e.g., aiohttp.ClientResponse)
    # This can happen when the API returns an error and the response object
    # is passed directly instead of being wrapped in a list.
    # See: https://github.com/googleapis/python-genai/issues/1897
    if not isinstance(self.response_stream, list):
      return None
    if not self.response_stream or not self.response_stream[0]:  # Empty response
      return ''
    return self._load_json_from_response(self.response_stream[0])

  def segments(self) -> Generator[Any, None, None]:
    if isinstance(self.response_stream, list):
      # list of objects retrieved from replay or from non-streaming API.
      for chunk in self.response_stream:
        yield self._load_json_from_response(chunk) if chunk else {}
    elif self.response_stream is None:
      yield from []
    else:
      # Iterator of objects retrieved from the API.
      for chunk in self._iter_response_stream():
        yield self._load_json_from_response(chunk)

  async def async_segments(self) -> AsyncIterator[Any]:
    if isinstance(self.response_stream, list):
      # list of objects retrieved from replay or from non-streaming API.
      for chunk in self.response_stream:
        yield self._load_json_from_response(chunk) if chunk else {}
    elif self.response_stream is None:
      async for c in []:  # type: ignore[attr-defined]
        yield c
    else:
      # Iterator of objects retrieved from the API.
      async for chunk in self._aiter_response_stream():
        yield self._load_json_from_response(chunk)

  def byte_segments(self) -> Generator[Union[bytes, Any], None, None]:
    if isinstance(self.byte_stream, list):
      # list of objects retrieved from replay or from non-streaming API.
      yield from self.byte_stream
    elif self.byte_stream is None:
      yield from []
    else:
      raise ValueError(
          'Byte segments are not supported for streaming responses.'
      )

  def _copy_to_dict(self, response_payload: dict[str, object]) -> None:
    # Cannot pickle 'generator' object.
    delattr(self, 'segment_iterator')
    for attribute in dir(self):
      response_payload[attribute] = copy.deepcopy(getattr(self, attribute))

  def _iter_response_stream(self) -> Iterator[str]:
    """Iterates over chunks retrieved from the API."""
    requests_module = _common.loaded_requests()
    if not (
        isinstance(self.response_stream, _HTTPX_RESPONSE_TYPES)
        or (
            requests_module is not None
            and isinstance(self.response_stream, requests_module.Response)
        )
    ):
      raise TypeError(
          'Expected self.response_stream to be an httpx.Response or'
          ' httpx2.Response object, '
          f'but got {type(self.response_stream).__name__}.'
      )

    raw_buffer = _RawJsonLineBuffer()
    data_buffer: list[str] = []
    if isinstance(self.response_stream, _HTTPX_RESPONSE_TYPES):
      response_stream = _iter_sse_lines(self.response_stream.iter_bytes())
    else:
      # 512 bytes is the chunk size requests' iter_lines() reads.
      response_stream = _iter_sse_lines(
          self.response_stream.iter_content(chunk_size=512)
      )
    for line in response_stream:
      if not line:
        if data_buffer:
          yield '\n'.join(data_buffer)
          data_buffer = []
        continue

      # In streaming mode, the response of JSON is prefixed with "data: " which
      # we must strip before parsing.
      if line.startswith('data: '):
        data_buffer.append(line[len('data: '):])
        continue

      # When API returns an error message, it comes line by line. So we buffer
      # the lines until a complete JSON string is read. A complete JSON string
      # is found when the braces balance, ignoring braces inside strings.
      chunk = raw_buffer.add_line(line)
      if chunk is not None:
        yield chunk

    # If there is any remaining chunk, yield it.
    remaining = raw_buffer.flush()
    if remaining:
      yield remaining
    if data_buffer:
      yield '\n'.join(data_buffer)

  async def _aiter_response_stream(self) -> AsyncIterator[str]:
    """Asynchronously iterates over chunks retrieved from the API."""
    is_valid_response = isinstance(
        self.response_stream, _HTTPX_RESPONSE_TYPES
    ) or (
        has_aiohttp and isinstance(self.response_stream, aiohttp.ClientResponse)
    )
    if not is_valid_response:
      raise TypeError(
          'Expected self.response_stream to be an httpx.Response,'
          ' httpx2.Response, or aiohttp.ClientResponse object, but got'
          f' {type(self.response_stream).__name__}.'
      )

    raw_buffer = _RawJsonLineBuffer()
    data_buffer: list[str] = []
    # httpx.Response has a dedicated async line iterator.
    if isinstance(self.response_stream, _HTTPX_RESPONSE_TYPES):
      try:
        response_stream: Any = self.response_stream
        async for line in _aiter_sse_lines(response_stream.aiter_bytes()):
          if not line:
            if data_buffer:
              yield '\n'.join(data_buffer)
              data_buffer = []
            continue
          # In streaming mode, the response of JSON is prefixed with "data: "
          # which we must strip before parsing.
          if line.startswith('data: '):
            data_buffer.append(line[len('data: '):])
            continue

          # When API returns an error message, it comes line by line. So we buffer
          # the lines until a complete JSON string is read. A complete JSON string
          # is found when the braces balance, ignoring braces inside strings.
          chunk = raw_buffer.add_line(line)
          if chunk is not None:
            yield chunk
        # If there is any remaining chunk, yield it.
        remaining = raw_buffer.flush()
        if remaining:
          yield remaining
        if data_buffer:
          yield '\n'.join(data_buffer)
      finally:
        # Close the response and release the connection.
        await response_stream.aclose()

    # aiohttp.ClientResponse uses a content stream that we read line by line.
    elif has_aiohttp and isinstance(
        self.response_stream, aiohttp.ClientResponse
    ):
      try:
        async for line in _aiter_sse_lines(
            self.response_stream.content.iter_any()
        ):
          if not line:
            if data_buffer:
              yield '\n'.join(data_buffer)
              data_buffer = []
            continue

          # In streaming mode, the response of JSON is prefixed with "data: "
          # which we must strip before parsing.
          if line.startswith('data: '):
            data_buffer.append(line[len('data: '):])
            continue

          # When API returns an error message, it comes line by line. So we
          # buffer the lines until a complete JSON string is read. A complete
          # JSON string is found when the braces balance, ignoring braces
          # inside strings.
          chunk = raw_buffer.add_line(line)
          if chunk is not None:
            yield chunk
        # If there is any remaining chunk, yield it.
        remaining = raw_buffer.flush()
        if remaining:
          yield remaining
        if data_buffer:
          yield '\n'.join(data_buffer)
      finally:
        # Release the connection back to the pool for potential reuse.
        self.response_stream.release()

  @classmethod
  def _load_json_from_response(cls, response: Any) -> Any:
    """Loads JSON from the response, or raises an error if the parsing fails."""
    try:
      return json.loads(response)
    except json.JSONDecodeError as e:
      raise errors.UnknownApiResponseError(
          f'Failed to parse response as JSON. Raw response: {response}'
      ) from e


# Default retry options.
# The config is based on https://cloud.google.com/storage/docs/retry-strategy.
# By default, the client will retry 4 times with approximately 1.0, 2.0, 4.0,
# 8.0 seconds between each attempt.
_RETRY_ATTEMPTS = 5  # including the initial call.
_RETRY_INITIAL_DELAY = 1.0  # seconds
_RETRY_MAX_DELAY = 60.0  # seconds
_RETRY_EXP_BASE = 2
_RETRY_JITTER = 1
_RETRY_HTTP_STATUS_CODES = (
    408,  # Request timeout.
    429,  # Too many requests.
    500,  # Internal server error.
    502,  # Bad gateway.
    503,  # Service unavailable.
    504,  # Gateway timeout
    529,  # Overloaded.
)


def _delay_or_default(value: Optional[float], default: float) -> float:
  """Returns the default only when the field is unset, so 0.0 is honored."""
  return default if value is None else value


def retry_args(options: Optional[HttpRetryOptions]) -> _common.StringDict:
  """Returns the retry args for the given http retry options.

  Args:
    options: The http retry options to use for the retry configuration. If None,
      the 'never retry' stop strategy will be used.

  Returns:
    The arguments passed to the tenacity.(Async)Retrying constructor.
  """
  if options is None:
    return {'stop': tenacity.stop_after_attempt(1), 'reraise': True}
  if options.attempts == 0:
    options.attempts = 1
  stop = tenacity.stop_after_attempt(options.attempts or _RETRY_ATTEMPTS)
  retriable_codes = options.http_status_codes or _RETRY_HTTP_STATUS_CODES
  retry = tenacity.retry_if_exception(
      lambda e: (isinstance(e, errors.APIError) and e.code in retriable_codes)
      or isinstance(e, _HTTPX_TRANSIENT_EXC)
      or isinstance(e, _AIOHTTP_TRANSIENT_EXC)
      # Google Auth reports a network failure during a credential refresh as
      # TransportError, and google.auth.aio re-raises dropped aiohttp
      # connections as TransportError. Both happen inside the retried request,
      # so the predicate must accept it. RefreshError is a sibling class, so
      # permanent authentication failures stay non-retryable.
      or isinstance(e, auth_exceptions.TransportError),
  )
  wait = tenacity.wait_exponential_jitter(
      initial=_delay_or_default(options.initial_delay, _RETRY_INITIAL_DELAY),
      max=_delay_or_default(options.max_delay, _RETRY_MAX_DELAY),
      exp_base=_delay_or_default(options.exp_base, _RETRY_EXP_BASE),
      jitter=_delay_or_default(options.jitter, _RETRY_JITTER),
  )
  return {
      'stop': stop,
      'retry': retry,
      'reraise': True,
      'wait': wait,
      'before_sleep': tenacity.before_sleep_log(logger, logging.INFO),
  }


if TYPE_CHECKING:

  class SyncHttpxClient(httpx.Client):
    """Sync httpx client."""

  class AsyncHttpxClient(httpx.AsyncClient):
    """Async httpx client."""

  class SyncHttpx2Client(httpx2.Client):  # type: ignore[misc]
    """Sync httpx2 client."""

  class AsyncHttpx2Client(httpx2.AsyncClient):  # type: ignore[misc]
    """Async httpx2 client."""

else:

  class _PerLoopAsyncClientMixin:
    """Keeps one connection pool per event loop for an async httpx client.

    Pooled connections are bound to the loop that opened them, so reusing them
    from another loop fails with `RuntimeError: Event loop is closed`. Requests
    are therefore sent through one inner client per running loop. The inner
    clients are built from the construction-time kwargs and share the outer
    client's cookie jar. Headers, params, cookies and timeout set on the outer
    client later still apply, because the outer `build_request` adds them to
    each request, but later changes to its `auth` or `event_hooks` do not reach
    the inner clients.

    Subclasses set `_inner_client_cls` and list this mixin before the httpx or
    httpx2 `AsyncClient` base.
    """

    _inner_client_cls: Any

    def __init__(self, **kwargs: Any) -> None:
      """Initializes the client."""
      kwargs.setdefault('follow_redirects', True)
      # In per-loop mode the transport and pool built here are never used: the
      # outer client only builds requests and holds the shared cookie jar.
      super().__init__(**kwargs)
      self._client_kwargs = kwargs
      # A caller-supplied transport owns its pool.
      self._per_loop = 'transport' not in kwargs and 'mounts' not in kwargs
      self._loop_clients: dict[asyncio.AbstractEventLoop, Any] = {}
      self._loop_clients_lock = threading.Lock()

    def _client_for_running_loop(self) -> Any:
      """Returns the running loop's inner client, creating it if needed."""
      loop = asyncio.get_running_loop()
      with self._loop_clients_lock:
        BaseApiClient._discard_closed_loop_entries(self._loop_clients)
        client = self._loop_clients.get(loop)
        if client is None:
          client = self._inner_client_cls(
              **{**self._client_kwargs, 'cookies': self.cookies.jar}
          )
          self._loop_clients[loop] = client
        return client

    async def send(self, request: Any, **kwargs: Any) -> Any:
      """Sends the request through the running loop's connection pool."""
      if not self._per_loop:
        return await super().send(request, **kwargs)
      if self.is_closed:
        raise RuntimeError(
            'Cannot send a request, as the client has been closed.'
        )
      return await self._client_for_running_loop().send(request, **kwargs)

    async def aclose(self) -> None:
      """Closes the connection pools of every loop that is still running."""
      with self._loop_clients_lock:
        loop_clients, self._loop_clients = self._loop_clients, {}
      try:
        current_loop = asyncio.get_running_loop()
      except RuntimeError:
        current_loop = None
      for loop, client in loop_clients.items():
        if loop is current_loop:
          await client.aclose()
        elif loop.is_running():
          try:
            asyncio.run_coroutine_threadsafe(client.aclose(), loop)
          except RuntimeError:
            pass  # The loop closed during the call.
        # Otherwise the close cannot run: a closed loop never runs again, and
        # an idle loop cannot be run from this thread while `current_loop` is
        # running. As in `_discard_closed_loop_entries`, dropping the client
        # lets the garbage collector release its sockets.
      await super().aclose()

    async def __aexit__(self, *args: Any, **kwargs: Any) -> None:
      """Closes every loop's connection pool, like the base class's aclose().

      The base `__aexit__` only closes the unused outer transport, so `async
      with` would otherwise leak the inner per-loop pools.
      """
      del args, kwargs
      await self.aclose()

  if httpx is not None:

    class SyncHttpxClient(httpx.Client):
      """Sync httpx client."""

      def __init__(self, **kwargs: Any) -> None:
        """Initializes the httpx client."""
        kwargs.setdefault('follow_redirects', True)
        super().__init__(**kwargs)

      def __del__(self) -> None:
        """Closes the httpx client."""
        try:
          if self.is_closed:
            return
        except Exception:
          pass
        try:
          self.close()
        except Exception:
          pass


    class AsyncHttpxClient(_PerLoopAsyncClientMixin, httpx.AsyncClient):
      """Async httpx client that keeps one connection pool per event loop."""

      _inner_client_cls = httpx.AsyncClient

      def __del__(self) -> None:
        try:
          if self.is_closed:
            return
        except Exception:
          pass
        try:
          asyncio.get_running_loop().create_task(self.aclose())
        except Exception:
          pass

  else:
    SyncHttpxClient = None  # type: ignore[assignment,misc]
    AsyncHttpxClient = None  # type: ignore[assignment,misc]


  if httpx2 is not None:

    class SyncHttpx2Client(httpx2.Client):
      """Sync httpx2 client."""

      def __init__(self, **kwargs: Any) -> None:
        """Initializes the httpx2 client."""
        kwargs.setdefault('follow_redirects', True)
        super().__init__(**kwargs)

      def __del__(self) -> None:
        """Closes the httpx2 client."""
        try:
          if self.is_closed:
            return
        except Exception:
          pass
        try:
          self.close()
        except Exception:
          pass


    class AsyncHttpx2Client(_PerLoopAsyncClientMixin, httpx2.AsyncClient):
      """Async httpx2 client that keeps one connection pool per event loop."""

      _inner_client_cls = httpx2.AsyncClient

      def __del__(self) -> None:
        try:
          if self.is_closed:
            return
        except Exception:
          pass
        try:
          asyncio.get_running_loop().create_task(self.aclose())
        except Exception:
          pass

  else:
    SyncHttpx2Client = None  # type: ignore[assignment,misc]
    AsyncHttpx2Client = None  # type: ignore[assignment,misc]


# The HTTP client backend used when GOOGLE_GENAI_HTTP_CLIENT is unset or 'auto'.
# If it is not installed, the other backend is used instead.
_DEFAULT_HTTP_CLIENT_BACKEND = 'httpx2'


def _detect_http_backend(http_options: HttpOptions) -> Optional[str]:
  """Returns 'httpx' or 'httpx2' if `http_options` holds objects from either.

  Checks the injected clients and the top-level `client_args` /
  `async_client_args` values (e.g. `transport`, `timeout`, `auth`). The MRO is
  walked so user subclasses (e.g. of `httpx.AsyncBaseTransport`) are detected.
  """
  candidates = [http_options.httpx_client, http_options.httpx_async_client]
  candidates += (http_options.client_args or {}).values()
  candidates += (http_options.async_client_args or {}).values()
  for obj in candidates:
    for cls in type(obj).__mro__:
      package = (cls.__module__ or '').split('.')[0]
      if package == 'httpx2' and httpx2 is not None:
        return 'httpx2'
      if package == 'httpx' and httpx is not None:
        return 'httpx'
  return None


def _get_http_client_backend(
    http_options: Optional[HttpOptions] = None,
) -> str:
  """Determines whether to use 'httpx' or 'httpx2' as the default HTTP client.

  Can be controlled via the GOOGLE_GENAI_HTTP_CLIENT environment variable:
    - 'httpx2': Use httpx2 (raises ImportError if not installed).
    - 'httpx': Use httpx (raises ImportError if not installed).
    - 'auto' or unset: Auto-detect from `http_options` (`httpx_client`,
      `httpx_async_client`, `client_args`, `async_client_args`) if provided,
      otherwise use `_DEFAULT_HTTP_CLIENT_BACKEND` if installed, or fall back
      to the other backend.
  """
  env = os.environ.get('GOOGLE_GENAI_HTTP_CLIENT', '').lower().strip()
  if env == 'httpx2':
    if httpx2 is None:
      raise ImportError(
          'httpx2 is configured via GOOGLE_GENAI_HTTP_CLIENT=httpx2, '
          'but httpx2 is not installed.'
      )
    return 'httpx2'
  elif env == 'httpx':
    if httpx is None:
      raise ImportError(
          'httpx is configured via GOOGLE_GENAI_HTTP_CLIENT=httpx, '
          'but httpx is not installed.'
      )
    return 'httpx'
  elif env and env != 'auto':
    logger.warning(
        'Unrecognized GOOGLE_GENAI_HTTP_CLIENT=%r; falling back to default.', env
    )

  if http_options is not None:
    detected = _detect_http_backend(http_options)
    if detected is not None:
      return detected

  installed = {'httpx': httpx is not None, 'httpx2': httpx2 is not None}
  fallback = 'httpx' if _DEFAULT_HTTP_CLIENT_BACKEND == 'httpx2' else 'httpx2'
  # Either backend may be missing (httpx2 is an optional extra, and a user may
  # have uninstalled httpx), so fall back to the other one before raising
  # ImportError.
  for backend in (_DEFAULT_HTTP_CLIENT_BACKEND, fallback):
    if installed[backend]:
      return backend
  raise ImportError(
      'Neither httpx nor httpx2 is installed. Please install httpx2 or httpx.'
  )


def _get_http_client_classes(
    http_options: Optional[HttpOptions] = None,
) -> Tuple[Any, Any]:
  """Returns (sync_client_cls, async_client_cls) for the resolved backend."""
  if _get_http_client_backend(http_options) == 'httpx2':
    return SyncHttpx2Client, AsyncHttpx2Client
  return SyncHttpxClient, AsyncHttpxClient


class BaseApiClient:
  """Client for calling HTTP APIs sending and receiving JSON."""

  vertexai: Optional[bool] = None
  custom_base_url: Optional[str] = None

  def __init__(
      self,
      vertexai: Optional[bool] = None,
      api_key: Optional[str] = None,
      credentials: Optional[google.auth.credentials.Credentials] = None,
      project: Optional[str] = None,
      location: Optional[str] = None,
      http_options: Optional[HttpOptionsOrDict] = None,
  ):
    self.vertexai = vertexai
    self.custom_base_url = None
    if self.vertexai is None:
      env_enterprise_str = os.environ.get('GOOGLE_GENAI_USE_ENTERPRISE', None)
      env_vertexai_str = os.environ.get('GOOGLE_GENAI_USE_VERTEXAI', None)

      env_enterprise = None
      if env_enterprise_str is not None:
        env_enterprise = env_enterprise_str.lower() in ['true', '1']

      env_vertexai = None
      if env_vertexai_str is not None:
        env_vertexai = env_vertexai_str.lower() in ['true', '1']

      if (
          env_enterprise is not None
          and env_vertexai is not None
          and env_enterprise != env_vertexai
      ):
        warnings.warn(
            'Warning: Both GOOGLE_GENAI_USE_ENTERPRISE and'
            ' GOOGLE_GENAI_USE_VERTEXAI are set with conflicting values. The'
            ' value of GOOGLE_GENAI_USE_ENTERPRISE will be used.'
        )

      if env_enterprise is not None:
        self.vertexai = env_enterprise
      elif env_vertexai is not None:
        self.vertexai = env_vertexai

    # Validate explicitly set initializer values.
    if (project or location) and not self.vertexai:
      raise ValueError('Gemini API does not support project/location.')

    if credentials and api_key:
      # API cannot consume both credentials and api_key.
      raise ValueError(
          'Credentials and API key are mutually exclusive in the client'
          ' initializer.'
      )

    # Validate http_options if it is provided.
    validated_http_options = HttpOptions()
    if isinstance(http_options, dict):
      try:
        validated_http_options = HttpOptions.model_validate(http_options)
      except ValidationError as e:
        raise ValueError('Invalid http_options') from e
    elif http_options and _common.is_duck_type_of(http_options, HttpOptions):
      validated_http_options = http_options

    if (
        validated_http_options.base_url_resource_scope
        and not validated_http_options.base_url
    ):
      # base_url_resource_scope is only valid when base_url is set.
      raise ValueError(
          'base_url must be set when base_url_resource_scope is set.'
      )

    # Retrieve implicitly set values from the environment.
    env_project = os.environ.get('GOOGLE_CLOUD_PROJECT', None)
    env_location = os.environ.get('GOOGLE_CLOUD_LOCATION', None)
    env_api_key = None if api_key else get_env_api_key()
    self.project = project or env_project
    self.location = location or env_location
    self.api_key = api_key or env_api_key

    self._credentials = credentials
    self._http_options = HttpOptions()
    # Initialize the lock. This lock will be used to protect access to the
    # credentials. This is crucial for thread safety when multiple coroutines
    # might be accessing the credentials at the same time.
    self._sync_auth_lock = threading.Lock()
    self._async_auth_locks: dict[asyncio.AbstractEventLoop, asyncio.Lock] = {}

    # Handle when to use Vertex AI in express mode (api key).
    # Explicit initializer arguments are already validated above.
    if self.vertexai:
      if credentials and env_api_key:
        # Explicit credentials take precedence over implicit api_key.
        logger.info(
            'The user provided Google Cloud credentials will take precedence'
            + ' over the API key from the environment variable.'
        )
        self.api_key = None
      elif (
          api_key
          and not project
          and not location
          and (env_project or env_location)
      ):
        # Explicit api_key takes precedence over implicit project/location.
        logger.info(
            'The user provided Vertex AI API key will take precedence over the'
            + ' project/location from the environment variables.'
        )
        self.project = None
        self.location = None
      elif (project or location) and not api_key and env_api_key:
        # Explicit project/location takes precedence over implicit api_key.
        logger.info(
            'The user provided project/location will take precedence over the'
            + ' Vertex AI API key from the environment variable.'
        )
        self.api_key = None
      elif (
          not project
          and not location
          and not api_key
          and (env_project or env_location)
          and env_api_key
      ):
        # Implicit project/location takes precedence over implicit api_key.
        logger.info(
            'The project/location from the environment variables will take'
            + ' precedence over the API key from the environment variables.'
        )
        self.api_key = None

      self.custom_base_url = (
          validated_http_options.base_url
          if validated_http_options.base_url
          else None
      )

      if (
          not self.location
          and not self.api_key
      ):
        if not self.custom_base_url:
          self.location = 'global'
        elif self.custom_base_url.endswith('.googleapis.com'):
          self.location = 'global'

      # Skip fetching project from ADC if base url is provided in http options.
      if (
          not self.project
          and not self.api_key
          and not self.custom_base_url
      ):
        credentials, self.project = load_auth(project=None)
        if not self._credentials:
          self._credentials = credentials

      has_sufficient_auth = (self.project and self.location) or self.api_key

      if not has_sufficient_auth and not self.custom_base_url:
        # Skip sufficient auth check if base url is provided in http options.
        raise ValueError(
            'Project or API key must be set when using the Vertex AI API.'
        )
      if (
          (self.api_key and not self.location) or self.location == 'global'
      ) and not self.custom_base_url:
        self._http_options.base_url = f'https://aiplatform.googleapis.com/'
      elif (
          self.location in _MULTI_REGIONAL_LOCATIONS
          and not self.custom_base_url
      ):
        self._http_options.base_url = (
            f'https://aiplatform.{self.location}.rep.googleapis.com/'
        )
      elif (
          self.custom_base_url
          and not self.custom_base_url.endswith('.googleapis.com')
      ) and not ((project and location) or api_key):
        # Avoid setting default base url and api version if base_url provided.
        # API gateway proxy can use the auth in custom headers, not url.
        # Enable custom url if auth is not sufficient.
        self._http_options.base_url = self.custom_base_url
        # Clear project and location if base_url is provided.
        self.project = None
        self.location = None
      else:
        self._http_options.base_url = (
            f'https://{self.location}-aiplatform.googleapis.com/'
        )
      env_api_version = os.environ.get('GOOGLE_GENAI_API_VERSION', None)
      self._http_options.api_version = (
          'v1beta1'
          if not env_api_version or env_api_version == 'beta'
          else env_api_version
      )
    else:  # Implicit initialization or missing arguments.
      if not self.api_key:
        raise ValueError(
            'No API key was provided. Please pass a valid API key. Learn how to'
            ' create an API key at'
            ' https://aistudio.google.com/docs/api-key.'
        )
      self._http_options.base_url = 'https://generativelanguage.googleapis.com/'
      env_api_version = os.environ.get('GOOGLE_GENAI_API_VERSION', None)
      self._http_options.api_version = (
          'v1beta'
          if env_api_version == 'beta'
          else (env_api_version or GOOGLE_AI_API_DEFAULT_VERSION)
      )
    self.is_default_api_version: bool = (
        validated_http_options.api_version is None and not env_api_version
    )
    # Default options for both clients.
    self._http_options.headers = {'Content-Type': 'application/json'}
    if self.api_key:
      if (
          not api_key
          and os.environ.get('GOOGLE_API_KEY')
          and os.environ.get('GEMINI_API_KEY')
      ):
        logger.warning(
            'Both GOOGLE_API_KEY and GEMINI_API_KEY are set. Using'
            ' GOOGLE_API_KEY.'
        )
      self.api_key = self.api_key.strip()
      if self._http_options.headers is not None:
        self._http_options.headers['x-goog-api-key'] = self.api_key
    # Update the http options with the user provided http options.
    if http_options:
      self._http_options = patch_http_options(
          self._http_options, validated_http_options
      )
    else:
      if self._http_options.headers is not None:
        append_library_version_headers(self._http_options.headers)

    sync_client_cls, async_client_cls = _get_http_client_classes(
        self._http_options
    )

    if (
        self._http_options.httpx_client
        and self._http_options.httpx_async_client
    ):
      client_args: _common.StringDict = {}
      async_client_args: _common.StringDict = {}
    else:
      client_args, async_client_args = self._ensure_httpx_ssl_ctx(
          self._http_options,
          vertexai=bool(self.vertexai),
      )
    self._async_httpx_client_args = async_client_args
    self._authorized_session: Optional['AuthorizedSession'] = None

    if self._http_options.httpx_client:
      self._httpx_client = self._http_options.httpx_client
    else:
      self._httpx_client = sync_client_cls(**client_args)

    if self._use_google_auth_async():
      self._async_httpx_client = None
    elif self._http_options.httpx_async_client:
      self._async_httpx_client = self._http_options.httpx_async_client
    else:
      self._async_httpx_client = async_client_cls(**async_client_args)

    # Initialize the aiohttp client sessions.
    self._aiohttp_sessions: dict[Any, Any] = {}
    if self._use_aiohttp():
      try:
        # pylint: disable=g-import-not-at-top,unused-import,redefined-outer-name
        import aiohttp
        # pylint: enable=g-import-not-at-top,unused-import,redefined-outer-name
        # Do it once at the genai.Client level. Share among all requests.
        self._async_client_session_request_args = (
            self._ensure_aiohttp_ssl_ctx(
                self._http_options,
                vertexai=bool(self.vertexai),
            )
        )
        if self._use_google_auth_async():
          self._async_client_session_request_args['ssl'] = True  # type: ignore[no-untyped-call]
          self._async_client_session_request_args['max_allowed_time'] = float(
              'inf'
          ) if self._http_options.timeout is None else float(
              self._http_options.timeout
          )
          self._async_client_session_request_args['total_attempts'] = 1
      except ImportError:
        pass

    retry_kwargs = retry_args(self._http_options.retry_options)
    self._websocket_ssl_ctx = self._ensure_websocket_ssl_ctx(
        self._http_options,
        vertexai=bool(self.vertexai),
    )
    # Each transport switches to the mTLS endpoint only when its own SSL
    # context carries the default client certificate, unless overridden by
    # GOOGLE_API_USE_MTLS_ENDPOINT. A caller-supplied aiohttp_client still uses
    # the per-request `ssl` argument, so it does not opt out.
    self._httpx_use_mtls_endpoint = self._use_mtls_endpoint(
        client_cert_loaded=not self._http_options.httpx_client
        and _has_client_cert(client_args.get('verify'))
    )
    self._async_httpx_use_mtls_endpoint = self._use_mtls_endpoint(
        client_cert_loaded=not self._http_options.httpx_async_client
        and _has_client_cert(async_client_args.get('verify'))
    )
    self._aiohttp_use_mtls_endpoint = self._use_mtls_endpoint(
        client_cert_loaded=_has_client_cert(
            getattr(self, '_async_client_session_request_args', {}).get('ssl')
        )
    )
    self._websocket_use_mtls_endpoint = self._use_mtls_endpoint(
        client_cert_loaded=_has_client_cert(self._websocket_ssl_ctx.get('ssl'))
    )
    self._retry = tenacity.Retrying(**retry_kwargs)
    self._async_retry = tenacity.AsyncRetrying(**retry_kwargs)

  def _use_google_auth_sync(self) -> bool:
    if not hasattr(mtls, 'should_use_client_cert'):
      return False
    return bool(
        self.vertexai
        and mtls.should_use_client_cert()  # type: ignore[no-untyped-call]
        and mtls.has_default_client_cert_source()  # type: ignore[no-untyped-call]
        and not (
            self._http_options.httpx_client or self._http_options.client_args
        )
    )

  def _use_mtls_endpoint(self, client_cert_loaded: bool) -> bool:
    """Returns whether a transport should send requests to the mTLS endpoint.

    Certificate-bound access tokens are only accepted on `mtls.googleapis.com`,
    so a transport that presents the client certificate must also switch to
    the mTLS endpoint.

    Args:
      client_cert_loaded: Whether the transport's SSL context has the default
        client certificate loaded.
    """
    if not self.vertexai:
      return False
    should_use_mtls_endpoint = getattr(mtls, 'should_use_mtls_endpoint', None)
    if should_use_mtls_endpoint is None:
      return client_cert_loaded
    try:
      return bool(
          should_use_mtls_endpoint(client_cert_available=client_cert_loaded)
      )
    except auth_exceptions.MutualTLSChannelError as e:
      logger.warning('Failed to determine whether to use mTLS endpoint: %s', e)
      return client_cert_loaded

  def _use_google_auth_async(self) -> bool:
    try:
      import importlib
      # Use dynamic import to avoid mypy issues in environments where it's missing.
      aio_creds_module = importlib.import_module('google.auth.aio.credentials')
      _ = aio_creds_module.Credentials
      has_google_auth_aio = True
    except (ImportError, AttributeError):
      has_google_auth_aio = False

    return bool(
        has_aiohttp
        and has_google_auth_aio
        and self.vertexai
        and hasattr(mtls, 'should_use_client_cert')
        and mtls.should_use_client_cert()  # type: ignore[no-untyped-call]
        and mtls.has_default_client_cert_source()  # type: ignore[no-untyped-call]
        and not self._http_options.httpx_async_client
        and not self._http_options.aiohttp_client
        and not (self._http_options.async_client_args or {}).get('ssl')
    )

  def _is_session_closed(self, session: Any) -> bool:
    """Returns True if the session is closed."""
    if hasattr(session, 'closed'):
      return bool(session.closed)
    # For AsyncAuthorizedSession
    if hasattr(session, '_auth_request') and hasattr(
        session._auth_request, '_closed'
    ):
      return bool(session._auth_request._closed)
    return False

  @staticmethod
  def _discard_closed_loop_entries(entries: dict[Any, Any]) -> None:
    """Drops entries of a loop-keyed cache whose event loop has been closed.

    Servers that run every request on a fresh loop (ADK's sync `Runner.run()`,
    used by Agent Engine, calls `asyncio.run()` per request) would otherwise
    grow these caches without bound, pinning one aiohttp session, connector and
    set of sockets per request served. A session on a closed loop cannot be
    awaited shut, but dropping the last reference to it lets the garbage
    collector release the connector and its sockets.
    """
    for loop in [loop for loop in entries if loop.is_closed()]:
      del entries[loop]

  @property
  def _aiohttp_session(
      self,
  ) -> Optional[Any]:
    """Returns the aiohttp client session for the current loop (for backward compatibility)."""
    if self._http_options.aiohttp_client:
      return self._http_options.aiohttp_client
    try:
      loop = asyncio.get_running_loop()
      return self._aiohttp_sessions.get(loop)
    except RuntimeError:
      return None

  async def _get_aiohttp_session(
      self,
  ) -> Any:
    """Returns the aiohttp client session."""
    if self._http_options.aiohttp_client:
      return self._http_options.aiohttp_client

    loop = asyncio.get_running_loop()

    with self._sync_auth_lock:
      self._discard_closed_loop_entries(self._aiohttp_sessions)
      session = self._aiohttp_sessions.get(loop)
      if session is not None and self._is_session_closed(session):
        session = None

    if session is None:
      if self._use_google_auth_async():
        try:
          import importlib
          # Use dynamic import to avoid mypy issues in environments where it's missing.
          AsyncCredentials = importlib.import_module('google.auth.aio.credentials').Credentials
          AsyncAuthorizedSession = importlib.import_module('google.auth.aio.transport.sessions').AsyncAuthorizedSession

          class _RefreshableAsyncCredentials(AsyncCredentials):  # type: ignore[misc, valid-type]
            """Adapter to use the client's sync credentials in an AsyncAuthorizedSession."""

            def __init__(self, client: 'BaseApiClient'):
              super().__init__()  # type: ignore[no-untyped-call]
              self._client = client

            async def before_request(
                self,
                request: Any,
                method: str,
                url: str,
                headers: dict[str, str],
            ) -> None:
              token = await self._client._async_access_token()
              headers['Authorization'] = f'Bearer {token}'
              if (
                  self._client._credentials
                  and self._client._credentials.quota_project_id
              ):
                headers['x-goog-user-project'] = (
                    self._client._credentials.quota_project_id
                )

            @property
            def valid(self) -> bool:
              if not self._client._credentials:
                return False
              return not self._client._credentials.expired

          session = AsyncAuthorizedSession(_RefreshableAsyncCredentials(self))  # type: ignore[no-untyped-call,assignment]
        except ImportError:
          pass
      else:
        # Initialize the aiohttp client session if it's not set up.
        class AiohttpClientSession(aiohttp.ClientSession):  # type: ignore[misc]

          def __del__(self, _warnings: Any = warnings) -> None:
            if not self.closed:
              context = {
                  'client_session': self,
                  'message': 'Unclosed client session',
              }
              if self._source_traceback is not None:
                context['source_traceback'] = self._source_traceback
              # Remove this self._loop.call_exception_handler(context)

        class AiohttpTCPConnector(aiohttp.TCPConnector):  # type: ignore[misc]

          def __del__(self, _warnings: Any = warnings) -> None:
            if self._closed:
              return
            if not self._conns:
              return
            conns = [repr(c) for c in self._conns.values()]
            # After v3.13.2, it may change to self._close_immediately()
            self._close()
            context = {
                'connector': self,
                'connections': conns,
                'message': 'Unclosed connector',
            }
            if self._source_traceback is not None:
              context['source_traceback'] = self._source_traceback
            # Remove this self._loop.call_exception_handler(context)

        session = AiohttpClientSession(
            connector=AiohttpTCPConnector(limit=0),
            trust_env=True,
            read_bufsize=READ_BUFFER_SIZE,
        )

      if session:
        with self._sync_auth_lock:
          self._aiohttp_sessions[loop] = session

    return session  # type: ignore[return-value]

  @staticmethod
  def _ensure_httpx_ssl_ctx(
      options: HttpOptions,
      vertexai: bool = False,
      client_cls: Optional[type[Any]] = None,
      async_client_cls: Optional[type[Any]] = None,
  ) -> Tuple[_common.StringDict, _common.StringDict]:
    """Ensures the SSL context is present in the HTTPX client args.

    Creates a default SSL context if one is not provided.

    Args:
      options: The http options to check for SSL context.
      vertexai: Whether Vertex AI is enabled.
      client_cls: The client class to inspect parameters for sync client args (default: httpx.Client or httpx2.Client).
      async_client_cls: The client class to inspect parameters for async client args (default: httpx.AsyncClient or httpx2.AsyncClient).

    Returns:
      A tuple of sync/async httpx client args.
    """

    verify = 'verify'
    args = options.client_args
    async_args = options.async_client_args
    ctx = (
        args.get(verify)
        if args
        else None or async_args.get(verify)
        if async_args
        else None
    )

    default_sync_cls, default_async_cls = _get_http_client_classes(options)
    sync_cls = client_cls or default_sync_cls
    async_cls = async_client_cls or default_async_cls

    use_httpx2 = httpx2 is not None and (
        (
            sync_cls is not None
            and isinstance(getattr(httpx2, 'Client', None), type)
            and issubclass(sync_cls, httpx2.Client)
        )
        or (
            async_cls is not None
            and isinstance(getattr(httpx2, 'AsyncClient', None), type)
            and issubclass(async_cls, httpx2.AsyncClient)
        )
    )

    if ctx is None:
      # Initialize the SSL context for the httpx/httpx2 client.
      # Unlike requests, the httpx package does not automatically pull in the
      # environment variables SSL_CERT_FILE or SSL_CERT_DIR. They need to be
      # enabled explicitly. When using httpx2 without SSL_CERT_FILE or
      # SSL_CERT_DIR, delegate to httpx2.create_ssl_context(), which uses
      # truststore (OS native trust store).
      if vertexai:
        ctx = _get_client_cert_ssl_ctx()

      if ctx is None:
        if use_httpx2:
          if os.environ.get('SSL_CERT_FILE') or os.environ.get('SSL_CERT_DIR'):
            ctx = ssl.create_default_context(
                cafile=os.environ.get('SSL_CERT_FILE'),
                capath=os.environ.get('SSL_CERT_DIR'),
            )
          else:
            ctx = httpx2.create_ssl_context()
        else:
          ctx = ssl.create_default_context(
              cafile=os.environ.get('SSL_CERT_FILE') or certifi.where(),
              capath=os.environ.get('SSL_CERT_DIR'),
          )

    def _maybe_set(
        raw_args: Optional[_common.StringDict],
        ctx: ssl.SSLContext,
        target_cls: Optional[type[Any]] = None,
    ) -> _common.StringDict:
      """Sets the SSL context in the client args if not set.

      Does not override the SSL context if it is already set.

      Args:
        raw_args: The client args to check for SSL context.
        ctx: The SSL context to set.
        target_cls: The client class whose __init__ parameters are allowed.

      Returns:
        The client args with the SSL context included.
      """
      args = (raw_args or {}).copy()
      if not args.get(verify):
        args[verify] = ctx
      if 'timeout' not in args:
        args['timeout'] = None
      if target_cls is not None:
        for cls in getattr(target_cls, '__mro__', [target_cls]):
          if cls is object:
            continue
          try:
            allowed_params = inspect.signature(cls.__init__).parameters
          except (ValueError, TypeError):
            continue
          has_var_keyword = any(
              p.kind == inspect.Parameter.VAR_KEYWORD
              for p in allowed_params.values()
          )
          if not has_var_keyword:
            for key in list(args.keys()):
              if key not in allowed_params:
                del args[key]
            break
      return args

    return (
        _maybe_set(args, ctx, sync_cls),
        _maybe_set(async_args, ctx, async_cls),
    )

  @staticmethod
  def _ensure_aiohttp_ssl_ctx(
      options: HttpOptions,
      vertexai: bool = False,
  ) -> _common.StringDict:
    """Ensures the SSL context is present in the async client args.

    Creates a default SSL context if one is not provided.

    Args:
      options: The http options to check for SSL context.
      vertexai: Whether Vertex AI is enabled.

    Returns:
      An async aiohttp ClientSession._request args.
    """
    verify = 'ssl'  # keep it consistent with aiohttp.
    async_args = options.async_client_args
    ctx = async_args.get(verify) if async_args else None

    if ctx is None:
      if vertexai:
        ctx = _get_client_cert_ssl_ctx()

      if ctx is None:
        ctx = ssl.create_default_context(
            cafile=os.environ.get('SSL_CERT_FILE') or certifi.where(),
            capath=os.environ.get('SSL_CERT_DIR'),
        )

    def _maybe_set(
        args: Optional[_common.StringDict],
        ctx: ssl.SSLContext,
    ) -> _common.StringDict:
      """Sets the SSL context in the client args if not set.

      Does not override the SSL context if it is already set.

      Args:
        args: The client args to to check for SSL context.
        ctx: The SSL context to set.

      Returns:
        The client args with the SSL context included.
      """
      if not args or not args.get(verify):
        args = (args or {}).copy()
        args[verify] = ctx
      # Drop the args that isn't in the aiohttp RequestOptions.
      copied_args = args.copy()
      for key in copied_args.copy():
        if (
            key
            not in inspect.signature(aiohttp.ClientSession._request).parameters
        ):
          del copied_args[key]
      return copied_args

    return _maybe_set(async_args, ctx)

  @staticmethod
  def _ensure_websocket_ssl_ctx(
      options: HttpOptions,
      vertexai: bool = False,
  ) -> _common.StringDict:
    """Ensures the SSL context is present in the async client args.

    Creates a default SSL context if one is not provided.

    Args:
      options: The http options to check for SSL context.
      vertexai: Whether Vertex AI is enabled.

    Returns:
      An async aiohttp ClientSession._request args.
    """

    verify = 'ssl'  # keep it consistent with httpx.
    async_args = options.async_client_args
    ctx = async_args.get(verify) if async_args else None

    if ctx is None:
      # Initialize the SSL context for the httpx client.
      # Unlike requests, the aiohttp package does not automatically pull in the
      # environment variables SSL_CERT_FILE or SSL_CERT_DIR. They need to be
      # enabled explicitly. Instead of 'verify' at client level in httpx,
      # aiohttp uses 'ssl' at request level.
      if vertexai:
        ctx = _get_client_cert_ssl_ctx()

      if ctx is None:
        ctx = ssl.create_default_context(
            cafile=os.environ.get('SSL_CERT_FILE') or certifi.where(),
            capath=os.environ.get('SSL_CERT_DIR'),
        )

    def _maybe_set(
        args: Optional[_common.StringDict],
        ctx: ssl.SSLContext,
    ) -> _common.StringDict:
      """Sets the SSL context in the client args if not set.

      Does not override the SSL context if it is already set.

      Args:
        args: The client args to to check for SSL context.
        ctx: The SSL context to set.

      Returns:
        The client args with the SSL context included.
      """
      if not args or not args.get(verify):
        args = (args or {}).copy()
        args[verify] = ctx
      # Drop the args that isn't in the aiohttp RequestOptions.
      copied_args = args.copy()
      for key in copied_args.copy():
        if key not in inspect.signature(ws_connect).parameters and key != 'ssl':
          del copied_args[key]
      return copied_args

    return _maybe_set(async_args, ctx)

  def _use_aiohttp(self) -> bool:
    # If the instantiator has passed a custom transport, they want httpx not
    # aiohttp.
    return (
        has_aiohttp
        and (self._http_options.async_client_args or {}).get('transport')
        is None
        and (self._http_options.httpx_async_client is None)
    )

  def _httpx_url(self, url: str, *, is_async: bool) -> str:
    """Returns the URL to send a request to with the httpx client."""
    use_mtls_endpoint = (
        self._async_httpx_use_mtls_endpoint
        if is_async
        else self._httpx_use_mtls_endpoint
    )
    return to_mtls_url(url) if use_mtls_endpoint else url

  def _websocket_base_url(
      self, http_options: Optional[HttpOptions] = None
  ) -> str:
    """Returns the base URL for websocket connections.

    Args:
      http_options: The http options of the connection. Defaults to the
        client's.
    """
    http_options = http_options or self._http_options
    has_sufficient_auth = (self.project and self.location) or self.api_key
    if self.custom_base_url and not has_sufficient_auth:
      # API gateway proxy can use the auth in custom headers, not url.
      # Enable custom url if auth is not sufficient.
      return http_options.base_url or self.custom_base_url
    url_parts = urlparse(http_options.base_url)
    url = url_parts._replace(scheme='wss').geturl()  # type: ignore[arg-type]
    if self._websocket_use_mtls_endpoint:
      url = to_mtls_url(url)  # type: ignore[arg-type]
    return url  # type: ignore[return-value]

  def _access_token(self) -> str:
    """Retrieves the access token for the credentials."""
    with self._sync_auth_lock:
      if not self._credentials:
        self._credentials, project = load_auth(project=self.project)
        if not self.project:
          self.project = project

      if self._credentials:
        return get_token_from_credentials(self, self._credentials)  # type: ignore[no-any-return]
      else:
        raise RuntimeError('Could not resolve API token from the environment')

  async def _get_async_auth_lock(self) -> asyncio.Lock:
    """Lazily initializes and returns an asyncio.Lock for async authentication.

    This method ensures that a single `asyncio.Lock` instance is created and
    shared among all asynchronous operations that require authentication
    within the same event loop.
    """
    loop = asyncio.get_running_loop()
    with self._sync_auth_lock:
      self._discard_closed_loop_entries(self._async_auth_locks)
      if loop not in self._async_auth_locks:
        self._async_auth_locks[loop] = asyncio.Lock()
      return self._async_auth_locks[loop]

  async def _async_access_token(self) -> Union[str, Any]:
    """Retrieves the access token for the credentials asynchronously."""
    if not self._credentials:
      async_auth_lock = await self._get_async_auth_lock()
      async with async_auth_lock:
        # This ensures that only one coroutine can execute the auth logic at a
        # time for thread safety.
        if not self._credentials:
          # Double check that the credentials are not set before loading them.
          self._credentials, project = await asyncio.to_thread(
              load_auth, project=self.project
          )
          if not self.project:
            self.project = project

    if self._credentials:
      return await async_get_token_from_credentials(
          self,
          self._credentials
      )  # type: ignore[no-any-return]
    else:
      raise RuntimeError('Could not resolve API token from the environment')

  def _build_request(
      self,
      http_method: str,
      path: str,
      request_dict: dict[str, object],
      http_options: Optional[HttpOptionsOrDict] = None,
  ) -> HttpRequest:
    # Remove all special dict keys such as _url and _query.
    keys_to_delete = [key for key in request_dict.keys() if key.startswith('_')]
    for key in keys_to_delete:
      del request_dict[key]
    # patch the http options with the user provided settings.
    if http_options:
      if isinstance(http_options, HttpOptions):
        patched_http_options = patch_http_options(
            self._http_options,
            http_options,
        )
      else:
        patched_http_options = patch_http_options(
            self._http_options, HttpOptions.model_validate(http_options)
        )
    else:
      patched_http_options = self._http_options
    # Skip adding project and locations when getting Vertex AI base models.
    query_vertex_base_models = False
    if (
        self.vertexai
        and http_method == 'get'
        and path.startswith('publishers/')
    ):
      query_vertex_base_models = True
    if (
        self.vertexai
        and not path.startswith('projects/')
        and not query_vertex_base_models
        and (self.project or self.location)
        and not (
            self.custom_base_url
            and patched_http_options.base_url_resource_scope
            == ResourceScope.COLLECTION
        )
    ):
      path = f'projects/{self.project}/locations/{self.location}/' + path

    if _API_VERSION_PLACEHOLDER in path:
      versioned_path = _resolve_api_version_in_path(
          path, patched_http_options.api_version
      )
      # The COLLECTION branches below use `path` as is: with a COLLECTION-scoped
      # base_url, the base_url already carries the version.
      path = _resolve_api_version_in_path(path, None)
    elif patched_http_options.api_version is None:
      versioned_path = f'/{path}'
    else:
      versioned_path = f'{patched_http_options.api_version}/{path}'

    if (
        patched_http_options.base_url is None
        or not patched_http_options.base_url
    ):
      raise ValueError('Base URL must be set.')
    else:
      base_url = patched_http_options.base_url

    if (
        hasattr(patched_http_options, 'extra_body')
        and patched_http_options.extra_body
    ):
      _common.recursive_dict_update(
          request_dict, patched_http_options.extra_body
      )
    url = base_url
    if (
        not self.custom_base_url
        or (self.project and self.location)
        or self.api_key
    ):
      if (
          patched_http_options.base_url_resource_scope
          == ResourceScope.COLLECTION
      ):
        url = join_url_path(base_url, path)
      else:
        url = join_url_path(
            base_url,
            versioned_path,
        )
    elif(
        self.custom_base_url
        and patched_http_options.base_url_resource_scope == ResourceScope.COLLECTION
    ):
      url = join_url_path(base_url, path)

    if self.api_key and self.api_key.startswith('auth_tokens/'):
      raise EphemeralTokenAPIKeyError(
          'Ephemeral tokens can only be used with the live API.'
      )

    timeout_in_seconds = get_timeout_in_seconds(patched_http_options.timeout)

    if patched_http_options.headers is None:
      raise ValueError('Request headers must be set.')
    # Copy so per-request headers do not become client defaults.
    headers = dict(patched_http_options.headers)
    populate_server_timeout_header(headers, timeout_in_seconds)
    return HttpRequest(
        method=http_method,
        url=url,
        headers=headers,
        data=request_dict,
        timeout=timeout_in_seconds,
    )

  def _request_once(
      self,
      http_request: HttpRequest,
      stream: bool = False,
  ) -> HttpResponse:
    data: Optional[Union[str, bytes]] = None
    # If using proj/location, fetch ADC
    if self.vertexai and (self.project or self.location) and not self.api_key:
      http_request.headers['Authorization'] = f'Bearer {self._access_token()}'
      if self._credentials and self._credentials.quota_project_id:
        http_request.headers['x-goog-user-project'] = (
            self._credentials.quota_project_id
        )
      data = json.dumps(http_request.data) if http_request.data else None
    else:
      if http_request.data:
        if not isinstance(http_request.data, bytes):
          data = json.dumps(http_request.data) if http_request.data else None
        else:
          data = http_request.data

    if self._use_google_auth_sync():
      url = str(http_request.url)
      if self._authorized_session is None:
        from google.auth.transport.requests import AuthorizedSession  # pylint: disable=g-import-not-at-top

        self._authorized_session = AuthorizedSession(  # type: ignore[no-untyped-call]
            self._credentials,
            max_refresh_attempts=1,
        )
        client_cert_source = mtls.default_client_cert_source()  # type: ignore[no-untyped-call]
        self._authorized_session.configure_mtls_channel(
            client_cert_source
        )  # type: ignore[no-untyped-call]
      if self._use_mtls_endpoint(
          client_cert_loaded=bool(self._authorized_session._is_mtls)
      ):
        url = to_mtls_url(url)
      response = self._authorized_session.request(  # type: ignore[no-untyped-call]
          method=http_request.method.upper(),
          url=url,
          data=data,
          headers=http_request.headers,
          timeout=http_request.timeout,
          stream=stream,
      )
      _ensure_requests_utf8_default(response)
    else:
      httpx_request = self._httpx_client.build_request(  # type: ignore[union-attr]
          method=http_request.method,
          url=self._httpx_url(http_request.url, is_async=False),
          content=data,
          headers=http_request.headers,
          timeout=http_request.timeout,
      )
      response = self._httpx_client.send(httpx_request, stream=stream)  # type: ignore[union-attr, arg-type]
    errors.APIError.raise_for_response(response)
    return HttpResponse(
        response.headers, response if stream else [response.text]
    )

  def _request(
      self,
      http_request: HttpRequest,
      http_options: Optional[HttpOptionsOrDict] = None,
      stream: bool = False,
  ) -> HttpResponse:
    if http_options:
      parameter_model = (
          HttpOptions(**http_options)
          if isinstance(http_options, dict)
          else http_options
      )
      # Support per request retry options.
      if parameter_model.retry_options:
        retry_kwargs = retry_args(parameter_model.retry_options)
        retry = tenacity.Retrying(**retry_kwargs)
        return retry(self._request_once, http_request, stream)  # type: ignore[no-any-return]

    return self._retry(self._request_once, http_request, stream)  # type: ignore[no-any-return]

  async def _async_request_once(
      self,
      http_request: HttpRequest,
      stream: bool = False,
      *,
      implicit_retry: bool = True,
  ) -> HttpResponse:
    data: Optional[bytes] = None

    # If using proj/location, fetch ADC
    if self.vertexai and (self.project or self.location) and not self.api_key:
      http_request.headers['Authorization'] = (
          f'Bearer {await self._async_access_token()}'
      )
      if self._credentials and self._credentials.quota_project_id:
        http_request.headers['x-goog-user-project'] = (
            self._credentials.quota_project_id
        )
    if http_request.data:
      if not isinstance(http_request.data, bytes):
        data = json.dumps(http_request.data).encode('utf-8')
      else:
        data = http_request.data

    if stream:
      if self._use_aiohttp():
        session = await self._get_aiohttp_session()  # type: ignore[assignment]
        url = http_request.url
        if self._use_google_auth_async():
          client_cert_source = mtls.default_client_cert_source()  # type: ignore[no-untyped-call]
          await session.configure_mtls_channel(  # type: ignore[union-attr]
              client_cert_source
          )
          if self._use_mtls_endpoint(
              client_cert_loaded=bool(session._is_mtls)  # type: ignore[union-attr]
          ):
            url = to_mtls_url(url)
        elif self._aiohttp_use_mtls_endpoint:
          url = to_mtls_url(url)
        try:
          response = await session.request(  # type: ignore[union-attr]
              method=http_request.method,
              url=url,
              headers=http_request.headers,
              data=data,
              timeout=aiohttp.ClientTimeout(total=http_request.timeout),
              **self._async_client_session_request_args,
          )
        except (
            aiohttp.ClientConnectorError,
            aiohttp.ClientConnectorDNSError,
            aiohttp.ClientOSError,
            aiohttp.ServerDisconnectedError,
            auth_exceptions.TransportError,
        ) as e:
          if not implicit_retry or self._http_options.retry_options:
            raise  # HttpRetryOptions owns retries; tenacity decides.
          await asyncio.sleep(1 + random.randint(0, 9))
          logger.info('Retrying due to aiohttp error: %s' % e)
          # Retrieve the SSL context from the session.
          self._async_client_session_request_args = (
              self._ensure_aiohttp_ssl_ctx(
                  self._http_options,
                  vertexai=bool(self.vertexai),
              )
          )
          # Instantiate a new session with the updated SSL context.
          session = await self._get_aiohttp_session()  # type: ignore[assignment]
          response = await session.request(  # type: ignore[union-attr]
              method=http_request.method,
              url=url,
              headers=http_request.headers,
              data=data,
              timeout=aiohttp.ClientTimeout(total=http_request.timeout),
              **self._async_client_session_request_args,
          )

        await errors.APIError.raise_for_async_response(response)
        if hasattr(response, '_response'):
          # Extract the underlying aiohttp.ClientResponse from the
          # AsyncAuthorizedSession Response.
          response = response._response
        return HttpResponse(response.headers, response)
      else:
        # aiohttp is not available. Fall back to httpx.
        httpx_request = self._async_httpx_client.build_request(  # type: ignore[union-attr]
            method=http_request.method,
            url=self._httpx_url(http_request.url, is_async=True),
            content=data,
            headers=http_request.headers,
            timeout=http_request.timeout,
        )
        client_response = await self._async_httpx_client.send(  # type: ignore[union-attr]
            httpx_request,  # type: ignore[arg-type]
            stream=stream,
        )
        await errors.APIError.raise_for_async_response(client_response)
        return HttpResponse(client_response.headers, client_response)
    else:
      if self._use_aiohttp():
        session = await self._get_aiohttp_session()  # type: ignore[assignment]
        url = http_request.url
        if self._use_google_auth_async():
          client_cert_source = mtls.default_client_cert_source()  # type: ignore[no-untyped-call]
          await session.configure_mtls_channel(  # type: ignore[union-attr]
              client_cert_source
          )
          if self._use_mtls_endpoint(
              client_cert_loaded=bool(session._is_mtls)  # type: ignore[union-attr]
          ):
            url = to_mtls_url(url)
        elif self._aiohttp_use_mtls_endpoint:
          url = to_mtls_url(url)
        try:
          response = await session.request(  # type: ignore[union-attr]
              method=http_request.method,
              url=url,
              headers=http_request.headers,
              data=data,
              timeout=aiohttp.ClientTimeout(total=http_request.timeout),
              **self._async_client_session_request_args,
          )
          await errors.APIError.raise_for_async_response(response)
          unwrapped_response: Any = response
          if hasattr(unwrapped_response, '_response'):
            unwrapped_response = unwrapped_response._response

          return HttpResponse(
              unwrapped_response.headers, [await unwrapped_response.text()]
          )
        except (
            aiohttp.ClientConnectorError,
            aiohttp.ClientConnectorDNSError,
            aiohttp.ClientOSError,
            aiohttp.ServerDisconnectedError,
            auth_exceptions.TransportError,
        ) as e:
          if not implicit_retry or self._http_options.retry_options:
            raise  # HttpRetryOptions owns retries; tenacity decides.
          await asyncio.sleep(1 + random.randint(0, 9))
          logger.info('Retrying due to aiohttp error: %s' % e)
          # Retrieve the SSL context from the session.
          self._async_client_session_request_args = (
              self._ensure_aiohttp_ssl_ctx(
                  self._http_options,
                  vertexai=bool(self.vertexai),
              )
          )
          # Instantiate a new session with the updated SSL context.
          session = await self._get_aiohttp_session()  # type: ignore[assignment]
          response = await session.request(  # type: ignore[union-attr]
              method=http_request.method,
              url=url,
              headers=http_request.headers,
              data=data,
              timeout=aiohttp.ClientTimeout(total=http_request.timeout),
              **self._async_client_session_request_args,
          )
          await errors.APIError.raise_for_async_response(response)
          unwrapped_retry_response: Any = response
          if hasattr(unwrapped_retry_response, '_response'):
            unwrapped_retry_response = unwrapped_retry_response._response

          return HttpResponse(
              unwrapped_retry_response.headers,
              [await unwrapped_retry_response.text()],
          )
      else:
        # aiohttp is not available. Fall back to httpx.
        client_response = await self._async_httpx_client.request(  # type: ignore[union-attr]
            method=http_request.method,
            url=self._httpx_url(http_request.url, is_async=True),
            headers=http_request.headers,
            content=data,
            timeout=http_request.timeout,
        )
        await errors.APIError.raise_for_async_response(client_response)
        return HttpResponse(client_response.headers, [client_response.text])

  async def _async_request(
      self,
      http_request: HttpRequest,
      http_options: Optional[HttpOptionsOrDict] = None,
      stream: bool = False,
  ) -> HttpResponse:
    if http_options:
      parameter_model = (
          HttpOptions(**http_options)
          if isinstance(http_options, dict)
          else http_options
      )
      # Support per request retry options.
      if parameter_model.retry_options:
        retry_kwargs = retry_args(parameter_model.retry_options)
        retry = tenacity.AsyncRetrying(**retry_kwargs)
        return await retry(  # type: ignore[no-any-return]
            self._async_request_once,
            http_request,
            stream,
            implicit_retry=False,
        )
    return await self._async_retry(  # type: ignore[no-any-return]
        self._async_request_once, http_request, stream
    )

  def get_read_only_http_options(self) -> _common.StringDict:
    if isinstance(self._http_options, BaseModel):
      copied = self._http_options.model_dump()
    else:
      copied = self._http_options
    return copied

  def request(
      self,
      http_method: str,
      path: str,
      request_dict: dict[str, object],
      http_options: Optional[HttpOptionsOrDict] = None,
  ) -> SdkHttpResponse:
    http_request = self._build_request(
        http_method, path, request_dict, http_options
    )
    response = self._request(http_request, http_options, stream=False)
    response_body = (
        response.response_stream[0] if response.response_stream else ''
    )
    return SdkHttpResponse(headers=response.headers, body=response_body)

  def request_streamed(
      self,
      http_method: str,
      path: str,
      request_dict: dict[str, object],
      http_options: Optional[HttpOptionsOrDict] = None,
  ) -> Generator[SdkHttpResponse, None, None]:
    http_request = self._build_request(
        http_method, path, request_dict, http_options
    )

    session_response = self._request(http_request, http_options, stream=True)
    for chunk in session_response.segments():
      chunk_dump = json.dumps(chunk)
      try:
        if chunk_dump.startswith('{"error":'):
          chunk_json = json.loads(chunk_dump)
          errors.APIError.raise_error(
              chunk_json.get('error', {}).get('code'),
              chunk_json,
              session_response,
          )
      except json.decoder.JSONDecodeError:
        logger.debug(
            'Failed to decode chunk that contains an error: %s' % chunk_dump
        )
        pass
      yield SdkHttpResponse(headers=session_response.headers, body=chunk_dump)

  async def async_request(
      self,
      http_method: str,
      path: str,
      request_dict: dict[str, object],
      http_options: Optional[HttpOptionsOrDict] = None,
  ) -> SdkHttpResponse:
    http_request = self._build_request(
        http_method, path, request_dict, http_options
    )

    result = await self._async_request(
        http_request=http_request, http_options=http_options, stream=False
    )
    response_body = result.response_stream[0] if result.response_stream else ''
    return SdkHttpResponse(headers=result.headers, body=response_body)

  async def async_request_streamed(
      self,
      http_method: str,
      path: str,
      request_dict: dict[str, object],
      http_options: Optional[HttpOptionsOrDict] = None,
  ) -> Any:
    http_request = self._build_request(
        http_method, path, request_dict, http_options
    )

    response = await self._async_request(
        http_request=http_request, http_options=http_options, stream=True
    )

    async def async_generator():  # type: ignore[no-untyped-def]
      async for chunk in response:
        chunk_dump = json.dumps(chunk)
        try:
          if chunk_dump.startswith('{"error":'):
            chunk_json = json.loads(chunk_dump)
            await errors.APIError.raise_error_async(
                chunk_json.get('error', {}).get('code'),
                chunk_json,
                response,
            )
        except json.decoder.JSONDecodeError:
          logger.debug(
              'Failed to decode chunk that contains an error: %s' % chunk_dump
          )
          pass
        yield SdkHttpResponse(headers=response.headers, body=chunk_dump)

    return async_generator()  # type: ignore[no-untyped-call]

  def upload_file(
      self,
      file_path: Union[str, io.IOBase],
      upload_url: str,
      upload_size: int,
      *,
      http_options: Optional[HttpOptionsOrDict] = None,
  ) -> HttpResponse:
    """Transfers a file to the given URL.

    Args:
      file_path: The full path to the file or a file like object inherited from
        io.BytesIO. If the local file path is not found, an error will be
        raised.
      upload_url: The URL to upload the file to.
      upload_size: The size of file content to be uploaded, this will have to
        match the size requested in the resumable upload request.
      http_options: The http options to use for the request.

    returns:
          The HttpResponse object from the finalize request.
    """
    if isinstance(file_path, io.IOBase):
      return self._upload_fd(
          file_path, upload_url, upload_size, http_options=http_options
      )
    else:
      with open(file_path, 'rb') as file:
        return self._upload_fd(
            file, upload_url, upload_size, http_options=http_options
        )

  def _upload_fd(
      self,
      file: io.IOBase,
      upload_url: str,
      upload_size: int,
      *,
      http_options: Optional[HttpOptionsOrDict] = None,
  ) -> HttpResponse:
    """Transfers a file to the given URL.

    Args:
      file: A file like object inherited from io.BytesIO.
      upload_url: The URL to upload the file to.
      upload_size: The size of file content to be uploaded, this will have to
        match the size requested in the resumable upload request.
      http_options: The http options to use for the request.

    returns:
          The HttpResponse object from the finalize request.
    """
    offset = 0
    http_options = http_options if http_options else self._http_options
    base_url = (
        http_options.get('base_url')
        if isinstance(http_options, dict)
        else getattr(http_options, 'base_url', None)
    )
    if base_url:
      parsed_base = urlparse(base_url)
      parsed_upload = urlparse(upload_url)
      upload_url = urlunparse(
          parsed_upload._replace(
              scheme=parsed_base.scheme, netloc=parsed_base.netloc
          )
      )

    # Upload the file in chunks
    while True:
      file_chunk = file.read(CHUNK_SIZE)
      chunk_size = 0
      if file_chunk:
        chunk_size = len(file_chunk)
      upload_command = 'upload'
      # If last chunk, finalize the upload.
      if chunk_size + offset >= upload_size:
        upload_command += ', finalize'
      timeout = (
          http_options.get('timeout')
          if isinstance(http_options, dict)
          else http_options.timeout
      )
      if timeout is None:
        # Per request timeout is not configured. Check the global timeout.
        timeout = (
            self._http_options.timeout
            if isinstance(self._http_options, dict)
            else self._http_options.timeout
        )
      timeout_in_seconds = get_timeout_in_seconds(timeout)
      user_headers = (
          http_options.get('headers', {})
          if isinstance(http_options, dict)
          else (getattr(http_options, 'headers', {}) or {})
      )
      upload_headers = dict(user_headers) if user_headers else {}
      upload_headers.update({
          'X-Goog-Upload-Command': upload_command,
          'X-Goog-Upload-Offset': str(offset),
          'Content-Length': str(chunk_size),
      })
      populate_server_timeout_header(upload_headers, timeout_in_seconds)
      retry_count = 0
      while retry_count < MAX_RETRY_COUNT:
        response = self._httpx_client.request(  # type: ignore[union-attr]
            method='POST',
            url=upload_url,
            headers=upload_headers,
            content=file_chunk,
            timeout=timeout_in_seconds,
        )
        if response.headers.get('x-goog-upload-status'):
          break
        delay_seconds = INITIAL_RETRY_DELAY * (DELAY_MULTIPLIER**retry_count)
        retry_count += 1
        time.sleep(delay_seconds)

      offset += chunk_size
      if response.headers.get('x-goog-upload-status') != 'active':
        break  # upload is complete or it has been interrupted.
      if upload_size <= offset:  # Status is not finalized.
        raise ValueError(
            f'All content has been uploaded, but the upload status is not'
            f' finalized.'
        )
    errors.APIError.raise_for_response(response)
    if response.headers.get('x-goog-upload-status') != 'final':
      raise ValueError('Failed to upload file: Upload status is not finalized.')
    return HttpResponse(response.headers, response_stream=[response.text])

  @overload
  def download_file(
      self,
      path: str,
      *,
      http_options: Optional[HttpOptionsOrDict] = None,
      destination: None = None,
      chunk_size: int = 1024 * 1024,
  ) -> bytes:
    ...

  @overload
  def download_file(
      self,
      path: str,
      *,
      http_options: Optional[HttpOptionsOrDict] = None,
      destination: Union[str, os.PathLike[str], io.IOBase],
      chunk_size: int = 1024 * 1024,
  ) -> None:
    ...

  def download_file(
      self,
      path: str,
      *,
      http_options: Optional[HttpOptionsOrDict] = None,
      destination: Optional[Union[str, os.PathLike[str], io.IOBase]] = None,
      chunk_size: int = 1024 * 1024,
  ) -> Optional[bytes]:
    """Downloads the file data.

    Args:
      path: The request path with query params.
      http_options: The http options to use for the request.
      destination: Optional local file path or writable stream.
      chunk_size: The chunk size in bytes to stream.

    Returns:
      The file bytes if destination is None, otherwise None.
    """
    if destination is not None and not isinstance(
        destination, (str, os.PathLike)
    ) and not hasattr(destination, 'write'):
      raise ValueError(
          f'Unsupported destination type: {type(destination)}. '
          'Expected str, os.PathLike, or a writable file-like object.'
      )

    http_request = self._build_request(
        'get', path=path, request_dict={}, http_options=http_options
    )

    # If using proj/location, fetch ADC
    if self.vertexai and (self.project or self.location) and not self.api_key:
      http_request.headers['Authorization'] = f'Bearer {self._access_token()}'
      if self._credentials and self._credentials.quota_project_id:
        http_request.headers['x-goog-user-project'] = (
            self._credentials.quota_project_id
        )

    data: Optional[Union[str, bytes]] = None
    if http_request.data:
      if not isinstance(http_request.data, bytes):
        data = json.dumps(http_request.data)
      else:
        data = http_request.data

    def _write_chunks(chunks: Iterator[bytes]) -> None:
      if isinstance(destination, (str, os.PathLike)):
        with open(destination, 'wb') as f:
          for chunk in chunks:
            f.write(chunk)
      elif destination is not None and hasattr(destination, 'write'):
        for chunk in chunks:
          destination.write(chunk)

    if self._use_google_auth_sync():
      url = str(http_request.url)
      if self._authorized_session is None:
        from google.auth.transport.requests import AuthorizedSession  # pylint: disable=g-import-not-at-top

        self._authorized_session = AuthorizedSession(  # type: ignore[no-untyped-call]
            self._credentials,
            max_refresh_attempts=1,
        )
        client_cert_source = mtls.default_client_cert_source()  # type: ignore[no-untyped-call]
        self._authorized_session.configure_mtls_channel(
            client_cert_source
        )  # type: ignore[no-untyped-call]
      if self._use_mtls_endpoint(
          client_cert_loaded=bool(self._authorized_session._is_mtls)
      ):
        url = to_mtls_url(url)
      if destination is not None:
        response = self._authorized_session.request(  # type: ignore[no-untyped-call]
            method=http_request.method.upper(),
            url=url,
            data=data,
            headers=http_request.headers,
            timeout=http_request.timeout,
            stream=True,
        )
        try:
          _ensure_requests_utf8_default(response)
          errors.APIError.raise_for_response(response)
          _write_chunks(response.iter_content(chunk_size=chunk_size))
        finally:
          response.close()
        return None
      else:
        response = self._authorized_session.request(  # type: ignore[no-untyped-call]
            method=http_request.method.upper(),
            url=url,
            data=data,
            headers=http_request.headers,
            timeout=http_request.timeout,
        )
        _ensure_requests_utf8_default(response)
        errors.APIError.raise_for_response(response)
        return cast(bytes, response.content)
    else:
      if destination is not None:
        httpx_request = self._httpx_client.build_request(  # type: ignore[union-attr]
            method=http_request.method,
            url=self._httpx_url(http_request.url, is_async=False),
            content=data,
            headers=http_request.headers,
            timeout=http_request.timeout,
        )
        response = self._httpx_client.send(httpx_request, stream=True)  # type: ignore[union-attr, arg-type]
        try:
          errors.APIError.raise_for_response(response)
          _write_chunks(response.iter_bytes(chunk_size=chunk_size))
        finally:
          response.close()
        return None
      else:
        response = self._httpx_client.request(  # type: ignore[union-attr]
            method=http_request.method,
            url=self._httpx_url(http_request.url, is_async=False),
            content=data,
            headers=http_request.headers,
            timeout=http_request.timeout,
        )
        errors.APIError.raise_for_response(response)
        return response.read()

  async def async_upload_file(
      self,
      file_path: Union[str, io.IOBase],
      upload_url: str,
      upload_size: int,
      *,
      http_options: Optional[HttpOptionsOrDict] = None,
  ) -> HttpResponse:
    """Transfers a file asynchronously to the given URL.

    Args:
      file_path: The full path to the file. If the local file path is not found,
        an error will be raised.
      upload_url: The URL to upload the file to.
      upload_size: The size of file content to be uploaded, this will have to
        match the size requested in the resumable upload request.
      http_options: The http options to use for the request.

    returns:
          The HttpResponse object from the finalize request.
    """
    if isinstance(file_path, io.IOBase):
      return await self._async_upload_fd(
          file_path, upload_url, upload_size, http_options=http_options
      )
    else:
      file = anyio.Path(file_path)
      fd = await file.open('rb')
      async with fd:
        return await self._async_upload_fd(
            fd, upload_url, upload_size, http_options=http_options
        )

  async def _async_upload_fd(
      self,
      file: Union[io.IOBase, anyio.AsyncFile[Any]],
      upload_url: str,
      upload_size: int,
      *,
      http_options: Optional[HttpOptionsOrDict] = None,
  ) -> HttpResponse:
    """Transfers a file asynchronously to the given URL.

    Args:
      file: A file like object inherited from io.BytesIO.
      upload_url: The URL to upload the file to.
      upload_size: The size of file content to be uploaded, this will have to
        match the size requested in the resumable upload request.
      http_options: The http options to use for the request.

    returns:
          The HttpResponse object from the finalized request.
    """
    offset = 0
    http_options = http_options if http_options else self._http_options
    base_url = (
        http_options.get('base_url')
        if isinstance(http_options, dict)
        else getattr(http_options, 'base_url', None)
    )
    if base_url:
      parsed_base = urlparse(base_url)
      parsed_upload = urlparse(upload_url)
      upload_url = urlunparse(
          parsed_upload._replace(
              scheme=parsed_base.scheme, netloc=parsed_base.netloc
          )
      )

    # Upload the file in chunks
    if self._use_aiohttp():  # pylint: disable=g-import-not-at-top
      session = await self._get_aiohttp_session()  # type: ignore[assignment]
      while True:
        if isinstance(file, io.IOBase):
          file_chunk = file.read(CHUNK_SIZE)
        else:
          file_chunk = await file.read(CHUNK_SIZE)
        chunk_size = 0
        if file_chunk:
          chunk_size = len(file_chunk)
        upload_command = 'upload'
        # If last chunk, finalize the upload.
        if chunk_size + offset >= upload_size:
          upload_command += ', finalize'
        timeout = (
            http_options.get('timeout')
             if isinstance(http_options, dict)
             else http_options.timeout
        )
        if timeout is None:
          # Per request timeout is not configured. Check the global timeout.
          timeout = (
              self._http_options.timeout
              if isinstance(self._http_options, dict)
              else self._http_options.timeout
          )
        timeout_in_seconds = get_timeout_in_seconds(timeout)
        user_headers = (
            http_options.get('headers', {})
            if isinstance(http_options, dict)
            else (getattr(http_options, 'headers', {}) or {})
        )
        upload_headers = dict(user_headers) if user_headers else {}
        upload_headers.update({
            'X-Goog-Upload-Command': upload_command,
            'X-Goog-Upload-Offset': str(offset),
            'Content-Length': str(chunk_size),
        })
        populate_server_timeout_header(upload_headers, timeout_in_seconds)

        retry_count = 0
        response = None
        while retry_count < MAX_RETRY_COUNT:
          response = await session.request(  # type: ignore[union-attr]
              method='POST',
              url=upload_url,
              data=file_chunk,
              headers=upload_headers,
              timeout=aiohttp.ClientTimeout(total=timeout_in_seconds),
          )

          if response.headers.get('X-Goog-Upload-Status'):
            break
          delay_seconds = INITIAL_RETRY_DELAY * (DELAY_MULTIPLIER**retry_count)
          retry_count += 1
          await asyncio.sleep(delay_seconds)

        offset += chunk_size
        if (
            response is not None
            and response.headers.get('X-Goog-Upload-Status') != 'active'
        ):
          break  # upload is complete or it has been interrupted.

        if upload_size <= offset:  # Status is not finalized.
          raise ValueError(
              f'All content has been uploaded, but the upload status is not'
              f' finalized.'
          )

      await errors.APIError.raise_for_async_response(response)
      if (
          response is not None
          and response.headers.get('X-Goog-Upload-Status') != 'final'
      ):
        raise ValueError(
            'Failed to upload file: Upload status is not finalized.'
        )
      return HttpResponse(
          response.headers, response_stream=[await response.text()]  # type: ignore[union-attr]
      )
    else:
      # aiohttp is not available. Fall back to httpx.
      while True:
        if isinstance(file, io.IOBase):
          file_chunk = file.read(CHUNK_SIZE)
        else:
          file_chunk = await file.read(CHUNK_SIZE)
        chunk_size = 0
        if file_chunk:
          chunk_size = len(file_chunk)
        upload_command = 'upload'
        # If last chunk, finalize the upload.
        if chunk_size + offset >= upload_size:
          upload_command += ', finalize'
        timeout = (
            http_options.get('timeout')
            if isinstance(http_options, dict)
            else http_options.timeout
        )
        if timeout is None:
          # Per request timeout is not configured. Check the global timeout.
          timeout = (
              self._http_options.timeout
              if isinstance(self._http_options, dict)
              else self._http_options.timeout
          )
        timeout_in_seconds = get_timeout_in_seconds(timeout)
        user_headers = (
            http_options.get('headers', {})
            if isinstance(http_options, dict)
            else (getattr(http_options, 'headers', {}) or {})
        )
        upload_headers = dict(user_headers) if user_headers else {}
        upload_headers.update({
            'X-Goog-Upload-Command': upload_command,
            'X-Goog-Upload-Offset': str(offset),
            'Content-Length': str(chunk_size),
        })
        populate_server_timeout_header(upload_headers, timeout_in_seconds)

        retry_count = 0
        client_response = None
        while retry_count < MAX_RETRY_COUNT:
          client_response = await self._async_httpx_client.request(  # type: ignore[union-attr]
              method='POST',
              url=upload_url,
              content=file_chunk,
              headers=upload_headers,
              timeout=timeout_in_seconds,
          )
          if (
              client_response is not None
              and client_response.headers
              and client_response.headers.get('x-goog-upload-status')
          ):
            break
          delay_seconds = INITIAL_RETRY_DELAY * (DELAY_MULTIPLIER**retry_count)
          retry_count += 1
          await asyncio.sleep(delay_seconds)

        offset += chunk_size
        if (
            client_response is not None
            and client_response.headers.get('x-goog-upload-status') != 'active'
        ):
          break  # upload is complete or it has been interrupted.

        if upload_size <= offset:  # Status is not finalized.
          raise ValueError(
              'All content has been uploaded, but the upload status is not'
              ' finalized.'
          )

      await errors.APIError.raise_for_async_response(client_response)
      if (
          client_response is not None
          and client_response.headers.get('x-goog-upload-status') != 'final'
      ):
        raise ValueError(
            'Failed to upload file: Upload status is not finalized.'
        )
      return HttpResponse(
          client_response.headers, response_stream=[client_response.text]
      )

  @overload
  async def async_download_file(
      self,
      path: str,
      *,
      http_options: Optional[HttpOptionsOrDict] = None,
      destination: None = None,
      chunk_size: int = 1024 * 1024,
  ) -> bytes:
    ...

  @overload
  async def async_download_file(
      self,
      path: str,
      *,
      http_options: Optional[HttpOptionsOrDict] = None,
      destination: Union[str, os.PathLike[str], io.IOBase],
      chunk_size: int = 1024 * 1024,
  ) -> None:
    ...

  async def async_download_file(
      self,
      path: str,
      *,
      http_options: Optional[HttpOptionsOrDict] = None,
      destination: Optional[Union[str, os.PathLike[str], io.IOBase]] = None,
      chunk_size: int = 1024 * 1024,
  ) -> Optional[bytes]:
    """Downloads the file data asynchronously.

    Args:
      path: The request path with query params.
      http_options: The http options to use for the request.
      destination: Optional local file path or writable stream.
      chunk_size: The chunk size in bytes to stream.

    Returns:
      The file bytes if destination is None, otherwise None.
    """
    if destination is not None and not isinstance(
        destination, (str, os.PathLike)
    ) and not hasattr(destination, 'write'):
      raise ValueError(
          f'Unsupported destination type: {type(destination)}. '
          'Expected str, os.PathLike, or a writable file-like object.'
      )

    http_request = self._build_request(
        'get', path=path, request_dict={}, http_options=http_options
    )

    # If using proj/location, fetch ADC
    if self.vertexai and (self.project or self.location) and not self.api_key:
      http_request.headers['Authorization'] = (
          f'Bearer {await self._async_access_token()}'
      )
      if self._credentials and self._credentials.quota_project_id:
        http_request.headers['x-goog-user-project'] = (
            self._credentials.quota_project_id
        )

    data: Optional[bytes] = None
    if http_request.data:
      if not isinstance(http_request.data, bytes):
        data = json.dumps(http_request.data).encode('utf-8')
      else:
        data = http_request.data

    async def _write_chunks(chunks: AsyncIterator[bytes]) -> None:
      if isinstance(destination, (str, os.PathLike)):
        with open(destination, 'wb') as f:
          async for chunk in chunks:
            f.write(chunk)
      elif destination is not None and hasattr(destination, 'write'):
        async for chunk in chunks:
          res = destination.write(chunk)
          if inspect.isawaitable(res):
            await res

    if self._use_aiohttp():
      session = await self._get_aiohttp_session()  # type: ignore[assignment]
      url = http_request.url
      if self._use_google_auth_async():
        client_cert_source = mtls.default_client_cert_source()  # type: ignore[no-untyped-call]
        await session.configure_mtls_channel(  # type: ignore[union-attr]
            client_cert_source
        )
        if self._use_mtls_endpoint(
            client_cert_loaded=bool(session._is_mtls)  # type: ignore[union-attr]
        ):
          url = to_mtls_url(url)
      elif self._aiohttp_use_mtls_endpoint:
        url = to_mtls_url(url)
      response = await session.request(  # type: ignore[union-attr]
          method=http_request.method,
          url=url,
          headers=http_request.headers,
          data=data,
          timeout=aiohttp.ClientTimeout(total=http_request.timeout),
          **self._async_client_session_request_args,
      )
      if destination is not None:
        try:
          await errors.APIError.raise_for_async_response(response)
          if hasattr(response, '_response'):
            raw_response = response._response
          else:
            raw_response = response
          await _write_chunks(raw_response.content.iter_chunked(chunk_size))
        finally:
          response.close()
        return None
      else:
        try:
          await errors.APIError.raise_for_async_response(response)
          return cast(bytes, await response.read())
        finally:
          response.close()
    else:
      # aiohttp is not available. Fall back to httpx.
      if destination is not None:
        httpx_request = self._async_httpx_client.build_request(  # type: ignore[union-attr]
            method=http_request.method,
            url=self._httpx_url(http_request.url, is_async=True),
            content=data,
            headers=http_request.headers,
            timeout=http_request.timeout,
        )
        client_response = await self._async_httpx_client.send(  # type: ignore[union-attr]
            httpx_request,  # type: ignore[arg-type]
            stream=True,
        )
        try:
          await errors.APIError.raise_for_async_response(client_response)
          await _write_chunks(
              client_response.aiter_bytes(chunk_size=chunk_size)
          )
        finally:
          await client_response.aclose()
        return None
      else:
        client_response = await self._async_httpx_client.request(  # type: ignore[union-attr]
            method=http_request.method,
            url=self._httpx_url(http_request.url, is_async=True),
            headers=http_request.headers,
            content=data,
            timeout=http_request.timeout,
        )
        await errors.APIError.raise_for_async_response(client_response)
        return client_response.read()

  # This method does nothing in the real api client. It is used in the
  # replay_api_client to verify the response from the SDK method matches the
  # recorded response.
  def _verify_response(self, response_model: _common.BaseModel) -> None:
    pass

  def close(self) -> None:
    """Closes the API client."""
    # Let users close the custom client explicitly by themselves. Otherwise,
    # close the client when the object is garbage collected.
    if not self._http_options.httpx_client and self._httpx_client:
      self._httpx_client.close()
    if self._authorized_session:
      self._authorized_session.close()  # type: ignore[no-untyped-call]

  async def aclose(self) -> None:
    """Closes the API async client."""
    # Let users close the custom client explicitly by themselves. Otherwise,
    # close the client when the object is garbage collected.
    if not self._http_options.httpx_async_client and self._async_httpx_client:
      await self._async_httpx_client.aclose()
    if self._aiohttp_sessions and not self._http_options.aiohttp_client:
      try:
        current_loop = asyncio.get_running_loop()
      except RuntimeError:
        current_loop = None

      for loop, session in list(self._aiohttp_sessions.items()):
        if loop == current_loop:
          await session.close()
        elif loop.is_running():
          try:
            asyncio.run_coroutine_threadsafe(session.close(), loop)
          except RuntimeError:
            pass  # Handle case where the loop was closed during the call

  def _async_resources_are_closed(self) -> bool:
    """Returns True when no async resource needs an awaited close."""
    if (
        self._async_httpx_client is not None
        and not self._http_options.httpx_async_client
        and not self._async_httpx_client.is_closed
    ):
      return False
    if self._aiohttp_sessions and not self._http_options.aiohttp_client:
      for session in self._aiohttp_sessions.values():
        if not self._is_session_closed(session):
          return False
    return True

  def __del__(self) -> None:
    """Closes the API client when the object is garbage collected.

    ADK uses this client so cannot rely on the genai.[Async]Client.__del__
    for cleanup.
    """

    try:
      if not self._http_options.httpx_client:
        self.close()
    except Exception:  # pylint: disable=broad-except
      pass

    try:
      if self._async_resources_are_closed():
        return
      asyncio.get_running_loop().create_task(self.aclose())
    except Exception:  # pylint: disable=broad-except
      pass


def get_token_from_credentials(
    client: 'BaseApiClient',
    credentials: google.auth.credentials.Credentials
) -> str:
  """Refreshes the authentication token for the given credentials."""
  if credentials.expired or not credentials.token:
    # Only refresh when it needs to. Default expiration is 3600 seconds.
    refresh_auth(credentials)
  if not credentials.token:
    raise RuntimeError('Could not resolve API token from the environment')
  return credentials.token  # type: ignore[no-any-return]


async def async_get_token_from_credentials(
    client: 'BaseApiClient',
    credentials: google.auth.credentials.Credentials
) -> str:
  """Refreshes the authentication token for the given credentials."""
  if credentials.expired or not credentials.token:
    # Only refresh when it needs to. Default expiration is 3600 seconds.
    async_auth_lock = await client._get_async_auth_lock()
    async with async_auth_lock:
      if credentials.expired or not credentials.token:
        # Double check that the credentials expired before refreshing.
        await asyncio.to_thread(refresh_auth, credentials)

  if not credentials.token:
    raise RuntimeError('Could not resolve API token from the environment')

  return credentials.token    # type: ignore[no-any-return]
