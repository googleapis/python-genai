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
# pyformat: disable
# pylint: skip-file

"""Helpers for embedding the generated NextGen SDK in the Google GenAI client."""

# This bridge intentionally reuses the parent GenAI client's protected transport,
# auth, and http option internals so the NextGen resource client behaves like
# the public google-genai resource it replaces.
# pylint: disable=protected-access,too-many-arguments

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Mapping, Optional, TypeVar, Union, cast

import functools
import io
import json
import mimetypes
import os

try:
    import httpx
except ImportError:
    import httpx2 as httpx
from pydantic import ValidationError

from .. import _api_client
from .. import _interactions_continuation
from .._live_interactions_experimental import _warn_live_interactions_experimental
from .._interactions_websocket import (
    APIWebSocketError as APIWebSocketError,
    InteractionWebSocketConnection as InteractionWebSocketConnection,
    InteractionWebSocketConnectionContext,
)
from ._hooks.google_genai_auth import (
    GOOGLE_GENAI_API_REVISION as _GOOGLE_GENAI_API_REVISION,
    GoogleGenAISecurityProvider,
)
from .agents import AsyncAgents as GeneratedAsyncAgents
from .agents import Agents as GeneratedAgents
from .templates import (
    AsyncTemplates as GeneratedAsyncTemplates,
    Templates as GeneratedTemplates,
)
from .auth_tokens import AsyncAuthTokens as GeneratedAsyncAuthTokens
from .auth_tokens import AuthTokens as GeneratedAuthTokens
from .interactions import AsyncInteractions as GeneratedAsyncInteractions
from .interactions import Interactions as GeneratedInteractions
from .lib import compat_errors
from .lib.compat_errors import (
    APIConnectionError as APIConnectionError,
    APIError as APIError,
    _AsyncRawResponseAccessorProxy,
    _RawResponseAccessorProxy,
    async_wrap_sdk_call,
    is_stream,
    wrap_async_stream_errors,
    wrap_sdk_call,
    wrap_stream_errors,
)
from .sdk import AsyncGenAI, GenAI
from .types import BaseModel
from .types import environments
from .types import credentials
from .types import interactions
from .types.interactions import (
    ClientEvent as ClientEvent,
    ClientEventTypedDict as ClientEventTypedDict,
    ServerEvent as ServerEvent,
)
from .types.basemodel import Unset
from .types.security import Security
from .utils import BackoffStrategy, RetryConfig, eventstreaming, unmarshal
from .triggers import AsyncTriggers as GeneratedAsyncTriggers
from .triggers import Triggers as GeneratedTriggers
from .webhooks import AsyncWebhooks as GeneratedAsyncWebhooks
from .webhooks import Webhooks as GeneratedWebhooks
from .environments import AsyncEnvironments as GeneratedAsyncEnvironments
from .environments import Environments as GeneratedEnvironments
from .credentials import AsyncCredentials as GeneratedAsyncCredentials
from .credentials import Credentials as GeneratedCredentials
from .voices import AsyncVoices as GeneratedAsyncVoices
from .voices import Voices as GeneratedVoices
from .decisions import AsyncDecisions as GeneratedAsyncDecisions
from .decisions import Decisions as GeneratedDecisions
from .files import AsyncFiles as GeneratedAsyncFiles
from .files import Files as GeneratedFiles
from ._internal import AsyncInternal as GeneratedAsyncInternal
from ._internal import Internal as GeneratedInternal


GOOGLE_GENAI_API_REVISION = _GOOGLE_GENAI_API_REVISION
_LEGACY_LYRIA_MODELS = frozenset({'lyria-3-pro-preview', 'lyria-3-clip-preview'})
ModelT = TypeVar('ModelT')


def _parse_server_event(
    payload: dict[str, Any],
) -> Union[ServerEvent, interactions.ErrorEvent]:
    """Unmarshal a raw server event dict into a typed ``ServerEvent`` or ``ErrorEvent``."""
    target_type: Any = (
        interactions.ErrorEvent
        if payload.get('event_type') == 'error'
        else interactions.ServerEvent
    )
    try:
        return cast(
            Union[ServerEvent, interactions.ErrorEvent],
            unmarshal(
                payload, target_type, allow_unknown_union_variants=True
            ),
        )
    except ValidationError:
        return cast(
            Union[ServerEvent, interactions.ErrorEvent],
            BaseModel.model_validate(payload),
        )


def get_google_genai_server_url(api_client: Any) -> str:
    """Returns the server URL from the parent Google GenAI API client."""
    server_url = api_client._http_options.base_url
    if not server_url:
        raise ValueError('Base URL must be set.')
    return str(server_url).rstrip('/')


def get_google_genai_api_version(api_client: Any) -> str:
    """Returns the generated path parameter for the parent client mode."""
    api_version = api_client._http_options.api_version or ''
    if api_client.vertexai and api_client.project and api_client.location:
        return (
            f'{api_version}/projects/{api_client.project}'
            f'/locations/{api_client.location}'
        )
    return api_version


def _get_google_genai_default_headers(
    api_client: Any,
) -> Optional[dict[str, str]]:
    headers = api_client._http_options.headers
    return dict(headers) if headers else None


def _get_google_genai_user_project(api_client: Any) -> Optional[str]:
    credentials = getattr(api_client, '_credentials', None)
    return getattr(credentials, 'quota_project_id', None)


class _GoogleGenAIAccessTokenProvider:
    def __init__(self, api_client: Any) -> None:
        self._api_client = api_client

    def __call__(self) -> str:
        return self._api_client._access_token()


def _get_google_genai_security(api_client: Any) -> Optional[Any]:
    default_headers = _get_google_genai_default_headers(api_client)

    if api_client.api_key:
        return Security(
            api_key=api_client.api_key,
            default_headers=default_headers,
        )

    if api_client.vertexai and (api_client.project or api_client.location):
        return GoogleGenAISecurityProvider(
            access_token=_GoogleGenAIAccessTokenProvider(api_client),
            default_headers=default_headers,
        )

    if default_headers:
        return Security(default_headers=default_headers)

    return None


# Default backoff shape (ms): 0.5s initial, 8s cap, base 2. Individual fields
# are overridden by the matching `retry_options` value when set.
_DEFAULT_INITIAL_INTERVAL_MS = 500
_DEFAULT_MAX_INTERVAL_MS = 8000
_DEFAULT_EXPONENT = 2
_MAX_ELAPSED_TIME_MS = 30000


def _translate_retry_config(http_options: Any) -> RetryConfig:
    """Maps parent `HttpOptions.retry_options` onto a `RetryConfig`.

    `attempts` counts the original request, so `attempts - 1` becomes the retry
    count: 0 and 1 both mean no retries (an unset `attempts` falls back to
    `_api_client._RETRY_ATTEMPTS`, shared with the rest of the SDK). The
    delay-shaping options (`initial_delay`,
    `max_delay`, `exp_base`, `jitter`) and `http_status_codes` are honored when
    provided, each defaulting to the built-in behavior when omitted.
    """
    options = getattr(http_options, 'retry_options', None)

    attempts = getattr(options, 'attempts', None) if options is not None else None
    if attempts is None:
        attempts = _api_client._RETRY_ATTEMPTS
    max_retries = max(attempts - 1, 0)

    initial_interval = _DEFAULT_INITIAL_INTERVAL_MS
    max_interval = _DEFAULT_MAX_INTERVAL_MS
    exponent = _DEFAULT_EXPONENT
    jitter_ms = None
    status_codes_override = None

    if options is not None:
        if options.initial_delay is not None:
            initial_interval = int(options.initial_delay * 1000)
        if options.max_delay is not None:
            max_interval = int(options.max_delay * 1000)
        if options.exp_base is not None:
            exponent = options.exp_base
        if options.jitter is not None:
            jitter_ms = int(options.jitter * 1000)
        if options.http_status_codes:
            status_codes_override = [str(code) for code in options.http_status_codes]

    return RetryConfig(
        'attempt-count-backoff',
        BackoffStrategy(
            initial_interval,
            max_interval,
            exponent,
            _MAX_ELAPSED_TIME_MS,
            jitter_ms=jitter_ms,
        ),
        True,
        max_retries=max_retries,
        status_codes_override=status_codes_override,
    )


