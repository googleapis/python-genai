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

"""Tests for t_tool."""

import typing
from typing import Any
import pydantic
import pytest
from ... import _automatic_function_calling_util as afc_util
from ... import _transformers as t
from ... import client as google_genai_client_module
from ... import types

_is_mcp_imported = False
if typing.TYPE_CHECKING:
  from mcp import types as mcp_types

  _is_mcp_imported = True
else:
  try:
    from mcp import types as mcp_types

    _is_mcp_imported = True
  except ImportError:
    _is_mcp_imported = False


@pytest.fixture
def client(use_vertex):
  if use_vertex:
    yield google_genai_client_module.Client(
        vertexai=use_vertex, project='test-project', location='test-location'
    )
  else:
    yield google_genai_client_module.Client(
        vertexai=use_vertex, api_key='test-api-key'
    )


@pytest.mark.usefixtures('client')
def test_none(client):
  assert t.t_tool(client, None) == None


@pytest.mark.usefixtures('client')
def test_function(client):
  def test_func(arg1: str, arg2: int):
    pass

  assert t.t_tool(client, test_func) == types.Tool(
      function_declarations=[
          types.FunctionDeclaration(
              name='test_func',
              description='',
              parameters_json_schema={
                  'type': 'object',
                  'properties': {
                      'arg1': {'type': 'string'},
                      'arg2': {'type': 'integer'},
                  },
                  'required': ['arg1', 'arg2'],
              },
          )
      ]
  )


@pytest.mark.usefixtures('client')
def test_function_with_optional_and_union_types(client):
  def test_func(
      query: str | int,
      start_line: int | None = None,
  ) -> str | None:
    del query, start_line
    return None

  assert t.t_tool(client, test_func) == types.Tool(
      function_declarations=[
          types.FunctionDeclaration(
              name='test_func',
              description='',
              parameters_json_schema={
                  'type': 'object',
                  'properties': {
                      'query': {
                          'anyOf': [
                              {'type': 'string'},
                              {'type': 'integer'},
                          ],
                      },
                      'start_line': {
                          'anyOf': [
                              {'type': 'integer'},
                              {'type': 'null'},
                          ],
                          'default': None,
                      },
                  },
                  'required': ['query'],
              },
              response_json_schema={
                  'anyOf': [
                      {'type': 'string'},
                      {'type': 'null'},
                  ],
              },
          )
      ]
  )


@pytest.mark.usefixtures('client')
def test_dictionary(client):
  assert t.t_tool(
      client,
      {
          'function_declarations': [{
              'name': 'tool',
              'description': 'tool-description',
              'parameters': {'type': 'OBJECT', 'properties': {}},
          }]
      },
  ) == types.Tool(
      function_declarations=[
          types.FunctionDeclaration(
              name='tool',
              description='tool-description',
              parameters=types.Schema(
                  type='OBJECT',
                  properties={},
              ),
          )
      ]
  )


@pytest.mark.usefixtures('client')
def test_mcp_tool(client):
  if not _is_mcp_imported:
    return

  mcp_tool = mcp_types.Tool(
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
  )
  assert t.t_tool(client, mcp_tool) == types.Tool(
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
          )
      ]
  )


@pytest.mark.usefixtures('client')
def test_tool(client):
  tool = types.Tool(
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
          )
      ]
  )
  assert t.t_tool(client, tool) == tool


@pytest.mark.usefixtures('client')
def test_zero_argument_function_preserves_response_schema(client):
  class Status(pydantic.BaseModel):
    ok: bool

  def no_args_primitive() -> int:
    """Returns a number."""
    return 42

  def no_args_model() -> Status:
    return Status(ok=True)

  def no_args_no_return():
    return None

  assert t.t_tool(client, no_args_primitive) == types.Tool(
      function_declarations=[
          types.FunctionDeclaration(
              name='no_args_primitive',
              description='Returns a number.',
              response_json_schema={'type': 'integer'},
          )
      ]
  )
  decl_model = afc_util.parse_function_declaration_json_schema(
      no_args_model, None
  )
  assert decl_model.parameters_json_schema is None
  assert decl_model.response_json_schema == Status.model_json_schema()

  decl_empty = afc_util.parse_function_declaration_json_schema(
      no_args_no_return, None
  )
  assert decl_empty.parameters_json_schema is None
  assert decl_empty.response_json_schema is None
