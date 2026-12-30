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

"""Error classes for the GenAI SDK."""

from typing import Any, Callable, Optional, TYPE_CHECKING, Union
import json

if TYPE_CHECKING:
  from .replay_api_client import ReplayResponse
  import aiohttp
  from google.auth.aio.transport.aiohttp import Response as AsyncAuthorizedSessionResponse
  import httpx
  import httpx2
  import requests  # pylint: disable=g-import-not-at-top

  _HTTPX_RESPONSE_TYPES = (httpx.Response, httpx2.Response)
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
  # separate import namespace, so its Response is not an instance of
  # httpx.Response. Widen the runtime type checks to accept either when installed.
  _HTTPX_RESPONSE_TYPES = tuple(
      cls
      for cls in (
          getattr(httpx, 'Response', None),
          getattr(httpx2, 'Response', None),
      )
      if cls is not None
  )

from . import _common


class APIError(Exception):
  """General errors raised by the GenAI API."""
  code: int
  response: Union[
      'requests.Response',
      'ReplayResponse',
      'httpx.Response',
      'httpx2.Response',
      'AsyncAuthorizedSessionResponse',
  ]

  status: Optional[str] = None
  message: Optional[str] = None

  def __init__(
      self,
      code: int,
      response_json: Any,
      response: Optional[
          Union[
              'requests.Response',
              'ReplayResponse',
              'httpx.Response',
              'httpx2.Response',
              'AsyncAuthorizedSessionResponse',
          ]
      ] = None,
  ):
    if isinstance(response_json, list) and len(response_json) == 1:
      response_json = response_json[0]

    self.response = response
    self.details = response_json
    self.message = self._get_message(response_json)
    self.status = self._get_status(response_json)
    self.code = code if code else self._get_code(response_json)
    self.response_json = response_json
    super().__init__(self._format_diagnostic_message())

  def __reduce__(
      self,
  ) -> tuple[Callable[..., 'APIError'], tuple[dict[str, Any]]]:
    """Returns a tuple that can be used to reconstruct the error for pickling."""
    state = self.__dict__.copy()
    return (self.__class__._rebuild, (state,))

  @staticmethod
  def _rebuild(state: dict[str, Any]) -> 'APIError':
    """Rebuilds the error from the state."""
    obj = APIError.__new__(APIError)
    obj.__dict__.update(state)
    Exception.__init__(obj, f'{obj.code} {obj.status}. {obj.details}')
    return obj

  def _get_status(self, response_json: Any) -> Any:
    try:
      status = response_json.get(
          'status', response_json.get('error', {}).get('status', None)
      )
      return status
    except AttributeError:
      # If response_json is not a dict, return close code to handle the case
      # when encountering a websocket error.
      return None

  def _get_message(self, response_json: Any) -> Any:
    try:
      message = response_json.get(
          'message', response_json.get('error', {}).get('message', None)
      )
      return message
    except AttributeError:
      # If response_json is not a dict, return it as None.
      # This is to handle the case when encountering a websocket error.
      return None

  def _get_code(self, response_json: Any) -> Any:
    return response_json.get(
        'code', response_json.get('error', {}).get('code', None)
    )

  def _to_replay_record(self) -> _common.StringDict:
    """Returns a dictionary representation of the error for replay recording.

    details is not included since it may expose internal information in the
    replay file.
    """
    return {
        'error': {
            'code': self.code,
            'message': self.message,
            'status': self.status,
        }
    }

  @classmethod
  def raise_for_response(
      cls,
      response: Union['ReplayResponse', 'httpx.Response', 'httpx2.Response', 'requests.Response'],
  ) -> None:
    """Raises an error with detailed error message if the response has an error status."""
    if response.status_code == 200:
      return

    if isinstance(response, _HTTPX_RESPONSE_TYPES):
      try:
        response.read()
        response_json = response.json()
      except json.decoder.JSONDecodeError:
        message = response.text
        response_json = {
            'message': message,
            'status': response.reason_phrase,
        }
    elif (requests := _common.loaded_requests()) is not None and isinstance(
        response, requests.Response
    ):
      try:
        # do not do any extra muanipulation on the response.
        # return the raw response json as is.
        response_json = response.json()
      except requests.exceptions.JSONDecodeError:
        response_json = {
            'message': response.text,
            'status': response.reason,
        }
    elif hasattr(response, 'body_segments'):
      response_json = response.body_segments[0].get('error', {})
    else:
      response_json = {}

    cls.raise_error(response.status_code, response_json, response)

  @classmethod
  def raise_error(
      cls,
      status_code: int,
      response_json: Any,
      response: Optional[
          Union[
              'ReplayResponse',
              'httpx.Response', 'httpx2.Response',
              'requests.Response',
          ]
      ],
  ) -> None:
    """Raises an appropriate APIError subclass based on the status code.

    Args:
      status_code: The HTTP status code of the response.
      response_json: The JSON body of the response, or a dict containing error
        details.
      response: The original response object.

    Raises:
      ClientError: If the status code is in the 4xx range.
      ServerError: If the status code is in the 5xx range.
      APIError: For other error status codes.
    """
    if 400 <= status_code < 500:
      raise ClientError(status_code, response_json, response)
    elif 500 <= status_code < 600:
      raise ServerError(status_code, response_json, response)
    else:
      raise cls(status_code, response_json, response)

  @classmethod
  async def raise_for_async_response(
      cls,
      response: Union[
          'ReplayResponse',
          'httpx.Response', 'httpx2.Response',
          'aiohttp.ClientResponse',
          'AsyncAuthorizedSessionResponse',
      ],
  ) -> None:
    """Raises an error with detailed error message if the response has an error status."""
    if isinstance(response, _HTTPX_RESPONSE_TYPES):
      if response.status_code == 200:
        return
      try:
        await response.aread()
        response_json = response.json()
      except json.decoder.JSONDecodeError:
        message = response.text
        response_json = {
            'message': message,
            'status': response.reason_phrase,
        }
      status_code = response.status_code
    elif hasattr(response, 'body_segments') and hasattr(
        response, 'status_code'
    ):
      if response.status_code == 200:
        return
      response_json = response.body_segments[0].get('error', {})
      status_code = response.status_code
    else:
      try:
        import aiohttp  # pylint: disable=g-import-not-at-top

        # Use a local variable to help Mypy handle the unwrapped response
        unwrapped_response: Any = response
        if hasattr(unwrapped_response, '_response'):
          unwrapped_response = unwrapped_response._response

        if isinstance(unwrapped_response, aiohttp.ClientResponse):
          if unwrapped_response.status == 200:
            return
          try:
            response_json = await unwrapped_response.json()
          except (
              aiohttp.client_exceptions.ContentTypeError,
              json.decoder.JSONDecodeError,
              UnicodeDecodeError,
          ):
            message = await unwrapped_response.text(errors='replace')
            response_json = {
                'message': message,
                'status': unwrapped_response.reason,
            }
          if response_json is None:
            response_json = {
                'message': '',
                'status': unwrapped_response.reason,
            }
          status_code = unwrapped_response.status
        else:
          raise ValueError(f'Unsupported response type: {type(response)}')
      except ImportError:
        raise ValueError(f'Unsupported response type: {type(response)}')

    await cls.raise_error_async(status_code, response_json, response)

  @classmethod
  async def raise_error_async(
      cls, status_code: int, response_json: Any, response: Optional[
          Union['ReplayResponse', 'httpx.Response', 'httpx2.Response', 'aiohttp.ClientResponse']
      ]
  ) -> None:
    """Raises an appropriate APIError subclass based on the status code.

    Args:
      status_code: The HTTP status code of the response.
      response_json: The JSON body of the response, or a dict containing error
        details.
      response: The original response object.

    Raises:
      ClientError: If the status code is in the 4xx range.
      ServerError: If the status code is in the 5xx range.
      APIError: For other error status codes.
    """
    if 400 <= status_code < 500:
      raise ClientError(status_code, response_json, response)
    elif 500 <= status_code < 600:
      raise ServerError(status_code, response_json, response)
    else:
      raise cls(status_code, response_json, response)


  @staticmethod
  def _extract_error_payload(response_json: Any) -> dict[str, Any]:
    if isinstance(response_json, dict):
      error_obj = response_json.get("error")
      if isinstance(error_obj, dict):
        return error_obj
      return response_json
    return {}

  @property
  def error_details(self) -> list[dict[str, Any]]:
    raw = getattr(self, "response_json", None)
    if raw is None:
      raw = getattr(self, "details", None)
    payload = self._extract_error_payload(raw)
    details = payload.get("details")
    if isinstance(details, list):
      return [item for item in details if isinstance(item, dict)]
    return []

  @property
  def error_info(self) -> dict[str, Any]:
    for entry in self.error_details:
      entry_type = entry.get("@type", "")
      if isinstance(entry_type, str) and entry_type.endswith("google.rpc.ErrorInfo"):
        return entry
    return {}

  @property
  def error_reason(self) -> Optional[str]:
    reason = self.error_info.get("reason")
    return reason if isinstance(reason, str) else None

  @property
  def error_domain(self) -> Optional[str]:
    domain = self.error_info.get("domain")
    return domain if isinstance(domain, str) else None

  @property
  def error_metadata(self) -> dict[str, Any]:
    metadata = self.error_info.get("metadata")
    return metadata if isinstance(metadata, dict) else {}

  @property
  def is_gateway_prompt_denial(self) -> bool:
    if self.code != 403 or self.status != "PERMISSION_DENIED":
      return False
    iam_reasons = {"API_KEY_INVALID", "API_KEY_SERVICE_BLOCKED", "CONSUMER_INVALID", "IAM_PERMISSION_DENIED", "SERVICE_DISABLED"}
    if self.error_reason in iam_reasons:
      return False
    # Observed/inferred gateway filter reason strings (not official google.rpc.ErrorInfo constants).
    gateway_reasons = {"PROHIBITED_CONTENT", "SAFETY_BLOCK", "GATEWAY_POLICY_DENIED", "CONTENT_FILTERED"}
    if self.error_reason in gateway_reasons:
      return True
    msg = (self.message or "").lower()
    return "permission denied" in msg and self.error_reason is None and not self.error_domain

  def _format_diagnostic_message(self) -> str:
    base = f"{self.code} {self.status}. {self.message}".strip()
    diagnostics: list[str] = []
    if self.error_reason:
      diagnostics.append(f"reason={self.error_reason}")
    if self.error_domain:
      diagnostics.append(f"domain={self.error_domain}")
    if self.error_metadata:
      diagnostics.append(f"metadata={self.error_metadata}")
    if self.is_gateway_prompt_denial:
      diagnostics.append("hint=403 PERMISSION_DENIED without IAM ErrorInfo; verify IAM permissions or API key restrictions first, or check for gateway/proxy policy filtering on the request payload")
    if not diagnostics:
      return base
    sep = " | "
    return f"{base} [{sep.join(diagnostics)}]"