def build_google_genai_client(
    api_client: Any, api_version: Optional[str] = None
) -> GenAI:
    """Builds a generated NextGen client from the parent GenAI client."""
    http_options = api_client._http_options
    sdk = GenAI(
        security=_get_google_genai_security(api_client),
        api_version=api_version or get_google_genai_api_version(api_client),
        user_project=_get_google_genai_user_project(api_client),
        server_url=get_google_genai_server_url(api_client),
        client=getattr(api_client, '_httpx_client', None),
        timeout_ms=http_options.timeout,
        retry_config=_translate_retry_config(http_options),
    )
    return sdk


def build_google_genai_async_client(
    api_client: Any, api_version: Optional[str] = None
) -> AsyncGenAI:
    """Builds a generated NextGen client from the parent GenAI client."""
    http_options = api_client._http_options
    sdk = AsyncGenAI(
        security=_get_google_genai_security(api_client),
        api_version=api_version or get_google_genai_api_version(api_client),
        user_project=_get_google_genai_user_project(api_client),
        server_url=get_google_genai_server_url(api_client),
        async_client=getattr(api_client, '_async_httpx_client', None),
        timeout_ms=http_options.timeout,
        retry_config=_translate_retry_config(http_options),
    )
    return sdk


def _normalize_auth_token_delete_args(
    args: tuple[Any, ...], kwargs: dict[str, Any]
) -> tuple[tuple[Any, ...], dict[str, Any]]:
    if (
        len(args) >= 2
        and isinstance(args[1], str)
        and args[1].startswith('auth_tokens/')
    ):
        args = (args[0], args[1][len('auth_tokens/') :], *args[2:])
    if isinstance(kwargs.get('auth_token'), str) and kwargs[
        'auth_token'
    ].startswith('auth_tokens/'):
        kwargs = {
            **kwargs,
            'auth_token': kwargs['auth_token'][len('auth_tokens/') :],
        }
    return args, kwargs


def _check_auth_tokens_gemini_only(api_client: Any) -> None:
    if getattr(api_client, 'vertexai', False) is True:
        raise ValueError('Live Interactions is currently Gemini API only.')


class _AuthTokensAccessorProxy:
    """Applies the auth_tokens warning, Gemini-only guard, and prefix strip.

    Wraps the `with_raw_response` / `with_streaming_response` accessors so
    `create` and `delete` behave like the plain methods: they emit the
    experimental warning, Vertex clients are rejected, and `delete` accepts the
    `auth_tokens/<token>` form returned by `create`.
    """

    __slots__ = ('_inner', '_api_client')

    def __init__(self, inner: Any, api_client: Any) -> None:
        object.__setattr__(self, '_inner', inner)
        object.__setattr__(self, '_api_client', api_client)

    def __getattr__(self, name: str) -> Any:
        attr = getattr(object.__getattribute__(self, '_inner'), name)
        if name not in ('create', 'delete'):
            return attr
        api_client = object.__getattribute__(self, '_api_client')

        def _wrapped(*args: Any, **kwargs: Any) -> Any:
            _warn_live_interactions_experimental(stacklevel=2)
            _check_auth_tokens_gemini_only(api_client)
            if name == 'delete':
                args, kwargs = _normalize_auth_token_delete_args(args, kwargs)
            return attr(*args, **kwargs)

        return _wrapped


class GeminiNextGenAuthTokens(GeneratedAuthTokens):
    """Public interaction auth_tokens sub-resource backed by the NextGen client.

    Experimental: Live Interactions SDK support is experimental and may change
    in future versions.
    """

    def __init__(self, *args: Any, api_client: Any = None, **kwargs: Any) -> None:
        self._api_client = api_client
        super().__init__(*args, **kwargs)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _AuthTokensAccessorProxy(
                _RawResponseAccessorProxy(super().with_raw_response), self._api_client
            )

        @property
        def with_streaming_response(self):
            return _AuthTokensAccessorProxy(
                _RawResponseAccessorProxy(super().with_streaming_response), self._api_client
            )

        def create(self, *args: Any, **kwargs: Any) -> Any:
            """Create a short-lived auth token for a Live Interaction.

            Experimental: Live Interactions SDK support is experimental and may
            change in future versions.
            """
            _warn_live_interactions_experimental(stacklevel=2)
            _check_auth_tokens_gemini_only(self._api_client)
            return wrap_sdk_call(super().create, *args, **kwargs)

        def delete(self, *args: Any, **kwargs: Any) -> Any:
            """Delete (revoke) an auth token for a Live Interaction.

            Experimental: Live Interactions SDK support is experimental and may
            change in future versions.
            """
            _warn_live_interactions_experimental(stacklevel=2)
            _check_auth_tokens_gemini_only(self._api_client)
            args, kwargs = _normalize_auth_token_delete_args(args, kwargs)
            return wrap_sdk_call(super().delete, *args, **kwargs)


class AsyncGeminiNextGenAuthTokens(GeneratedAsyncAuthTokens):
    """Async public interaction auth_tokens sub-resource backed by the NextGen client.

    Experimental: Live Interactions SDK support is experimental and may change
    in future versions.
    """

    def __init__(self, *args: Any, api_client: Any = None, **kwargs: Any) -> None:
        self._api_client = api_client
        super().__init__(*args, **kwargs)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _AuthTokensAccessorProxy(
                _AsyncRawResponseAccessorProxy(super().with_raw_response), self._api_client
            )

        @property
        def with_streaming_response(self):
            return _AuthTokensAccessorProxy(
                _AsyncRawResponseAccessorProxy(super().with_streaming_response), self._api_client
            )

        async def create(self, *args: Any, **kwargs: Any) -> Any:
            """Create a short-lived auth token for a Live Interaction.

            Experimental: Live Interactions SDK support is experimental and may
            change in future versions.
            """
            _warn_live_interactions_experimental(stacklevel=2)
            _check_auth_tokens_gemini_only(self._api_client)
            return await async_wrap_sdk_call(super().create, *args, **kwargs)

        async def delete(self, *args: Any, **kwargs: Any) -> Any:
            """Delete (revoke) an auth token for a Live Interaction.

            Experimental: Live Interactions SDK support is experimental and may
            change in future versions.
            """
            _warn_live_interactions_experimental(stacklevel=2)
            _check_auth_tokens_gemini_only(self._api_client)
            args, kwargs = _normalize_auth_token_delete_args(args, kwargs)
            return await async_wrap_sdk_call(super().delete, *args, **kwargs)


