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
"""Expose Google GenAI agent types."""

from ._gaos.models.createagent import (
    CreateAgentRequestParam,
)
from ._gaos.models.listagents import (
    ListAgentsRequestParam as AgentListParams,
)
from ._gaos.models.listagenttemplates import (
    ListAgentTemplatesRequestParam as AgentTemplateListParams,
)
from ._gaos.models.updateagent import (
    UpdateAgentRequestParam,
)
from ._gaos.models.updateagenttemplate import (
    UpdateAgentTemplateRequestParam,
)
from ._gaos.types.agents import (
    Agent,
    AgentConfig,
    AgentConfigParam,
    AgentEnvironment,
    AgentEnvironmentParam,
    AgentParam,
    AgentParam as AgentCreateParams,
    AgentTemplate,
    AgentTemplateCreateParams,
    AgentTemplateCreateParamsParam,
    AgentTemplateListResponse,
    AgentTemplateUpdate,
    AgentTemplateUpdateParam,
    AgentTemplateUpdateParam as AgentTemplateUpdateParams,
    AgentUpdate,
    AgentUpdateParam,
    AgentUpdateParam as AgentUpdateParams,
    BaseEnvironment,
    BaseEnvironmentParam,
)
from ._gaos.types.agents.agentlistresponse import (
    AgentListResponse,
)
from ._gaos.types.agents.agenttool import (
    AgentTool,
    AgentToolParam,
)
from ._gaos.types.interactions.empty import (
    Empty as AgentDeleteResponse,
)

AgentTemplateDeleteResponse = AgentDeleteResponse

__all__ = [
    "Agent",
    "AgentConfig",
    "AgentConfigParam",
    "AgentCreateParams",
    "AgentDeleteResponse",
    "AgentEnvironment",
    "AgentEnvironmentParam",
    "AgentListParams",
    "AgentListResponse",
    "AgentParam",
    "AgentTemplate",
    "AgentTemplateCreateParams",
    "AgentTemplateCreateParamsParam",
    "AgentTemplateDeleteResponse",
    "AgentTemplateListParams",
    "AgentTemplateListResponse",
    "AgentTemplateUpdate",
    "AgentTemplateUpdateParam",
    "AgentTemplateUpdateParams",
    "AgentTool",
    "AgentToolParam",
    "AgentUpdate",
    "AgentUpdateParam",
    "AgentUpdateParams",
    "BaseEnvironment",
    "BaseEnvironmentParam",
    "CreateAgentRequestParam",
    "UpdateAgentRequestParam",
    "UpdateAgentTemplateRequestParam",
]
