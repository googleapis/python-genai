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

"""Google Gen AI SDK"""

import importlib
from typing import Any, TYPE_CHECKING

from . import version

if TYPE_CHECKING:
  from . import types  # pylint: disable=g-import-not-at-top
  from .client import Client  # pylint: disable=g-import-not-at-top


__version__ = version.__version__

__all__ = [
    'Client',
    'agents',
    'credentials',
    'decisions',
    'environments',
    'interactions',
    'triggers',
    'types',
    'voices',
    'webhooks',
]

_LAZY_SUBMODULES = frozenset({
    '_adapters',
    '_api_client',
    '_api_module',
    '_base_transformers',
    '_base_url',
    '_common',
    '_extra_utils',
    '_live_converters',
    '_mcp_utils',
    '_operations_converters',
    '_replay_api_client',
    '_tokens_converters',
    '_transformers',
    'agents',
    'batches',
    'caches',
    'chats',
    'client',
    'credentials',
    'decisions',
    'documents',
    'environments',
    'errors',
    'file_search_stores',
    'files',
    'interactions',
    'live',
    'live_music',
    'models',
    'operations',
    'pagers',
    'tokens',
    'triggers',
    'tunings',
    'types',
    'voices',
    'webhooks',
})


_import_module = importlib.import_module


def __getattr__(name: str) -> Any:
  if name == 'Client':
    from .client import Client  # pylint: disable=g-import-not-at-top

    if (
        isinstance(Client, type)
        and Client.__module__ == f'{__name__}.client'
        and Client.__qualname__ == 'Client'
    ):
      globals()['Client'] = Client
    return Client
  if name in _LAZY_SUBMODULES:
    module = _import_module(f'.{name}', __name__)
    globals()[name] = module
    return module
  raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


def __dir__() -> list[str]:  # pylint: disable=invalid-name
  return sorted(set(globals()) | set(__all__) | _LAZY_SUBMODULES)