class GeminiNextGenInteractions(GeneratedInteractions):
    """Public interactions resource backed by the NextGen client.

    Subclasses the generated resource so newly generated methods (and the
    raw/streaming response wrappers) are exposed automatically. Only the
    methods that need legacy input/output normalization are overridden.

    Each override sits inside `if not TYPE_CHECKING:` so static type checkers
    see the inherited generated signature (full overload sets) rather than the
    runtime stub here.
    """

    auth_tokens: GeminiNextGenAuthTokens

    def __init__(self, api_client: Any):
        self._api_client = api_client
        sdk = build_google_genai_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    def _init_sdks(self) -> None:
        self.auth_tokens = GeminiNextGenAuthTokens(
            self.sdk_configuration,
            parent_ref=self.parent_ref,
            api_client=self._api_client,
        )

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _RawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _RawResponseAccessorProxy(super().with_streaming_response)


    if not TYPE_CHECKING:
        def create(
            self,
            *,
            request: Any = None,
            api_version: Optional[str] = None,
            extra_headers: Optional[Mapping[str, str]] = None,
            extra_query: Optional[Mapping[str, Any]] = None,
            extra_body: Optional[Mapping[str, Any]] = None,
            timeout: Optional[Union[float, httpx.Timeout]] = None,
            automatic_continuation: Optional[bool] = None,
            **body: Any,
        ) -> Union[
            interactions.Interaction,
            eventstreaming.Stream[interactions.InteractionSSEEvent],
        ]:
            """Creates a new interaction.

            :param request: Optional request object (`CreateInteractionRequest`).
            :param api_version: API version for request routing.
            :param extra_headers: Additional headers to set or replace on requests.
            :param extra_query: Additional query parameters to append to requests.
            :param extra_body: Additional JSON object fields to merge into request bodies.
            :param timeout: Override the default request timeout configuration
                for this method in seconds. When `automatic_continuation` is
                enabled (the default) a numeric `timeout` bounds the whole call
                (all continuation hops together), while the client-level
                `http_options.timeout` and `http_options.retry_options` apply
                to each hop; see the `automatic_continuation` notes below.
            :param automatic_continuation: Defaults to `True`. When `True`,
                automatically resumes decoding across multiple continuation hops
                whenever a response or stream stops at the per-request decode
                token limit (`status='requires_continuation'` with a
                `continuation_token`) until the interaction completes, reaches
                `incomplete` (e.g. `max_output_tokens`), requires action, or
                fails. Pass `automatic_continuation=False` to disable.
                - For `stream=True`, events from all continuation hops are
                  yielded sequentially on the returned `Stream`. Each
                  intermediate hop ends with an `interaction.completed` event
                  whose `event.interaction.status` is `'requires_continuation'`,
                  followed by `interaction.created` for the next hop; check
                  `event.interaction.status != 'requires_continuation'` before
                  treating an `interaction.completed` event as terminal.
                  `event.interaction.usage` on streamed events reflects only
                  that hop rather than cumulative usage across hops.
                - For `stream=False`, each continuation hop is a separate
                  interaction on the server that only contains that hop's
                  output. The SDK merges the hops into one `Interaction`:
                  `steps` are concatenated in hop order, `usage`
                  token counts are summed across hops (with
                  `usage.initial_input_tokens` set to the first hop's input
                  tokens), and all other fields (`id`, `status`, ...) come from
                  the final hop. The final hop's `id` can be passed as
                  `previous_interaction_id` to continue the conversation.
                  `continuation_ids` lists the ids of every hop in order (the
                  last one is `id`); note that `interactions.get(id)` returns
                  only the final hop. `previous_interaction_id`, `created` and
                  `input` come from the first hop.
                - With `store=True` (the default), each continuation hop sends
                  the hop that issued the `continuation_token` as
                  `previous_interaction_id` and omits `input` (the server
                  already has it). With `store=False`, the original `input` is
                  resent with the token.
                - Client-side continuation is skipped for `background=True` and
                  agent interactions (`agent` / `agent_config`), whose loops are
                  managed by the server.
                - Timeouts: a numeric per-call `timeout` is a wall-clock budget
                  for the whole `create()` call. Each hop is sent with the
                  time left, and once it runs out the call stops with
                  `ContinuationInterruptedError` (see Errors) so the work so
                  far can be resumed. The client-level `http_options.timeout`
                  (and an `httpx.Timeout` passed as `timeout`) is a per-request
                  setting and applies to each hop separately.
                  `http_options.retry_options` also applies per hop: transient
                  errors on a continuation hop retry that hop using the latest
                  `continuation_token` without restarting from the initial
                  request.
                - Billing note: With `background=False`, each continuation hop
                  re-prefills the conversation and generated prefix, so input
                  tokens are billed on every hop (and summed in
                  `usage.total_input_tokens`). If an unrecoverable error occurs
                  after one or more hops have completed, those completed hops
                  are still billed. For server-managed continuation without
                  client-side hop loops, use `background=True` (with
                  `store=True`).
                - Errors: a failure on the first request is raised as usual.
                  A failure after progress (a later hop, or a stream after a
                  resumable checkpoint) raises
                  `google.genai.errors.ContinuationInterruptedError` (with the
                  failure as `__cause__`) carrying `continuation_token`,
                  `interaction_id` and `continuation_ids`, plus
                  `partial_interaction` (the completed hops merged, for
                  `stream=False`), so the output already produced is not lost
                  and the call can be resumed manually. Running out of the
                  per-call `timeout` after progress is reported the same way
                  (with a `TimeoutError` as `__cause__`).
            """
            prepared = _interactions_continuation.ContinuationRequest.from_create_args(
                request=request,
                body=body,
                automatic_continuation=automatic_continuation,
                normalize_body=_normalize_create_body,
                unset_cls=Unset,
            )
            call_kwargs = {
                'api_version': api_version,
                'extra_headers': extra_headers,
                'extra_query': extra_query,
                'extra_body': extra_body,
            }
            deadline = _interactions_continuation.CallDeadline(
                timeout, enabled=prepared.enable_continuation
            )
            send_once = functools.partial(
                self._send_create_once, prepared, call_kwargs, deadline
            )

            response = send_once()
            if prepared.stream:
                if not is_stream(response):
                    return response

                wrapped_stream = wrap_stream_errors(response)
                if not prepared.enable_continuation:
                    if prepared.warn_on_incomplete:
                        return _interactions_continuation.wrap_stream_incomplete_warning(
                            wrapped_stream
                        )
                    return wrapped_stream

                return _interactions_continuation.wrap_stream_continuation(
                    wrapped_stream,
                    send_once,
                    is_stream_fn=is_stream,
                    wrap_errors_fn=wrap_stream_errors,
                    connection_error_type=compat_errors.APIConnectionError,
                    initial_continuation_token=prepared.caller_token,
                    deadline=deadline,
                    stateful=prepared.stateful,
                )

            if prepared.enable_continuation:
                return _interactions_continuation.continue_unary_interaction(
                    response,
                    send_once,
                    initial_continuation_token=prepared.caller_token,
                    normalize_interaction=_normalize_interaction_shape,
                    finalize_interaction=_add_output_properties_if_interaction,
                    deadline=deadline,
                    stateful=prepared.stateful,
                )
            result = _add_output_properties_if_interaction(response)
            if prepared.warn_on_incomplete:
                _interactions_continuation.warn_if_incomplete_unary(result)
            return result

        def _send_create_once(
            self,
            prepared: _interactions_continuation.ContinuationRequest,
            call_kwargs: Mapping[str, Any],
            deadline: _interactions_continuation.CallDeadline,
            token: Optional[str] = None,
            token_owner_id: Optional[str] = None,
        ) -> Any:
            req, req_body = prepared.hop_args(token, token_owner_id)
            call_kwargs = {**call_kwargs, 'timeout': deadline.hop_timeout()}
            if req is not None:
                return wrap_sdk_call(
                    super().create,
                    request=req,
                    **call_kwargs,
                )
            return wrap_sdk_call(
                super().create,
                **cast(Any, req_body),
                **call_kwargs,
            )


    if not TYPE_CHECKING:
        def get(
            self,
            id: str,
            *,
            api_version: Optional[str] = None,
            include_input: Any = None,
            last_event_id: Any = None,
            stream: Any = False,
            extra_headers: Optional[Mapping[str, str]] = None,
            extra_query: Optional[Mapping[str, Any]] = None,
            timeout: Optional[Union[float, httpx.Timeout]] = None,
        ) -> Union[
            interactions.Interaction,
            eventstreaming.Stream[interactions.InteractionSSEEvent],
        ]:
            stream_bool = bool(_optional_bool(stream, default=False))
            response = wrap_sdk_call(
                super().get,
                id=id,
                api_version=api_version,
                include_input=_optional_bool(include_input),
                last_event_id=_optional_str(last_event_id),
                stream=stream_bool,
                extra_headers=extra_headers,
                extra_query=extra_query,
                timeout=timeout,
            )
            if stream_bool:
                if not is_stream(response):
                    return response
                return cast(
                    eventstreaming.Stream[interactions.InteractionSSEEvent],
                    wrap_stream_errors(response),
                )
            return cast(
                interactions.Interaction, _add_output_properties_if_interaction(response)
            )

    if not TYPE_CHECKING:
        def cancel(
            self,
            id: str,
            *,
            api_version: Optional[str] = None,
            extra_headers: Optional[Mapping[str, str]] = None,
            extra_query: Optional[Mapping[str, Any]] = None,
            timeout: Optional[Union[float, httpx.Timeout]] = None,
        ) -> interactions.Interaction:
            return cast(
                interactions.Interaction,
                _add_output_properties_if_interaction(
                    wrap_sdk_call(
                        super().cancel,
                        id=id,
                        api_version=api_version,
                        extra_headers=extra_headers,
                        extra_query=extra_query,
                        timeout=timeout,
                    )
                ),
            )

    if not TYPE_CHECKING:
        def delete(
            self,
            id: str,
            *,
            api_version: Optional[str] = None,
            extra_headers: Optional[Mapping[str, str]] = None,
            extra_query: Optional[Mapping[str, Any]] = None,
            timeout: Optional[Union[float, httpx.Timeout]] = None,
        ) -> Any:
            return wrap_sdk_call(
                super().delete,
                id=id,
                api_version=api_version,
                extra_headers=extra_headers,
                extra_query=extra_query,
                timeout=timeout,
            )


