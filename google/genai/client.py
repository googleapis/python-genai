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

from __future__ import annotations

import os
from typing import Any, Optional, TYPE_CHECKING, Union
import warnings

import google.auth
import pydantic

from . import _common
from ._api_client import BaseApiClient
from ._base_url import get_base_url
from .types import HttpOptions, HttpOptionsDict, HttpRetryOptions

if TYPE_CHECKING:
  from ._gaos.google_genai import (
      AsyncGeminiNextGenAgents,
      AsyncGeminiNextGenCredentials,
      AsyncGeminiNextGenDecisions,
      AsyncGeminiNextGenEnvironments,
      AsyncGeminiNextGenInteractions,
      AsyncGeminiNextGenTriggers,
      AsyncGeminiNextGenVoices,
      AsyncGeminiNextGenWebhooks,
      GeminiNextGenAgents,
      GeminiNextGenCredentials,
      GeminiNextGenDecisions,
      GeminiNextGenEnvironments,
      GeminiNextGenInteractions,
      GeminiNextGenTriggers,
      GeminiNextGenVoices,
      GeminiNextGenWebhooks,
  )
  from ._gaos.sdk import AsyncGenAI as AsyncGeminiNextGenAPI
  from ._gaos.sdk import GenAI as GeminiNextGenAPI
  from ._replay_api_client import ReplayApiClient
  from .batches import AsyncBatches, Batches
  from .caches import AsyncCaches, Caches
  from .chats import AsyncChats, Chats
  from .file_search_stores import AsyncFileSearchStores, FileSearchStores
  from .files import AsyncFiles, Files
  from .live import AsyncLive
  from .models import AsyncModels, Models
  from .operations import AsyncOperations, Operations
  from .tokens import AsyncTokens, Tokens
  from .tunings import AsyncTunings, Tunings

_agent_experimental_warned = False
_trigger_experimental_warned = False
_environment_experimental_warned = False
_credential_experimental_warned = False