class ClientError(APIError):
  """Client error raised by the GenAI API."""
  pass


class ServerError(APIError):
  """Server error raised by the GenAI API."""
  pass


class UnknownFunctionCallArgumentError(ValueError):
  """Raised when the function call argument cannot be converted to the parameter annotation."""
  pass


class UnsupportedFunctionError(ValueError):
  """Raised when the function is not supported."""
  pass


class FunctionInvocationError(ValueError):
  """Raised when the function cannot be invoked with the given arguments."""
  pass


class UnknownApiResponseError(ValueError):
  """Raised when the response from the API cannot be parsed as JSON."""
  pass


class ContinuationInterruptedError(Exception):
  """Raised when Interactions automatic continuation fails after progress.

  `interactions.create()` with `automatic_continuation` enabled (the default)
  may make several requests ("hops"), each one resuming the decode from the
  previous hop's `continuation_token`. If a hop fails after the server already
  produced (and billed) output in an earlier hop, or after a resumable
  checkpoint was reached, this error is raised instead of the underlying
  error so the work is not lost. The underlying error is `__cause__`.

  To resume, pass `continuation_token` to `interactions.create()`: with `store`
  enabled (the default), also pass `interaction_id` as `previous_interaction_id`
  and no `input`; with `store=False`, resend the original `input`.

  Attributes:
    partial_interaction: For unary calls, the interaction merged from the hops
      that completed (status `requires_continuation`, with the resumable
      `continuation_token`), or None if no hop completed. Always None for
      streams, whose events were already yielded.
    continuation_token: The latest resumable `continuation_token`. For streams
      this may be a mid-hop checkpoint: resuming from it re-generates any
      output yielded after the checkpoint.
    interaction_id: The id of the stored interaction that issued
      `continuation_token` (the value to send as `previous_interaction_id` when
      `store` is enabled), or None when `store=False` or unknown.
    continuation_ids: The ids of every hop created during the call, in order.
  """

  def __init__(
      self,
      message: str,
      *,
      partial_interaction: Any = None,
      continuation_token: Optional[str] = None,
      interaction_id: Optional[str] = None,
      continuation_ids: Optional[list[str]] = None,
  ):
    super().__init__(message)
    self.partial_interaction = partial_interaction
    self.continuation_token = continuation_token
    self.interaction_id = interaction_id
    self.continuation_ids = list(continuation_ids or [])


ExperimentalWarning = _common.ExperimentalWarning