class AsyncGeminiNextGenInteractions(GeneratedAsyncInteractions):
    """Async public interactions resource backed by the NextGen client."""

    auth_tokens: AsyncGeminiNextGenAuthTokens

    def __init__(self, api_client: Any):
        self._api_client = api_client
        sdk = build_google_genai_async_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    def _init_sdks(self) -> None:
        self.auth_tokens = AsyncGeminiNextGenAuthTokens(
            self.sdk_configuration,
            parent_ref=self.parent_ref,
            api_client=self._api_client,
        )

    def connect(
        self,
        id: str,
        *,
        api_version: Optional[str] = None,
        extra_headers: Optional[Mapping[str, str]] = None,
        timeout: float = 30.0,
    ) -> InteractionWebSocketConnectionContext[
        Union[ClientEvent, ClientEventTypedDict],
        Union[ServerEvent, interactions.ErrorEvent],
    ]:
        """Connect to an existing live interaction over WebSocket.

        If the client was created with an auth token
        (``Client(api_key="auth_tokens/...")``), the token is sent in the
        ``x-goog-api-key`` header on the WebSocket handshake, and any
        ``Authorization`` header is omitted.

        Terminal server events (``interaction.completed`` or
        ``interaction.canceled``), a normal WebSocket close (code ``1000``)
        after ``interaction.requires_reconnection``,
        ``await connection.cancel()``, and fatal transport or protocol errors
        automatically close the local WebSocket. Exiting an ``async with``
        block (or calling ``await connection.detach()``) while the session is
        still active detaches early (sending ``interaction.disconnect`` and
        closing the local transport) without ending the server-side
        interaction, leaving it alive and resumable for a later ``connect(id)``.

        To end the server-side interaction before exiting:
        - Call ``await connection.complete()`` and consume ``connection.receive()``
          until ``interaction.completed`` to finish and persist the interaction.
        - Call ``await connection.cancel()`` to abort the interaction.

        Experimental: Live Interactions SDK support is experimental and may
        change in future versions.
        """
        _warn_live_interactions_experimental(stacklevel=2)
        return InteractionWebSocketConnectionContext(
            self._api_client,
            id,
            api_version=api_version,
            extra_headers=extra_headers,
            timeout=timeout,
            api_revision=GOOGLE_GENAI_API_REVISION,
            event_parser=_parse_server_event,
        )

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_streaming_response)


    if not TYPE_CHECKING:
        async def create(
            self,
            *,
            request: Any = None,
            api_version: Optional[str] = None,
            extra_headers: Optional[Mapping[str, str]] = None,
            extra_query: Optional[Mapping[str, Any]] = None,
            extra_body: Optional[Mapping[str, Any]] = None,
            timeout: Optional[Union[float, httpx.Timeout]] = None,
            automatic_continuation: Optional[bool] = None,
            **body: Any,
        ) -> Union[
            interactions.Interaction,
            eventstreaming.AsyncStream[interactions.InteractionSSEEvent],
        ]:
            """Creates a new interaction asynchronously.

            :param request: Optional request object (`CreateInteractionRequest`).
            :param api_version: API version for request routing.
            :param extra_headers: Additional headers to set or replace on requests.
            :param extra_query: Additional query parameters to append to requests.
            :param extra_body: Additional JSON object fields to merge into request bodies.
            :param timeout: Override the default request timeout configuration
                for this method in seconds. When `automatic_continuation` is
                enabled (the default) a numeric `timeout` bounds the whole call
                (all continuation hops together), while the client-level
                `http_options.timeout` and `http_options.retry_options` apply
                to each hop; see the `automatic_continuation` notes below.
            :param automatic_continuation: Defaults to `True`. When `True`,
                automatically resumes decoding across multiple continuation hops
                whenever a response or stream stops at the per-request decode
                token limit (`status='requires_continuation'` with a
                `continuation_token`) until the interaction completes, reaches
                `incomplete` (e.g. `max_output_tokens`), requires action, or
                fails. Pass `automatic_continuation=False` to disable.
                - For `stream=True`, events from all continuation hops are
                  yielded sequentially on the returned `AsyncStream`. Each
                  intermediate hop ends with an `interaction.completed` event
                  whose `event.interaction.status` is `'requires_continuation'`,
                  followed by `interaction.created` for the next hop; check
                  `event.interaction.status != 'requires_continuation'` before
                  treating an `interaction.completed` event as terminal.
                  `event.interaction.usage` on streamed events reflects only
                  that hop rather than cumulative usage across hops.
                - For `stream=False`, each continuation hop is a separate
                  interaction on the server that only contains that hop's
                  output. The SDK merges the hops into one `Interaction`:
                  `steps` are concatenated in hop order, `usage`
                  token counts are summed across hops (with
                  `usage.initial_input_tokens` set to the first hop's input
                  tokens), and all other fields (`id`, `status`, ...) come from
                  the final hop. The final hop's `id` can be passed as
                  `previous_interaction_id` to continue the conversation.
                  `continuation_ids` lists the ids of every hop in order (the
                  last one is `id`); note that `interactions.get(id)` returns
                  only the final hop. `previous_interaction_id`, `created` and
                  `input` come from the first hop.
                - With `store=True` (the default), each continuation hop sends
                  the hop that issued the `continuation_token` as
                  `previous_interaction_id` and omits `input` (the server
                  already has it). With `store=False`, the original `input` is
                  resent with the token.
                - Client-side continuation is skipped for `background=True` and
                  agent interactions (`agent` / `agent_config`), whose loops are
                  managed by the server.
                - Timeouts: a numeric per-call `timeout` is a wall-clock budget
                  for the whole `create()` call. Each hop is sent with the
                  time left, and once it runs out the call stops with
                  `ContinuationInterruptedError` (see Errors) so the work so
                  far can be resumed. The client-level `http_options.timeout`
                  (and an `httpx.Timeout` passed as `timeout`) is a per-request
                  setting and applies to each hop separately.
                  `http_options.retry_options` also applies per hop: transient
                  errors on a continuation hop retry that hop using the latest
                  `continuation_token` without restarting from the initial
                  request.
                - Billing note: With `background=False`, each continuation hop
                  re-prefills the conversation and generated prefix, so input
                  tokens are billed on every hop (and summed in
                  `usage.total_input_tokens`). If an unrecoverable error occurs
                  after one or more hops have completed, those completed hops
                  are still billed. For server-managed continuation without
                  client-side hop loops, use `background=True` (with
                  `store=True`).
                - Errors: a failure on the first request is raised as usual.
                  A failure after progress (a later hop, or a stream after a
                  resumable checkpoint) raises
                  `google.genai.errors.ContinuationInterruptedError` (with the
                  failure as `__cause__`) carrying `continuation_token`,
                  `interaction_id` and `continuation_ids`, plus
                  `partial_interaction` (the completed hops merged, for
                  `stream=False`), so the output already produced is not lost
                  and the call can be resumed manually. Running out of the
                  per-call `timeout` after progress is reported the same way
                  (with a `TimeoutError` as `__cause__`).
            """
            prepared = _interactions_continuation.ContinuationRequest.from_create_args(
                request=request,
                body=body,
                automatic_continuation=automatic_continuation,
                normalize_body=_normalize_create_body,
                unset_cls=Unset,
            )
            call_kwargs = {
                'api_version': api_version,
                'extra_headers': extra_headers,
                'extra_query': extra_query,
                'extra_body': extra_body,
            }
            deadline = _interactions_continuation.CallDeadline(
                timeout, enabled=prepared.enable_continuation
            )
            send_once = functools.partial(
                self._send_create_once, prepared, call_kwargs, deadline
            )

            response = await send_once()
            if prepared.stream:
                if not is_stream(response):
                    return response

                wrapped_stream = wrap_async_stream_errors(response)
                if not prepared.enable_continuation:
                    if prepared.warn_on_incomplete:
                        return _interactions_continuation.wrap_async_stream_incomplete_warning(
                            wrapped_stream
                        )
                    return wrapped_stream

                return _interactions_continuation.wrap_async_stream_continuation(
                    wrapped_stream,
                    send_once,
                    is_stream_fn=is_stream,
                    wrap_errors_fn=wrap_async_stream_errors,
                    connection_error_type=compat_errors.APIConnectionError,
                    initial_continuation_token=prepared.caller_token,
                    deadline=deadline,
                    stateful=prepared.stateful,
                )

            if prepared.enable_continuation:
                return await _interactions_continuation.continue_async_unary_interaction(
                    response,
                    send_once,
                    initial_continuation_token=prepared.caller_token,
                    normalize_interaction=_normalize_interaction_shape,
                    finalize_interaction=_add_output_properties_if_interaction,
                    deadline=deadline,
                    stateful=prepared.stateful,
                )
            result = _add_output_properties_if_interaction(response)
            if prepared.warn_on_incomplete:
                _interactions_continuation.warn_if_incomplete_unary(result)
            return result

        async def _send_create_once(
            self,
            prepared: _interactions_continuation.ContinuationRequest,
            call_kwargs: Mapping[str, Any],
            deadline: _interactions_continuation.CallDeadline,
            token: Optional[str] = None,
            token_owner_id: Optional[str] = None,
        ) -> Any:
            req, req_body = prepared.hop_args(token, token_owner_id)
            call_kwargs = {**call_kwargs, 'timeout': deadline.hop_timeout()}
            if req is not None:
                return await async_wrap_sdk_call(
                    super().create,
                    request=req,
                    **call_kwargs,
                )
            return await async_wrap_sdk_call(
                super().create,
                **cast(Any, req_body),
                **call_kwargs,
            )


    if not TYPE_CHECKING:
        async def get(
            self,
            id: str,
            *,
            api_version: Optional[str] = None,
            include_input: Any = None,
            last_event_id: Any = None,
            stream: Any = False,
            extra_headers: Optional[Mapping[str, str]] = None,
            extra_query: Optional[Mapping[str, Any]] = None,
            timeout: Optional[Union[float, httpx.Timeout]] = None,
        ) -> Union[
            interactions.Interaction,
            eventstreaming.AsyncStream[interactions.InteractionSSEEvent],
        ]:
            stream_bool = bool(_optional_bool(stream, default=False))
            response = await async_wrap_sdk_call(
                super().get,
                id=id,
                api_version=api_version,
                include_input=_optional_bool(include_input),
                last_event_id=_optional_str(last_event_id),
                stream=stream_bool,
                extra_headers=extra_headers,
                extra_query=extra_query,
                timeout=timeout,
            )
            if stream_bool:
                if not is_stream(response):
                    return response
                return cast(
                    eventstreaming.AsyncStream[interactions.InteractionSSEEvent],
                    wrap_async_stream_errors(response),
                )
            return cast(
                interactions.Interaction, _add_output_properties_if_interaction(response)
            )

    if not TYPE_CHECKING:
        async def cancel(
            self,
            id: str,
            *,
            api_version: Optional[str] = None,
            extra_headers: Optional[Mapping[str, str]] = None,
            extra_query: Optional[Mapping[str, Any]] = None,
            timeout: Optional[Union[float, httpx.Timeout]] = None,
        ) -> interactions.Interaction:
            return cast(
                interactions.Interaction,
                _add_output_properties_if_interaction(
                    await async_wrap_sdk_call(
                        super().cancel,
                        id=id,
                        api_version=api_version,
                        extra_headers=extra_headers,
                        extra_query=extra_query,
                        timeout=timeout,
                    )
                ),
            )

    if not TYPE_CHECKING:
        async def delete(
            self,
            id: str,
            *,
            api_version: Optional[str] = None,
            extra_headers: Optional[Mapping[str, str]] = None,
            extra_query: Optional[Mapping[str, Any]] = None,
            timeout: Optional[Union[float, httpx.Timeout]] = None,
        ) -> Any:
            return await async_wrap_sdk_call(
                super().delete,
                id=id,
                api_version=api_version,
                extra_headers=extra_headers,
                extra_query=extra_query,
                timeout=timeout,
            )