class AsyncClient:
  """Client for making asynchronous (non-blocking) requests."""

  def __init__(self, api_client: BaseApiClient):

    self._api_client = api_client
    self._models: Optional[AsyncModels] = None
    self._tunings: Optional[AsyncTunings] = None
    self._caches: Optional[AsyncCaches] = None
    self._batches: Optional[AsyncBatches] = None
    self._files: Optional[AsyncFiles] = None
    self._file_search_stores: Optional[AsyncFileSearchStores] = None
    self._live: Optional[AsyncLive] = None
    self._tokens: Optional[AsyncTokens] = None
    self._operations: Optional[AsyncOperations] = None
    self._nextgen_client_instance: Optional[AsyncGeminiNextGenAPI] = None
    self._agents: Optional[AsyncGeminiNextGenAgents] = None
    self._interactions: Optional[AsyncGeminiNextGenInteractions] = None
    self._webhooks: Optional[AsyncGeminiNextGenWebhooks] = None
    self._triggers: Optional[AsyncGeminiNextGenTriggers] = None
    self._environments: Optional[AsyncGeminiNextGenEnvironments] = None
    self._credentials: Optional[AsyncGeminiNextGenCredentials] = None
    self._voices: Optional[AsyncGeminiNextGenVoices] = None
    self._decisions: Optional[AsyncGeminiNextGenDecisions] = None

  @property
  def _nextgen_client(self) -> AsyncGeminiNextGenAPI:
    if self._nextgen_client_instance is None:
      from ._gaos.google_genai import build_google_genai_async_client

      self._nextgen_client_instance = build_google_genai_async_client(
          self._api_client
      )
    return self._nextgen_client_instance

  @property
  def interactions(self) -> AsyncGeminiNextGenInteractions:
    if self._interactions is None:
      from ._gaos.google_genai import AsyncGeminiNextGenInteractions

      self._interactions = AsyncGeminiNextGenInteractions(self._api_client)
    return self._interactions

  @property
  def webhooks(self) -> AsyncGeminiNextGenWebhooks:
    if self._webhooks is None:
      from ._gaos.google_genai import AsyncGeminiNextGenWebhooks

      self._webhooks = AsyncGeminiNextGenWebhooks(self._api_client)
    return self._webhooks

  @property
  def agents(self) -> AsyncGeminiNextGenAgents:
    global _agent_experimental_warned
    if not _agent_experimental_warned:
      _agent_experimental_warned = True
      warnings.warn(
          'Agents usage is experimental and may change in future versions.',
          category=UserWarning,
          stacklevel=1,
      )
    if self._agents is None:
      from ._gaos.google_genai import AsyncGeminiNextGenAgents

      self._agents = AsyncGeminiNextGenAgents(self._api_client)
    return self._agents

  @property
  def triggers(self) -> AsyncGeminiNextGenTriggers:
    global _trigger_experimental_warned
    if not _trigger_experimental_warned:
      _trigger_experimental_warned = True
      warnings.warn(
          'Triggers usage is experimental and may change in future versions.',
          category=UserWarning,
          stacklevel=1,
      )
    if self._triggers is None:
      from ._gaos.google_genai import AsyncGeminiNextGenTriggers

      self._triggers = AsyncGeminiNextGenTriggers(self._api_client)
    return self._triggers

  @property
  def environments(self) -> AsyncGeminiNextGenEnvironments:
    """Environments resource."""
    global _environment_experimental_warned
    if not _environment_experimental_warned:
      _environment_experimental_warned = True
      warnings.warn(
          'Environments usage is experimental and may change in future versions.',
          category=UserWarning,
          stacklevel=1,
      )
    if self._environments is None:
      from ._gaos.google_genai import AsyncGeminiNextGenEnvironments

      self._environments = AsyncGeminiNextGenEnvironments(self._api_client)
    return self._environments

  @property
  def credentials(self) -> AsyncGeminiNextGenCredentials:
    """Credentials resource."""
    global _credential_experimental_warned
    if not _credential_experimental_warned:
      _credential_experimental_warned = True
      warnings.warn(
          'Credentials usage is experimental and may change in future versions.',
          category=UserWarning,
          stacklevel=1,
      )
    if self._credentials is None:
      from ._gaos.google_genai import AsyncGeminiNextGenCredentials

      self._credentials = AsyncGeminiNextGenCredentials(self._api_client)
    return self._credentials

  @property
  def voices(self) -> AsyncGeminiNextGenVoices:
    """Voices resource."""
    if self._voices is None:
      from ._gaos.google_genai import AsyncGeminiNextGenVoices

      self._voices = AsyncGeminiNextGenVoices(self._api_client)
    return self._voices

  @property
  def decisions(self) -> AsyncGeminiNextGenDecisions:
    """Decisions resource."""
    if self._decisions is None:
      from ._gaos.google_genai import AsyncGeminiNextGenDecisions

      self._decisions = AsyncGeminiNextGenDecisions(self._api_client)
    return self._decisions

  @property
  def models(self) -> AsyncModels:
    if self._models is None:
      from .models import AsyncModels

      self._models = AsyncModels(self._api_client)
    return self._models

  @property
  def tunings(self) -> AsyncTunings:
    if self._tunings is None:
      from .tunings import AsyncTunings

      self._tunings = AsyncTunings(self._api_client)
    return self._tunings

  @property
  def caches(self) -> AsyncCaches:
    if self._caches is None:
      from .caches import AsyncCaches

      self._caches = AsyncCaches(self._api_client)
    return self._caches

  @property
  def file_search_stores(self) -> AsyncFileSearchStores:
    if self._file_search_stores is None:
      from .file_search_stores import AsyncFileSearchStores

      self._file_search_stores = AsyncFileSearchStores(self._api_client)
    return self._file_search_stores

  @property
  def batches(self) -> AsyncBatches:
    if self._batches is None:
      from .batches import AsyncBatches

      self._batches = AsyncBatches(self._api_client)
    return self._batches

  @property
  def chats(self) -> AsyncChats:
    from .chats import AsyncChats

    return AsyncChats(modules=self.models)

  @property
  def files(self) -> AsyncFiles:
    if self._files is None:
      from .files import AsyncFiles

      self._files = AsyncFiles(self._api_client)
    return self._files

  @property
  def live(self) -> AsyncLive:
    if self._live is None:
      from .live import AsyncLive

      self._live = AsyncLive(self._api_client)
    return self._live

  @property
  def auth_tokens(self) -> AsyncTokens:
    if self._tokens is None:
      from .tokens import AsyncTokens

      self._tokens = AsyncTokens(self._api_client)
    return self._tokens

  @property
  def operations(self) -> AsyncOperations:
    if self._operations is None:
      from .operations import AsyncOperations

      self._operations = AsyncOperations(self._api_client)
    return self._operations

  @property
  def is_default_api_version(self) -> bool:
    """Returns True if no API version was explicitly configured.

    Specifically, returns True when no API version was configured via
    `http_options` or the `GOOGLE_GENAI_API_VERSION` environment variable, so
    the client is using the SDK's default API version for its backend.
    """
    return self._api_client.is_default_api_version

  async def aclose(self) -> None:
    """Closes the async client explicitly.

    However, it doesn't close the sync client, which can be closed using the
    Client.close() method or using the context manager.

    Usage:
    .. code-block:: python

      from google.genai import Client

      async_client = Client(
          enterprise=True, project='my-project-id', location='us-central1'
      ).aio
      response_1 = await async_client.models.generate_content(
          model='gemini-3.8-flash',
          contents='Hello World',
      )
      response_2 = await async_client.models.generate_content(
          model='gemini-3.8-flash',
          contents='Hello World',
      )
      # Close the client to release resources.
      await async_client.aclose()
    """
    await self._api_client.aclose()

  async def __aenter__(self) -> 'AsyncClient':
    return self

  async def __aexit__(self, *args: Any, **kwargs: Any) -> None:
    del args, kwargs
    await self.aclose()


