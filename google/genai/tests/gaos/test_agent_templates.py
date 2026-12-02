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
"""Unit tests for Agent Templates CRUD and templated Agents in the public SDK."""

from __future__ import annotations

import json
from typing import Any

import pytest

from ... import agents
from . import conftest


def _agent_templates_handler(
    req: conftest.CapturedRequest,
    unused_server: conftest.MockGaosServer,
) -> dict[str, Any]:
  """Returns canned AgentTemplate and Agent responses for GAOS requests."""
  method = req["method"]
  path = req["path"]
  payload = json.loads(req["body"].decode("utf-8")) if req["body"] else {}
  if method == "POST" and path == "/v1beta/agents/templates":
    if payload.get("from_agent"):
      return {"id": "snapshot-tmpl@v1"}
    return {
        "id": "video-agent@v1",
        "base_agent": "antigravity-preview-09-2026",
        "system_instruction": "Analyze video.",
    }
  if method == "GET" and path.startswith("/v1beta/agents/templates?"):
    return {
        "agent_templates": [{"id": "video-agent@v1"}],
        "next_page_token": "tok2",
    }
  if method == "GET" and path == "/v1beta/agents/templates/video-agent@v1":
    return {"id": "video-agent@v1"}
  if method == "PATCH" and path.startswith(
      "/v1beta/agents/templates/video-agent"
  ):
    return {
        "id": "video-agent@v2",
        "system_instruction": "Updated instruction.",
    }
  if method == "DELETE" and path == "/v1beta/agents/templates/video-agent":
    return {}
  if method == "POST" and path == "/v1beta/agents":
    return {"id": "my-agent", "template": "video-agent@v1"}
  if method == "GET" and path.startswith("/v1beta/agents?"):
    return {"agents": [{"id": "my-agent", "template": "video-agent@v1"}]}
  if method == "PATCH" and path.startswith("/v1beta/agents/my-agent"):
    return {"id": "my-agent", "template": "video-agent@v2"}
  raise AssertionError(f"Unexpected request: {method} {path}")


def test_agent_templates_crud(mock_gaos_server: conftest.MockGaosServer):
  """Verifies full CRUD lifecycle on client.agents.templates."""
  mock_gaos_server.handler_fn = _agent_templates_handler
  client = mock_gaos_server.client

  created = client.agents.templates.create(
      id="video-agent",
      base_agent="antigravity-preview-09-2026",
      system_instruction="Analyze video.",
  )
  assert created.id == "video-agent@v1"

  snapshotted = client.agents.templates.create(
      id="snapshot-tmpl",
      from_agent="existing-agent",
  )
  assert snapshotted.id == "snapshot-tmpl@v1"

  listed = client.agents.templates.list(page_size=10, page_token="tok1")
  assert listed.agent_templates is not None
  assert len(listed.agent_templates) == 1
  assert listed.agent_templates[0].id == "video-agent@v1"
  assert listed.next_page_token == "tok2"

  fetched = client.agents.templates.get(id="video-agent@v1")
  assert fetched.id == "video-agent@v1"

  updated = client.agents.templates.update(
      id="video-agent",
      system_instruction="Updated instruction.",
      update_mask="system_instruction",
  )
  assert updated.id == "video-agent@v2"

  client.agents.templates.delete(id="video-agent")

  assert mock_gaos_server.captured == [
      "POST /v1beta/agents/templates",
      "POST /v1beta/agents/templates",
      "GET /v1beta/agents/templates?page_size=10&page_token=tok1",
      "GET /v1beta/agents/templates/video-agent@v1",
      (
          "PATCH"
          " /v1beta/agents/templates/video-agent?update_mask=system_instruction"
      ),
      "DELETE /v1beta/agents/templates/video-agent",
  ]
  assert mock_gaos_server.captured_bodies[0] == {
      "id": "video-agent",
      "base_agent": "antigravity-preview-09-2026",
      "system_instruction": "Analyze video.",
  }
  assert mock_gaos_server.captured_bodies[1] == {
      "id": "snapshot-tmpl",
      "from_agent": "existing-agent",
  }
  assert mock_gaos_server.captured_bodies[2] == {
      "system_instruction": "Updated instruction.",
  }


def test_templated_agents_create_list_and_update(
    mock_gaos_server: conftest.MockGaosServer,
):
  """Verifies creating, filtering, and rolling out templated agents."""
  mock_gaos_server.handler_fn = _agent_templates_handler
  client = mock_gaos_server.client

  agent = client.agents.create(id="my-agent", template="video-agent@v1")
  assert agent.template == "video-agent@v1"

  listed = client.agents.list(template="video-agent@v1")
  assert listed.agents is not None
  assert len(listed.agents) == 1
  assert listed.agents[0].id == "my-agent"

  updated = client.agents.update(
      id="my-agent",
      template="video-agent@v2",
      update_mask="template",
  )
  assert updated.template == "video-agent@v2"

  assert mock_gaos_server.captured == [
      "POST /v1beta/agents",
      "GET /v1beta/agents?template=video-agent%40v1",
      "PATCH /v1beta/agents/my-agent?update_mask=template",
  ]
  assert mock_gaos_server.captured_bodies == [
      {"id": "my-agent", "template": "video-agent@v1"},
      {"template": "video-agent@v2"},
  ]


@pytest.mark.asyncio
async def test_async_agent_templates_and_agents_update(
    mock_gaos_server: conftest.MockGaosServer,
):
  """Verifies async agent templates CRUD and templated agent update."""
  mock_gaos_server.handler_fn = _agent_templates_handler
  client = mock_gaos_server.client

  created = await client.aio.agents.templates.create(
      id="video-agent",
      base_agent="antigravity-preview-09-2026",
  )
  assert created.id == "video-agent@v1"

  updated = await client.aio.agents.update(
      id="my-agent",
      template="video-agent@v2",
      update_mask="template",
  )
  assert updated.template == "video-agent@v2"


def test_agent_templates_public_exports():
  """Verifies curated public exports on google.genai.agents."""
  template = agents.AgentTemplate(id="video-agent@v1")
  assert template.id == "video-agent@v1"
  create_params = agents.AgentTemplateCreateParams(
      id="video-agent",
      from_agent="seed-agent",
  )
  assert create_params.from_agent == "seed-agent"
  update_body = agents.AgentUpdate(template="video-agent@v2")
  assert update_body.template == "video-agent@v2"
  assert agents.AgentUpdateParams is agents.AgentUpdateParam
  assert agents.AgentTemplateUpdateParams is agents.AgentTemplateUpdateParam