class GeminiNextGenWebhooks(GeneratedWebhooks):
    """Public webhooks resource backed by the NextGen client.

    Subclasses the generated resource so every public method is wrapped in
    `wrap_sdk_call`, translating per-operation `GenAiError` raises into the
    status-code `APIError` hierarchy exposed at the
    `google.genai._interactions` import surface.
    """

    def __init__(self, api_client: Any):
        sdk = build_google_genai_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _RawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _RawResponseAccessorProxy(super().with_streaming_response)

        def create(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().create, *args, **kwargs)

        def list(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().list, *args, **kwargs)

        def get(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().get, *args, **kwargs)

        def update(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().update, *args, **kwargs)

        def delete(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().delete, *args, **kwargs)

        def rotate_signing_secret(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().rotate_signing_secret, *args, **kwargs)

        def ping(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().ping, *args, **kwargs)


class AsyncGeminiNextGenWebhooks(GeneratedAsyncWebhooks):
    """Async public webhooks resource backed by the NextGen client."""

    def __init__(self, api_client: Any):
        sdk = build_google_genai_async_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_streaming_response)

        async def create(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().create, *args, **kwargs)

        async def list(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().list, *args, **kwargs)

        async def get(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().get, *args, **kwargs)

        async def update(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().update, *args, **kwargs)

        async def delete(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().delete, *args, **kwargs)

        async def rotate_signing_secret(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(
                super().rotate_signing_secret, *args, **kwargs
            )

        async def ping(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().ping, *args, **kwargs)


class GeminiNextGenCredentials(GeneratedCredentials):
    """Public credentials resource backed by the NextGen client.

    Subclasses the generated resource so every public method is wrapped in
    `wrap_sdk_call`, translating per-operation `GenAiError` raises into the
    status-code `APIError` hierarchy exposed at the
    `google.genai._interactions` import surface.
    """

    def __init__(self, api_client: Any):
        sdk = build_google_genai_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _RawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _RawResponseAccessorProxy(super().with_streaming_response)

        def create(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().create, *args, **kwargs)

        def list(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().list, *args, **kwargs)

        def get(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().get, *args, **kwargs)

        def update(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().update, *args, **kwargs)

        def delete(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().delete, *args, **kwargs)


class AsyncGeminiNextGenCredentials(GeneratedAsyncCredentials):
    """Async public credentials resource backed by the NextGen client."""

    def __init__(self, api_client: Any):
        sdk = build_google_genai_async_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_streaming_response)

        async def create(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().create, *args, **kwargs)

        async def list(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().list, *args, **kwargs)

        async def get(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().get, *args, **kwargs)

        async def update(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().update, *args, **kwargs)

        async def delete(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().delete, *args, **kwargs)


class GeminiNextGenVoices(GeneratedVoices):
    """Voices resource backed by the NextGen client.

    Subclasses the generated resource so every public method is wrapped in
    `wrap_sdk_call`, translating per-operation `GenAiError` raises into the
    status-code `APIError` hierarchy exposed at the
    `google.genai._interactions` import surface.
    """

    def __init__(self, api_client: Any):
        sdk = build_google_genai_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _RawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _RawResponseAccessorProxy(super().with_streaming_response)

        def create(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().create, *args, **kwargs)

        def list(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().list, *args, **kwargs)

        def get(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().get, *args, **kwargs)

        def delete(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().delete, *args, **kwargs)


class AsyncGeminiNextGenVoices(GeneratedAsyncVoices):
    """Async voices resource backed by the NextGen client."""

    def __init__(self, api_client: Any):
        sdk = build_google_genai_async_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_streaming_response)

        async def create(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().create, *args, **kwargs)

        async def list(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().list, *args, **kwargs)

        async def get(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().get, *args, **kwargs)

        async def delete(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().delete, *args, **kwargs)