class DebugConfig(pydantic.BaseModel):
  """Configuration options that change client network behavior when testing."""

  client_mode: Optional[str] = pydantic.Field(
      default_factory=lambda: os.getenv('GOOGLE_GENAI_CLIENT_MODE', None)
  )

  replays_directory: Optional[str] = pydantic.Field(
      default_factory=lambda: os.getenv('GOOGLE_GENAI_REPLAYS_DIRECTORY', None)
  )

  replay_id: Optional[str] = pydantic.Field(
      default_factory=lambda: os.getenv('GOOGLE_GENAI_REPLAY_ID', None)
  )


class Client:
  """Client for making synchronous requests.

  Use this client to make a request to the Gemini Developer API or Gemini
  platform and then wait for the response.

  To initialize the client, provide the required arguments either directly
  or by using environment variables. Gemini Developer API and Gemini Enterprise
  API users can pass `api_key="your-api-key"` or define
  `GOOGLE_API_KEY="your-api-key"` as an environment variable.

  Gemini platform API users can provide input arguments as `enterprise=True,
  project="your-project-id", location="us-central1"` or by defining
  `GOOGLE_GENAI_USE_ENTERPRISE=true`, `GOOGLE_CLOUD_PROJECT` and
  `GOOGLE_CLOUD_LOCATION` environment variables.

  Attributes:
    api_key: The `API key <https://aistudio.google.com/docs/api-key>`_ to use
      for authentication.
    enterprise (bool): Indicates whether the client should use the Gemini
      platform endpoints. Defaults to False (uses Gemini Developer API
      endpoints). When `enterprise` and `vertexai` are both set, and they have
      conflicting values, a `ValueError` will be raised.
    vertexai (bool): Legacy flag for `enterprise`.
    credentials: The credentials to use for authentication when calling the
      Gemini platform APIs. Credentials can be obtained from environment
      variables and default credentials. For more information, see `Set up
      Application Default Credentials
      <https://cloud.google.com/docs/authentication/provide-credentials-adc>`_.
      Applies to the Gemini Enterprise API only.
    project: The `Google Cloud project ID
      <https://cloud.google.com/vertex-ai/docs/start/cloud-environment>`_ to use
      for quota. Can be obtained from environment variables (for example,
      ``GOOGLE_CLOUD_PROJECT``). Applies to the Gemini Enterprise API only. Find
      your `Google Cloud project ID
      <https://cloud.google.com/resource-manager/docs/creating-managing-projects#identifying_projects>`_.
    location: The `location
      <https://cloud.google.com/vertex-ai/generative-ai/docs/learn/locations>`_
      to send API requests to (for example, ``us-central1``). Can be obtained
      from environment variables. Applies to the Gemini Enterprise API only.
    debug_config: Config settings that control network behavior of the client.
      This is typically used when running test code.
    http_options: Http options to use for the client. These options will be
      applied to all requests made by the client. Example usage: `client =
      genai.Client(http_options=types.HttpOptions(api_version='v1'))`.

  Usage for the Gemini Developer API:

  .. code-block:: python

    from google import genai

    client = genai.Client(api_key='my-api-key')

  Usage for the Gemini platform API:

  .. code-block:: python

    from google import genai

    client = genai.Client(
        enterprise=True, project='my-project-id', location='us-central1'
    )
  """

  def __init__(
      self,
      *,
      enterprise: Optional[bool] = None,
      vertexai: Optional[bool] = None,
      api_key: Optional[str] = None,
      credentials: Optional[google.auth.credentials.Credentials] = None,
      project: Optional[str] = None,
      location: Optional[str] = None,
      debug_config: Optional[DebugConfig] = None,
      http_options: Optional[Union[HttpOptions, HttpOptionsDict]] = None,
  ):
    """Initializes the client.

    Args:
       enterprise (bool): Indicates whether the client should use the Gemini
         platform endpoints. Defaults to False (uses Gemini Developer API
         endpoints). When `enterprise` and `vertexai` are both set, and they
         have conflicting values, a `ValueError` will be raised.
       vertexai (bool): Legacy flag for `enterprise`.
       api_key (str): The `API key <https://aistudio.google.com/docs/api-key>`_
         to use for authentication.
       credentials (google.auth.credentials.Credentials): The credentials to use
         for authentication when calling the Gemini Enterprise API. Credentials
         can be obtained from environment variables and default credentials. For
         more information, see `Set up Application Default Credentials
         <https://cloud.google.com/docs/authentication/provide-credentials-adc>`_.
         Applies to the Gemini Enterprise API only.
       project (str): The `Google Cloud project ID
         <https://cloud.google.com/vertex-ai/docs/start/cloud-environment>`_ to
         use for quota. Can be obtained from environment variables (for example,
         ``GOOGLE_CLOUD_PROJECT``). Applies to the Gemini Enterprise API only.
       location (str): The `location
         <https://cloud.google.com/vertex-ai/generative-ai/docs/learn/locations>`_
         to send API requests to (for example, ``us-central1``). Can be obtained
         from environment variables. Applies to the Gemini Enterprise API only.
       debug_config (DebugConfig): Config settings that control network behavior
         of the client. This is typically used when running test code.
       http_options (Union[HttpOptions, HttpOptionsDict]): Http options to use
         for the client.
    """

    self._debug_config = debug_config or DebugConfig()

    if enterprise is not None and vertexai is not None and enterprise != vertexai:
      raise ValueError(
          'enterprise and vertexai flags have conflicting values, please set'
          ' enterprise value only.'
      )

    resolved_vertexai = enterprise if enterprise is not None else vertexai

    if isinstance(http_options, dict):
      http_options = HttpOptions(**http_options)

    base_url = get_base_url(resolved_vertexai or False, http_options)
    if base_url:
      if http_options:
        http_options.base_url = base_url
      else:
        http_options = HttpOptions(base_url=base_url)

    self._api_client = self._get_api_client(
        vertexai=resolved_vertexai,
        api_key=api_key,
        credentials=credentials,
        project=project,
        location=location,
        debug_config=self._debug_config,
        http_options=http_options,
    )

    self._aio = AsyncClient(self._api_client)
    self._models: Optional[Models] = None
    self._tunings: Optional[Tunings] = None
    self._caches: Optional[Caches] = None
    self._file_search_stores: Optional[FileSearchStores] = None
    self._batches: Optional[Batches] = None
    self._files: Optional[Files] = None
    self._tokens: Optional[Tokens] = None
    self._operations: Optional[Operations] = None
    self._nextgen_client_instance: Optional[GeminiNextGenAPI] = None
    self._agents: Optional[GeminiNextGenAgents] = None
    self._interactions: Optional[GeminiNextGenInteractions] = None
    self._webhooks: Optional[GeminiNextGenWebhooks] = None
    self._triggers: Optional[GeminiNextGenTriggers] = None
    self._environments: Optional[GeminiNextGenEnvironments] = None
    self._credentials: Optional[GeminiNextGenCredentials] = None
    self._voices: Optional[GeminiNextGenVoices] = None
    self._decisions: Optional[GeminiNextGenDecisions] = None

  @staticmethod
  def _get_api_client(
      vertexai: Optional[bool] = None,
      api_key: Optional[str] = None,
      credentials: Optional[google.auth.credentials.Credentials] = None,
      project: Optional[str] = None,
      location: Optional[str] = None,
      debug_config: Optional[DebugConfig] = None,
      http_options: Optional[HttpOptions] = None,
  ) -> BaseApiClient:
    if debug_config and debug_config.client_mode in [
        'record',
        'replay',
        'auto',
    ]:
      from ._replay_api_client import ReplayApiClient

      return ReplayApiClient(
          mode=debug_config.client_mode,  # type: ignore[arg-type]
          replay_id=debug_config.replay_id,  # type: ignore[arg-type]
          replays_directory=debug_config.replays_directory,
          vertexai=vertexai,  # type: ignore[arg-type]
          api_key=api_key,
          credentials=credentials,
          project=project,
          location=location,
          http_options=http_options,
      )

    return BaseApiClient(
        vertexai=vertexai,
        api_key=api_key,
        credentials=credentials,
        project=project,
        location=location,
        http_options=http_options,
    )

  @property
  def _nextgen_client(self) -> GeminiNextGenAPI:
    if self._nextgen_client_instance is None:
      from ._gaos.google_genai import build_google_genai_client

      self._nextgen_client_instance = build_google_genai_client(
          self._api_client
      )
    return self._nextgen_client_instance

  @property
  def interactions(self) -> GeminiNextGenInteractions:
    if self._interactions is None:
      from ._gaos.google_genai import GeminiNextGenInteractions

      self._interactions = GeminiNextGenInteractions(self._api_client)
    return self._interactions

  @property
  def webhooks(self) -> GeminiNextGenWebhooks:
    if self._webhooks is None:
      from ._gaos.google_genai import GeminiNextGenWebhooks

      self._webhooks = GeminiNextGenWebhooks(self._api_client)
    return self._webhooks

  @property
  def agents(self) -> GeminiNextGenAgents:
    global _agent_experimental_warned
    if not _agent_experimental_warned:
      _agent_experimental_warned = True
      warnings.warn(
        'Agents usage is experimental and may change in future versions.',
        category=UserWarning,
        stacklevel=2,
      )
    if self._agents is None:
      from ._gaos.google_genai import GeminiNextGenAgents

      self._agents = GeminiNextGenAgents(self._api_client)
    return self._agents

  @property
  def triggers(self) -> GeminiNextGenTriggers:
    global _trigger_experimental_warned
    if not _trigger_experimental_warned:
      _trigger_experimental_warned = True
      warnings.warn(
          'Triggers usage is experimental and may change in future versions.',
          category=UserWarning,
          stacklevel=2,
      )
    if self._triggers is None:
      from ._gaos.google_genai import GeminiNextGenTriggers

      self._triggers = GeminiNextGenTriggers(self._api_client)
    return self._triggers

  @property
  def environments(self) -> GeminiNextGenEnvironments:
    global _environment_experimental_warned
    if not _environment_experimental_warned:
      _environment_experimental_warned = True
      warnings.warn(
          'Environments usage is experimental and may change in future versions.',
          category=UserWarning,
          stacklevel=2,
      )
    if self._environments is None:
      from ._gaos.google_genai import GeminiNextGenEnvironments

      self._environments = GeminiNextGenEnvironments(self._api_client)
    return self._environments

  @property
  def credentials(self) -> GeminiNextGenCredentials:
    global _credential_experimental_warned
    if not _credential_experimental_warned:
      _credential_experimental_warned = True
      warnings.warn(
          'Credentials usage is experimental and may change in future versions.',
          category=UserWarning,
          stacklevel=2,
      )
    if self._credentials is None:
      from ._gaos.google_genai import GeminiNextGenCredentials

      self._credentials = GeminiNextGenCredentials(self._api_client)
    return self._credentials

  @property
  def voices(self) -> GeminiNextGenVoices:
    if self._voices is None:
      from ._gaos.google_genai import GeminiNextGenVoices

      self._voices = GeminiNextGenVoices(self._api_client)
    return self._voices

  @property
  def decisions(self) -> GeminiNextGenDecisions:
    """Decisions resource."""
    if self._decisions is None:
      from ._gaos.google_genai import GeminiNextGenDecisions

      self._decisions = GeminiNextGenDecisions(self._api_client)
    return self._decisions

  @property
  def chats(self) -> Chats:
    from .chats import Chats

    return Chats(modules=self.models)

  @property
  def aio(self) -> AsyncClient:
    return self._aio

  @property
  def models(self) -> Models:
    if self._models is None:
      from .models import Models

      self._models = Models(self._api_client)
    return self._models

  @property
  def tunings(self) -> Tunings:
    if self._tunings is None:
      from .tunings import Tunings

      self._tunings = Tunings(self._api_client)
    return self._tunings

  @property
  def caches(self) -> Caches:
    if self._caches is None:
      from .caches import Caches

      self._caches = Caches(self._api_client)
    return self._caches

  @property
  def file_search_stores(self) -> FileSearchStores:
    if self._file_search_stores is None:
      from .file_search_stores import FileSearchStores

      self._file_search_stores = FileSearchStores(self._api_client)
    return self._file_search_stores

  @property
  def batches(self) -> Batches:
    if self._batches is None:
      from .batches import Batches

      self._batches = Batches(self._api_client)
    return self._batches

  @property
  def files(self) -> Files:
    if self._files is None:
      from .files import Files

      self._files = Files(self._api_client)
    return self._files

  @property
  def auth_tokens(self) -> Tokens:
    if self._tokens is None:
      from .tokens import Tokens

      self._tokens = Tokens(self._api_client)
    return self._tokens

  @property
  def operations(self) -> Operations:
    if self._operations is None:
      from .operations import Operations

      self._operations = Operations(self._api_client)
    return self._operations

  @property
  def vertexai(self) -> bool:
    """Returns whether the client is using the Gemini Enterprise API."""
    return self._api_client.vertexai or False

  @property
  def is_default_api_version(self) -> bool:
    """Returns True if no API version was explicitly configured.

    Specifically, returns True when no API version was configured via
    `http_options` or the `GOOGLE_GENAI_API_VERSION` environment variable, so
    the client is using the SDK's default API version for its backend.
    """
    return self._api_client.is_default_api_version

  def close(self) -> None:
    """Closes the synchronous client explicitly.

    However, it doesn't close the async client, which can be closed using the
    Client.aio.aclose() method or using the async context manager.

    Usage:
    .. code-block:: python

      from google.genai import Client

      client = Client(
          enterprise=True, project='my-project-id', location='us-central1'
      )
      response_1 = client.models.generate_content(
          model='gemini-3.8-flash',
          contents='Hello World',
      )
      response_2 = client.models.generate_content(
          model='gemini-3.8-flash',
          contents='Hello World',
      )
      # Close the client to release resources.
      client.close()
    """
    self._api_client.close()

  def __enter__(self) -> 'Client':
    return self

  def __exit__(self, *args: Any, **kwargs: Any) -> None:
    del args, kwargs
    self.close()

  def __del__(self) -> None:
    try:
      self.close()
    except Exception:
      pass