class GeminiNextGenDecisions(GeneratedDecisions):
    """Decisions resource backed by the NextGen client.

    Subclasses the generated resource so every public method is wrapped in
    `wrap_sdk_call`, translating per-operation `GenAiError` raises into the
    status-code `APIError` hierarchy exposed at the
    `google.genai._interactions` import surface.
    """

    def __init__(self, api_client: Any):
        sdk = build_google_genai_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _RawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _RawResponseAccessorProxy(super().with_streaming_response)

        def create(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().create, *args, **kwargs)


class AsyncGeminiNextGenDecisions(GeneratedAsyncDecisions):
    """Async decisions resource backed by the NextGen client."""

    def __init__(self, api_client: Any):
        sdk = build_google_genai_async_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_streaming_response)

        async def create(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().create, *args, **kwargs)


class GeminiNextGenAgentTemplates(GeneratedTemplates):
    """Agent templates resource backed by the NextGen client."""

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _RawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _RawResponseAccessorProxy(super().with_streaming_response)

        def create(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().create, *args, **kwargs)

        def list(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().list, *args, **kwargs)

        def get(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().get, *args, **kwargs)

        def update(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().update, *args, **kwargs)

        def delete(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().delete, *args, **kwargs)


class AsyncGeminiNextGenAgentTemplates(GeneratedAsyncTemplates):
    """Async agent templates resource backed by the NextGen client."""

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_streaming_response)

        async def create(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().create, *args, **kwargs)

        async def list(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().list, *args, **kwargs)

        async def get(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().get, *args, **kwargs)

        async def update(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().update, *args, **kwargs)

        async def delete(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().delete, *args, **kwargs)


class GeminiNextGenAgents(GeneratedAgents):
    """Public agents resource backed by the NextGen client.

    Subclasses the generated resource so every public method is wrapped in
    `wrap_sdk_call`, translating per-operation `GenAiError` raises into the
    status-code `APIError` hierarchy exposed at the
    `google.genai._interactions` import surface.
    """

    templates: GeminiNextGenAgentTemplates

    def __init__(self, api_client: Any):
        sdk = build_google_genai_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    def _init_sdks(self) -> None:
        self.templates = GeminiNextGenAgentTemplates(
            self.sdk_configuration,
            parent_ref=self.parent_ref,
        )

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _RawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _RawResponseAccessorProxy(super().with_streaming_response)

        def create(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().create, *args, **kwargs)

        def list(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().list, *args, **kwargs)

        def get(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().get, *args, **kwargs)

        def update(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().update, *args, **kwargs)

        def delete(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().delete, *args, **kwargs)


class AsyncGeminiNextGenAgents(GeneratedAsyncAgents):
    """Async public agents resource backed by the NextGen client."""

    templates: AsyncGeminiNextGenAgentTemplates

    def __init__(self, api_client: Any):
        sdk = build_google_genai_async_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    def _init_sdks(self) -> None:
        self.templates = AsyncGeminiNextGenAgentTemplates(
            self.sdk_configuration,
            parent_ref=self.parent_ref,
        )

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_streaming_response)

        async def create(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().create, *args, **kwargs)

        async def list(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().list, *args, **kwargs)

        async def get(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().get, *args, **kwargs)

        async def update(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().update, *args, **kwargs)

        async def delete(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().delete, *args, **kwargs)


class GeminiNextGenTriggers(GeneratedTriggers):
    """Public triggers resource backed by the NextGen client.

    Subclasses the generated resource so every public method is wrapped in
    `wrap_sdk_call`, translating per-operation `GenAiError` raises into the
    status-code `APIError` hierarchy exposed at the
    `google.genai._interactions` import surface.
    """

    def __init__(self, api_client: Any):
        sdk = build_google_genai_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _RawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _RawResponseAccessorProxy(super().with_streaming_response)

        def create(self, *args: Any, **kwargs: Any) -> Any:
            if 'interaction' in kwargs:
                interaction = kwargs['interaction']
                if isinstance(interaction, dict):
                    kwargs['interaction'] = _normalize_create_body(interaction)
            return wrap_sdk_call(super().create, *args, **kwargs)

        def list(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().list, *args, **kwargs)

        def get(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().get, *args, **kwargs)

        def update(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().update, *args, **kwargs)

        def delete(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().delete, *args, **kwargs)

        def run(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().run, *args, **kwargs)

        def list_executions(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().list_executions, *args, **kwargs)


class AsyncGeminiNextGenTriggers(GeneratedAsyncTriggers):
    """Async public triggers resource backed by the NextGen client."""

    def __init__(self, api_client: Any):
        sdk = build_google_genai_async_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_streaming_response)

        async def create(self, *args: Any, **kwargs: Any) -> Any:
            if 'interaction' in kwargs:
                interaction = kwargs['interaction']
                if isinstance(interaction, dict):
                    kwargs['interaction'] = _normalize_create_body(interaction)
            return await async_wrap_sdk_call(super().create, *args, **kwargs)

        async def list(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().list, *args, **kwargs)

        async def get(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().get, *args, **kwargs)

        async def update(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().update, *args, **kwargs)

        async def delete(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().delete, *args, **kwargs)

        async def run(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().run, *args, **kwargs)

        async def list_executions(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().list_executions, *args, **kwargs)



class GeminiNextGenEnvironmentFiles(GeneratedFiles):
    """Environment files resource backed by the NextGen client."""

    def __init__(
        self,
        sdk_config: Any,
        parent_ref: Optional[object] = None,
        api_client: Any = None,
    ):
        super().__init__(sdk_config, parent_ref=parent_ref)
        self._api_client = api_client
        self._internal = GeneratedInternal(sdk_config, parent_ref=parent_ref)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _RawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _RawResponseAccessorProxy(super().with_streaming_response)

        def list(self, *args: Any, **kwargs: Any) -> Any:
            """Lists directory contents or files inside an environment workspace."""
            return wrap_sdk_call(super().list, *args, **kwargs)

    @staticmethod
    def _validate_environment_id(target_env: str) -> str:
        env_id = (
            target_env[len('environments/') :]
            if target_env.startswith('environments/')
            else target_env
        )
        if (
            not env_id
            or any(
                c in ('/', '\\', '?', '#', '%', '{', '}')
                or ord(c) < 0x20
                or ord(c) == 0x7F
                for c in env_id
            )
            or env_id.split(';', 1)[0] in ('.', '..')
        ):
            raise ValueError(f'Invalid environment identifier: {target_env!r}')
        return env_id

    @staticmethod
    def _validate_environment_file_path(path: str) -> str:
        clean_path = path.lstrip('/')
        if not clean_path or clean_path.endswith('/'):
            raise ValueError(f'Invalid environment file path: {path!r}')
        if any(
            c in ('\\', '?', '#', '%', '{', '}')
            or ord(c) < 0x20
            or ord(c) == 0x7F
            for c in clean_path
        ):
            raise ValueError(
                f'Invalid environment file path (disallowed character): {path!r}'
            )
        for segment in clean_path.split('/'):
            if not segment or segment.split(';', 1)[0] in ('.', '..'):
                raise ValueError(
                    f'Invalid environment file path (path traversal): {path!r}'
                )
        return clean_path

    def download(
        self,
        *,
        path: str,
        environment: Optional[str] = None,
        environment_id: Optional[str] = None,
        http_options: Optional[Any] = None,
    ) -> bytes:
        """Downloads binary file content from an environment workspace."""
        if not self._api_client:
            raise AttributeError('api_client is required to download files.')
        target_env = environment or environment_id
        if not target_env:
            raise ValueError('environment or environment_id is required.')
        env_id = self._validate_environment_id(target_env)
        clean_path = self._validate_environment_file_path(path)
        download_path = f'environments/{env_id}/files/{clean_path}?alt=media'
        return self._api_client.download_file(
            download_path,
            http_options=http_options,
        )

    def upload(
        self,
        *,
        path: str,
        file: Union[str, os.PathLike[str], io.IOBase, bytes],
        environment: Optional[str] = None,
        environment_id: Optional[str] = None,
        mime_type: Optional[str] = None,
        overwrite: Optional[bool] = None,
        extract: Optional[bool] = None,
        http_options: Optional[Any] = None,
    ) -> Union[environments.GetEnvironmentFilesResponse, Any]:
        """Uploads a file or extracts an archive inside an environment workspace."""
        if not self._api_client:
            raise AttributeError('api_client is required to upload files.')
        target_env = environment or environment_id
        if not target_env:
            raise ValueError('environment or environment_id is required.')
        clean_env = GeminiNextGenEnvironmentFiles._validate_environment_id(target_env)
        clean_path = GeminiNextGenEnvironmentFiles._validate_environment_file_path(path)

        file_obj: Union[str, io.IOBase]
        if isinstance(file, (bytes, bytearray)):
            file_obj = io.BytesIO(file)
            size_bytes = len(file)
        elif isinstance(file, io.IOBase):
            file_obj = file
            offset = file_obj.tell()
            file_obj.seek(0, os.SEEK_END)
            size_bytes = file_obj.tell() - offset
            file_obj.seek(offset, os.SEEK_SET)
        else:
            fs_path = os.fspath(file)
            if not fs_path or not os.path.isfile(fs_path):
                raise FileNotFoundError(f'{file} is not a valid file path.')
            size_bytes = os.path.getsize(fs_path)
            file_obj = fs_path
            if mime_type is None:
                mime_type, _ = mimetypes.guess_type(fs_path)

        if mime_type is None:
            mime_type = 'application/octet-stream'

        req_api_version = (
            (
                http_options.get('api_version')
                if isinstance(http_options, dict)
                else getattr(http_options, 'api_version', None)
            )
            or self._api_client._http_options.api_version
            or 'v1alpha'
        ).lstrip('/')

        handshake_res = self._internal.start_upload(
            environment=clean_env,
            path=clean_path,
            x_goog_upload_header_content_length=size_bytes,
            x_goog_upload_header_content_type=mime_type,
            api_version=req_api_version,
            extract=extract,
            overwrite=overwrite,
        )

        upload_urls = (
            handshake_res.headers.get('x-goog-upload-url')
            or handshake_res.headers.get('X-Goog-Upload-URL')
        )
        if not upload_urls:
            raise KeyError(
                'Failed to upload file: Upload URL was not returned from the upload request.'
            )
        upload_url = upload_urls[0] if isinstance(upload_urls, list) else upload_urls

        upload_response = self._api_client.upload_file(
            file_obj,
            upload_url,
            size_bytes,
            http_options=http_options,
        )

        body_text = (
            upload_response.response_stream[0]
            if upload_response and upload_response.response_stream
            else '{}'
        )
        try:
            res_json = json.loads(body_text) if body_text else {}
        except Exception:
            return body_text

        if isinstance(res_json, dict):
            if 'files' in res_json and isinstance(res_json['files'], list):
                return environments.GetEnvironmentFilesResponse.model_validate(res_json)
            elif 'name' in res_json or 'path' in res_json:
                file_obj = environments.EnvironmentFile.model_validate(res_json)
                return environments.GetEnvironmentFilesResponse(files=[file_obj])
            elif 'file' in res_json and isinstance(res_json['file'], dict):
                file_obj = environments.EnvironmentFile.model_validate(res_json['file'])
                return environments.GetEnvironmentFilesResponse(files=[file_obj])
        return res_json


class AsyncGeminiNextGenEnvironmentFiles(GeneratedAsyncFiles):
    """Async environment files resource backed by the NextGen client."""

    def __init__(
        self,
        sdk_config: Any,
        parent_ref: Optional[object] = None,
        api_client: Any = None,
    ):
        super().__init__(sdk_config, parent_ref=parent_ref)
        self._api_client = api_client
        self._internal = GeneratedAsyncInternal(sdk_config, parent_ref=parent_ref)

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_streaming_response)

        async def list(self, *args: Any, **kwargs: Any) -> Any:
            """Lists directory contents or files inside an environment workspace."""
            return await async_wrap_sdk_call(super().list, *args, **kwargs)

    async def download(
        self,
        *,
        path: str,
        environment: Optional[str] = None,
        environment_id: Optional[str] = None,
        http_options: Optional[Any] = None,
    ) -> bytes:
        """Downloads binary file content from an environment workspace."""
        if not self._api_client:
            raise AttributeError('api_client is required to download files.')
        target_env = environment or environment_id
        if not target_env:
            raise ValueError('environment or environment_id is required.')
        env_id = GeminiNextGenEnvironmentFiles._validate_environment_id(target_env)
        clean_path = GeminiNextGenEnvironmentFiles._validate_environment_file_path(path)
        download_path = f'environments/{env_id}/files/{clean_path}?alt=media'
        return await self._api_client.async_download_file(
            download_path,
            http_options=http_options,
        )

    async def upload(
        self,
        *,
        path: str,
        file: Union[str, os.PathLike[str], io.IOBase, bytes],
        environment: Optional[str] = None,
        environment_id: Optional[str] = None,
        mime_type: Optional[str] = None,
        overwrite: Optional[bool] = None,
        extract: Optional[bool] = None,
        http_options: Optional[Any] = None,
    ) -> Union[environments.GetEnvironmentFilesResponse, Any]:
        """Uploads a file or extracts an archive inside an environment workspace."""
        if not self._api_client:
            raise AttributeError('api_client is required to upload files.')
        target_env = environment or environment_id
        if not target_env:
            raise ValueError('environment or environment_id is required.')
        clean_env = GeminiNextGenEnvironmentFiles._validate_environment_id(target_env)
        clean_path = GeminiNextGenEnvironmentFiles._validate_environment_file_path(path)

        file_obj: Union[str, io.IOBase]
        if isinstance(file, (bytes, bytearray)):
            file_obj = io.BytesIO(file)
            size_bytes = len(file)
        elif isinstance(file, io.IOBase):
            file_obj = file
            offset = file_obj.tell()
            file_obj.seek(0, os.SEEK_END)
            size_bytes = file_obj.tell() - offset
            file_obj.seek(offset, os.SEEK_SET)
        else:
            fs_path = os.fspath(file)
            if not fs_path or not os.path.isfile(fs_path):
                raise FileNotFoundError(f'{file} is not a valid file path.')
            size_bytes = os.path.getsize(fs_path)
            file_obj = fs_path
            if mime_type is None:
                mime_type, _ = mimetypes.guess_type(fs_path)

        if mime_type is None:
            mime_type = 'application/octet-stream'

        req_api_version = (
            (
                http_options.get('api_version')
                if isinstance(http_options, dict)
                else getattr(http_options, 'api_version', None)
            )
            or self._api_client._http_options.api_version
            or 'v1alpha'
        ).lstrip('/')

        handshake_res = await self._internal.start_upload(
            environment=clean_env,
            path=clean_path,
            x_goog_upload_header_content_length=size_bytes,
            x_goog_upload_header_content_type=mime_type,
            api_version=req_api_version,
            extract=extract,
            overwrite=overwrite,
        )

        upload_urls = (
            handshake_res.headers.get('x-goog-upload-url')
            or handshake_res.headers.get('X-Goog-Upload-URL')
        )
        if not upload_urls:
            raise KeyError(
                'Failed to upload file: Upload URL was not returned from the upload request.'
            )
        upload_url = upload_urls[0] if isinstance(upload_urls, list) else upload_urls

        upload_response = await self._api_client.async_upload_file(
            file_obj,
            upload_url,
            size_bytes,
            http_options=http_options,
        )

        body_text = (
            upload_response.response_stream[0]
            if upload_response and upload_response.response_stream
            else '{}'
        )
        try:
            res_json = json.loads(body_text) if body_text else {}
        except Exception:
            return body_text

        if isinstance(res_json, dict):
            if 'files' in res_json and isinstance(res_json['files'], list):
                return environments.GetEnvironmentFilesResponse.model_validate(res_json)
            elif 'name' in res_json or 'path' in res_json:
                file_obj = environments.EnvironmentFile.model_validate(res_json)
                return environments.GetEnvironmentFilesResponse(files=[file_obj])
            elif 'file' in res_json and isinstance(res_json['file'], dict):
                file_obj = environments.EnvironmentFile.model_validate(res_json['file'])
                return environments.GetEnvironmentFilesResponse(files=[file_obj])
        return res_json