_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    'AsyncBatches': ('.batches', 'AsyncBatches'),
    'AsyncCaches': ('.caches', 'AsyncCaches'),
    'AsyncChats': ('.chats', 'AsyncChats'),
    'AsyncFileSearchStores': ('.file_search_stores', 'AsyncFileSearchStores'),
    'AsyncFiles': ('.files', 'AsyncFiles'),
    'AsyncLive': ('.live', 'AsyncLive'),
    'AsyncModels': ('.models', 'AsyncModels'),
    'AsyncOperations': ('.operations', 'AsyncOperations'),
    'AsyncTokens': ('.tokens', 'AsyncTokens'),
    'AsyncTunings': ('.tunings', 'AsyncTunings'),
    'Batches': ('.batches', 'Batches'),
    'Caches': ('.caches', 'Caches'),
    'Chats': ('.chats', 'Chats'),
    'FileSearchStores': ('.file_search_stores', 'FileSearchStores'),
    'Files': ('.files', 'Files'),
    'Models': ('.models', 'Models'),
    'Operations': ('.operations', 'Operations'),
    'ReplayApiClient': ('._replay_api_client', 'ReplayApiClient'),
    'Tokens': ('.tokens', 'Tokens'),
    'Tunings': ('.tunings', 'Tunings'),
}


def __getattr__(name: str) -> Any:  # pylint: disable=invalid-name
  target = _LAZY_EXPORTS.get(name)
  if target is None:
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
  import importlib  # pylint: disable=g-import-not-at-top

  module_name, attr_name = target
  value = getattr(importlib.import_module(module_name, __package__), attr_name)
  globals()[name] = value
  return value


def __dir__() -> list[str]:  # pylint: disable=invalid-name
  return sorted(set(globals()) | set(_LAZY_EXPORTS))