class GeminiNextGenEnvironments(GeneratedEnvironments):
    """Public environments resource backed by the NextGen client."""

    files: GeminiNextGenEnvironmentFiles

    def __init__(self, api_client: Any):
        self._api_client = api_client
        sdk = build_google_genai_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    def _init_sdks(self) -> None:
        self.files = GeminiNextGenEnvironmentFiles(
            self.sdk_configuration,
            parent_ref=self.parent_ref,
            api_client=self._api_client,
        )

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _RawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _RawResponseAccessorProxy(super().with_streaming_response)

        def create_environment(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().create_environment, *args, **kwargs)

        def create(self, *args: Any, **kwargs: Any) -> Any:
            return self.create_environment(*args, **kwargs)

        def list_environments(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().list_environments, *args, **kwargs)

        def list(self, *args: Any, **kwargs: Any) -> Any:
            return self.list_environments(*args, **kwargs)

        def get_environment(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().get_environment, *args, **kwargs)

        def get(self, *args: Any, **kwargs: Any) -> Any:
            return self.get_environment(*args, **kwargs)

        def delete_environment(self, *args: Any, **kwargs: Any) -> Any:
            return wrap_sdk_call(super().delete_environment, *args, **kwargs)

        def delete(self, *args: Any, **kwargs: Any) -> Any:
            return self.delete_environment(*args, **kwargs)


class AsyncGeminiNextGenEnvironments(GeneratedAsyncEnvironments):
    """Async public environments resource backed by the NextGen client."""

    files: AsyncGeminiNextGenEnvironmentFiles

    def __init__(self, api_client: Any):
        self._api_client = api_client
        sdk = build_google_genai_async_client(api_client)
        super().__init__(sdk.sdk_configuration, parent_ref=sdk)

    def _init_sdks(self) -> None:
        self.files = AsyncGeminiNextGenEnvironmentFiles(
            self.sdk_configuration,
            parent_ref=self.parent_ref,
            api_client=self._api_client,
        )

    if not TYPE_CHECKING:
        @property
        def with_raw_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_raw_response)

        @property
        def with_streaming_response(self):
            return _AsyncRawResponseAccessorProxy(super().with_streaming_response)

        async def create_environment(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().create_environment, *args, **kwargs)

        async def create(self, *args: Any, **kwargs: Any) -> Any:
            return await self.create_environment(*args, **kwargs)

        async def list_environments(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().list_environments, *args, **kwargs)

        async def list(self, *args: Any, **kwargs: Any) -> Any:
            return await self.list_environments(*args, **kwargs)

        async def get_environment(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().get_environment, *args, **kwargs)

        async def get(self, *args: Any, **kwargs: Any) -> Any:
            return await self.get_environment(*args, **kwargs)

        async def delete_environment(self, *args: Any, **kwargs: Any) -> Any:
            return await async_wrap_sdk_call(super().delete_environment, *args, **kwargs)

        async def delete(self, *args: Any, **kwargs: Any) -> Any:
            return await self.delete_environment(*args, **kwargs)


def _add_output_properties_if_interaction(value: Any) -> Any:
    normalized = _normalize_interaction_shape(value)
    if normalized is None:
        return value

    steps = _get_value(normalized, 'steps')
    updates = _output_properties_from_steps(steps)
    if not updates:
        return normalized

    return _set_or_copy(normalized, updates)


def _normalize_interaction_shape(value: Any) -> Optional[Any]:
    steps = _get_value(value, 'steps')
    if isinstance(steps, list):
        return value

    model = _get_value(value, 'model')
    if not isinstance(model, str) or model not in _LEGACY_LYRIA_MODELS:
        return None

    outputs = _get_value(value, 'outputs')
    if not isinstance(outputs, list):
        outputs = []

    steps = [{'type': 'model_output', 'content': outputs}] if outputs else []
    if hasattr(value, 'model_copy'):
        return value.model_copy(update={'steps': steps, 'outputs': None})
    if isinstance(value, dict):
        normalized = {**value, 'steps': steps}
        normalized.pop('outputs', None)
        return normalized

    setattr(value, 'steps', steps)
    if hasattr(value, 'outputs'):
        setattr(value, 'outputs', None)
    return value


def _output_properties_from_steps(steps: list[Any]) -> dict[str, Any]:
    text_parts: list[str] = []
    collecting = False

    for step in reversed(steps):
        step_type = _get_value(step, 'type')
        if step_type == 'user_input':
            break
        if step_type == 'thought':
            continue
        if step_type != 'model_output':
            if collecting:
                break
            continue

        content = _get_value(step, 'content')
        if not isinstance(content, list):
            continue

        should_stop = False
        for item in reversed(content):
            item_type = _get_value(item, 'type')
            if item_type != 'text':
                if collecting:
                    should_stop = True
                    break
                continue
            collecting = True
            text = _get_value(item, 'text')
            text_parts.append(text if isinstance(text, str) else '')
        if should_stop:
            break

    updates: dict[str, Any] = {}
    output_text = ''.join(reversed(text_parts))
    if output_text:
        updates['output_text'] = output_text

    output_image = None
    output_audio = None
    output_video = None

    for step in reversed(steps):
        if _get_value(step, 'type') == 'user_input':
            break
        if _get_value(step, 'type') != 'model_output':
            continue

        content = _get_value(step, 'content')
        if not isinstance(content, list):
            continue

        for item in reversed(content):
            content_type = _get_value(item, 'type')
            if content_type == 'image' and output_image is None:
                output_image = item
            if content_type == 'audio' and output_audio is None:
                output_audio = item
            if content_type == 'video' and output_video is None:
                output_video = item

    if output_image is not None:
        updates['output_image'] = output_image
    if output_audio is not None:
        updates['output_audio'] = output_audio
    if output_video is not None:
        updates['output_video'] = output_video

    return updates


def _get_value(value: Any, name: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


# Allowed create() body keys, derived from the generated request models so the
# set tracks the schema; output-only fields are excluded.
_CREATE_BODY_KEYS = frozenset(
    field.alias or name
    for model in (
        interactions.CreateModelInteraction,
        interactions.CreateAgentInteraction,
    )
    for name, field in model.model_fields.items()
)


def _normalize_create_body(body: dict[str, Any]) -> dict[str, Any]:
    unknown = set(body) - _CREATE_BODY_KEYS
    if unknown:
        raise TypeError(
            'create() got unexpected keyword argument(s): '
            + ', '.join(sorted(unknown))
            + '. Use extra_body=... to send additional request body fields.'
        )

    input_value = body.get('input')
    if not _is_content_list(input_value):
        return body

    normalized_content = [_normalize_content_block(item) for item in input_value]
    return {**body, 'input': [{'type': 'user_input', 'content': normalized_content}]}


def _normalize_content_block(value: dict[str, Any]) -> dict[str, Any]:
    if 'text' in value and 'type' not in value:
        return {**value, 'type': 'text'}
    return value



def _is_content_list(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(_is_content_block(item) for item in value)
    )


def _is_content_block(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    if _is_step_block(value):
        return False
    if 'role' in value or 'content' in value:
        return False
    return True


def _is_step_block(value: dict[str, Any]) -> bool:
    return value.get('type') in {
        'user_input',
        'system_input',
        'model_output',
        'thought',
        'function_call',
        'code_execution_call',
        'url_context_call',
        'mcp_server_tool_call',
        'google_search_call',
        'file_search_call',
        'google_maps_call',
        'function_result',
        'code_execution_result',
        'url_context_result',
        'google_search_result',
        'mcp_server_tool_result',
        'file_search_result',
        'google_maps_result',
    }


def _optional_bool(value: Any, default: Optional[bool] = None) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    return default


def _optional_str(value: Any) -> Optional[str]:
    if isinstance(value, str):
        return value
    return None


def _set_or_copy(target: Any, updates: dict[str, Any]) -> Any:
    if hasattr(target, 'model_copy'):
        return target.model_copy(update=updates)
    if isinstance(target, dict):
        return {**target, **updates}
    for name, value in updates.items():
        setattr(target, name, value)
    return target
