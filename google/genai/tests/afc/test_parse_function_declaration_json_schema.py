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

"""Tests for parse_function_declaration_json_schema $defs disambiguation."""

import copy
from typing import Any, Optional

import pydantic
import pytest

from ... import _automatic_function_calling_util as afc_util
from ... import _transformers as t
from ... import client as google_genai_client_module
from ... import types


def _resolve_local_ref(root_schema: dict[str, Any], ref: str) -> dict[str, Any]:
  """Resolves an RFC 6901 local JSON Pointer `$ref` within `root_schema`."""
  assert ref.startswith('#/'), f'Expected local JSON Pointer ref, got {ref!r}'
  current: Any = root_schema
  for raw_part in ref[2:].split('/'):
    part = raw_part.replace('~1', '/').replace('~0', '~')
    current = current[part]
  assert isinstance(current, dict)
  return current


def _make_item_wrapper_a():
  class Item(pydantic.BaseModel):
    x: int

  class Wrapper(pydantic.BaseModel):
    item: Item

  return Wrapper, Item


def _make_item_wrapper_b():
  class Item(pydantic.BaseModel):
    y: str

  class Wrapper(pydantic.BaseModel):
    item: Item

  return Wrapper, Item


def _make_item_wrapper_c():
  class Item(pydantic.BaseModel):
    z: float

  class Wrapper(pydantic.BaseModel):
    item: Item

  return Wrapper, Item


def test_colliding_nested_model_defs_disambiguated():
  """Reproduces #3476: colliding $defs entries survive under distinct keys."""
  WrapperA, _ = _make_item_wrapper_a()
  WrapperB, _ = _make_item_wrapper_b()

  def tool(a: WrapperA, b: WrapperB) -> str:
    """Test tool."""
    return ''

  decl = afc_util.parse_function_declaration_json_schema(tool, None)
  schema = decl.parameters_json_schema
  assert schema is not None

  ref_a = schema['properties']['a']['properties']['item']['$ref']
  ref_b = schema['properties']['b']['properties']['item']['$ref']
  assert ref_a != ref_b

  def_a = _resolve_local_ref(schema, ref_a)
  def_b = _resolve_local_ref(schema, ref_b)
  assert def_a['properties']['x']['type'] == 'integer'
  assert def_a['required'] == ['x']
  assert def_b['properties']['y']['type'] == 'string'
  assert def_b['required'] == ['y']


@pytest.mark.parametrize('use_vertex', [False, True])
def test_colliding_nested_model_end_to_end_from_callable_and_t_tool(use_vertex):
  """Verifies FunctionDeclaration.from_callable, t_tool, and process_schema."""
  WrapperA, _ = _make_item_wrapper_a()
  WrapperB, _ = _make_item_wrapper_b()

  def tool(a: WrapperA, b: WrapperB) -> str:
    """Test tool."""
    return ''

  if use_vertex:
    client = google_genai_client_module.Client(
        vertexai=True, project='test-project', location='test-location'
    )
  else:
    client = google_genai_client_module.Client(
        vertexai=False, api_key='test-api-key'
    )

  decl = types.FunctionDeclaration.from_callable(
      client=client, callable=tool, use_json_schema=True
  )
  transformed_tool = t.t_tool(client, tool)
  assert transformed_tool is not None
  assert transformed_tool.function_declarations == [decl]

  schema = decl.parameters_json_schema
  assert schema is not None
  def_a = _resolve_local_ref(
      schema, schema['properties']['a']['properties']['item']['$ref']
  )
  def_b = _resolve_local_ref(
      schema, schema['properties']['b']['properties']['item']['$ref']
  )
  assert list(def_a['properties'].keys()) == ['x']
  assert list(def_b['properties'].keys()) == ['y']

  # Downstream process_schema inlines each disambiguated $ref cleanly.
  inlined = copy.deepcopy(schema)
  t.process_schema(inlined, client)
  assert '$defs' not in inlined
  assert (
      inlined['properties']['a']['properties']['item']['properties']['x'][
          'type'
      ]
      == 'integer'
  )
  assert (
      inlined['properties']['b']['properties']['item']['properties']['y'][
          'type'
      ]
      == 'string'
  )


def test_identical_shared_nested_model_is_deduplicated():
  """Identical nested Pydantic models stay deduplicated under one $defs key."""

  class SharedItem(pydantic.BaseModel):
    x: int

  class WrapperA(pydantic.BaseModel):
    item: SharedItem

  class WrapperB(pydantic.BaseModel):
    item: SharedItem

  def tool(a: WrapperA, b: WrapperB) -> str:
    return ''

  decl = afc_util.parse_function_declaration_json_schema(tool, None)
  schema = decl.parameters_json_schema
  assert schema is not None
  assert list(schema['$defs'].keys()) == ['SharedItem']
  assert (
      schema['properties']['a']['properties']['item']['$ref']
      == '#/$defs/SharedItem'
  )
  assert (
      schema['properties']['b']['properties']['item']['$ref']
      == '#/$defs/SharedItem'
  )


def test_transitive_collision_disambiguates_wrapper_and_leaf():
  """Transitive collision (Outer -> Mid -> Leaf) disambiguates Mid and Leaf."""

  def _make_outer_a():
    class Leaf(pydantic.BaseModel):
      x: int

    class Mid(pydantic.BaseModel):
      leaf: Leaf

    class Outer(pydantic.BaseModel):
      mid: Mid

    return Outer

  def _make_outer_b():
    class Leaf(pydantic.BaseModel):
      y: str

    class Mid(pydantic.BaseModel):
      leaf: Leaf

    class Outer(pydantic.BaseModel):
      mid: Mid

    return Outer

  OuterA = _make_outer_a()
  OuterB = _make_outer_b()

  def tool(a: OuterA, b: OuterB) -> str:
    return ''

  decl = afc_util.parse_function_declaration_json_schema(tool, None)
  schema = decl.parameters_json_schema
  assert schema is not None

  mid_ref_a = schema['properties']['a']['properties']['mid']['$ref']
  mid_ref_b = schema['properties']['b']['properties']['mid']['$ref']
  assert mid_ref_a != mid_ref_b

  mid_a = _resolve_local_ref(schema, mid_ref_a)
  mid_b = _resolve_local_ref(schema, mid_ref_b)
  leaf_ref_a = mid_a['properties']['leaf']['$ref']
  leaf_ref_b = mid_b['properties']['leaf']['$ref']
  assert leaf_ref_a != leaf_ref_b

  leaf_a = _resolve_local_ref(schema, leaf_ref_a)
  leaf_b = _resolve_local_ref(schema, leaf_ref_b)
  assert leaf_a['properties']['x']['type'] == 'integer'
  assert leaf_b['properties']['y']['type'] == 'string'


def test_self_recursive_model_collision_and_deduplication():
  """Self-recursive models disambiguate on collision and deduplicate if equal."""

  def _make_node_a():
    class Node(pydantic.BaseModel):
      val: int
      next: Optional['Node'] = None

    Node.model_rebuild(_types_namespace={'Node': Node})
    return Node

  def _make_node_b():
    class Node(pydantic.BaseModel):
      label: str
      next: Optional['Node'] = None

    Node.model_rebuild(_types_namespace={'Node': Node})
    return Node

  NodeA = _make_node_a()
  NodeB = _make_node_b()

  def colliding_tool(a: NodeA, b: NodeB) -> str:
    return ''

  decl = afc_util.parse_function_declaration_json_schema(colliding_tool, None)
  schema = decl.parameters_json_schema
  assert schema is not None

  ref_a = schema['properties']['a']['$ref']
  ref_b = schema['properties']['b']['$ref']
  assert ref_a != ref_b

  def_a = _resolve_local_ref(schema, ref_a)
  def_b = _resolve_local_ref(schema, ref_b)
  assert def_a['properties']['val']['type'] == 'integer'
  assert {'$ref': ref_a} in def_a['properties']['next']['anyOf']
  assert def_b['properties']['label']['type'] == 'string'
  assert {'$ref': ref_b} in def_b['properties']['next']['anyOf']

  def shared_tool(a: NodeA, b: NodeA) -> str:
    return ''

  shared_decl = afc_util.parse_function_declaration_json_schema(
      shared_tool, None
  )
  shared_schema = shared_decl.parameters_json_schema
  assert shared_schema is not None
  assert list(shared_schema['$defs'].keys()) == ['Node']
  assert shared_schema['properties']['a']['$ref'] == '#/$defs/Node'
  assert shared_schema['properties']['b']['$ref'] == '#/$defs/Node'


def test_mutually_recursive_model_collision():
  """Mutually recursive models disambiguate every participating $defs entry."""

  def _make_alpha_a():
    class Alpha(pydantic.BaseModel):
      beta: Optional['Beta'] = None

    class Beta(pydantic.BaseModel):
      alpha: Alpha | None = None
      x: int

    ns = {'Alpha': Alpha, 'Beta': Beta}
    Alpha.model_rebuild(_types_namespace=ns)
    Beta.model_rebuild(_types_namespace=ns)
    return Alpha

  def _make_alpha_b():
    class Alpha(pydantic.BaseModel):
      beta: Optional['Beta'] = None

    class Beta(pydantic.BaseModel):
      alpha: Alpha | None = None
      y: str

    ns = {'Alpha': Alpha, 'Beta': Beta}
    Alpha.model_rebuild(_types_namespace=ns)
    Beta.model_rebuild(_types_namespace=ns)
    return Alpha

  AlphaA = _make_alpha_a()
  AlphaB = _make_alpha_b()

  def tool(a: AlphaA, b: AlphaB) -> str:
    return ''

  decl = afc_util.parse_function_declaration_json_schema(tool, None)
  schema = decl.parameters_json_schema
  assert schema is not None

  alpha_ref_a = schema['properties']['a']['$ref']
  alpha_ref_b = schema['properties']['b']['$ref']
  assert alpha_ref_a != alpha_ref_b

  alpha_a = _resolve_local_ref(schema, alpha_ref_a)
  alpha_b = _resolve_local_ref(schema, alpha_ref_b)
  beta_ref_a = alpha_a['properties']['beta']['anyOf'][0]['$ref']
  beta_ref_b = alpha_b['properties']['beta']['anyOf'][0]['$ref']
  assert beta_ref_a != beta_ref_b

  beta_a = _resolve_local_ref(schema, beta_ref_a)
  beta_b = _resolve_local_ref(schema, beta_ref_b)
  assert beta_a['properties']['x']['type'] == 'integer'
  assert {'$ref': alpha_ref_a} in beta_a['properties']['alpha']['anyOf']
  assert beta_b['properties']['y']['type'] == 'string'
  assert {'$ref': alpha_ref_b} in beta_b['properties']['alpha']['anyOf']


def test_three_colliding_parameters_and_type_adapter_path():
  """Three colliding params via BaseModel and TypeAdapter(list[...]) survive."""
  WrapperA, ItemA = _make_item_wrapper_a()
  WrapperB, ItemB = _make_item_wrapper_b()
  WrapperC, ItemC = _make_item_wrapper_c()

  def tool(a: WrapperA, b: WrapperB, c: WrapperC) -> str:
    return ''

  decl = afc_util.parse_function_declaration_json_schema(tool, None)
  schema = decl.parameters_json_schema
  assert schema is not None

  ref_a = schema['properties']['a']['properties']['item']['$ref']
  ref_b = schema['properties']['b']['properties']['item']['$ref']
  ref_c = schema['properties']['c']['properties']['item']['$ref']
  assert len({ref_a, ref_b, ref_c}) == 3
  assert (
      _resolve_local_ref(schema, ref_a)['properties']['x']['type'] == 'integer'
  )
  assert (
      _resolve_local_ref(schema, ref_b)['properties']['y']['type'] == 'string'
  )
  assert (
      _resolve_local_ref(schema, ref_c)['properties']['z']['type'] == 'number'
  )

  def list_tool(a: list[ItemA], b: list[ItemB], c: list[ItemC]) -> str:
    return ''

  list_decl = afc_util.parse_function_declaration_json_schema(list_tool, None)
  list_schema = list_decl.parameters_json_schema
  assert list_schema is not None
  lref_a = list_schema['properties']['a']['items']['$ref']
  lref_b = list_schema['properties']['b']['items']['$ref']
  lref_c = list_schema['properties']['c']['items']['$ref']
  assert len({lref_a, lref_b, lref_c}) == 3
  assert (
      _resolve_local_ref(list_schema, lref_a)['properties']['x']['type']
      == 'integer'
  )
  assert (
      _resolve_local_ref(list_schema, lref_b)['properties']['y']['type']
      == 'string'
  )
  assert (
      _resolve_local_ref(list_schema, lref_c)['properties']['z']['type']
      == 'number'
  )


def test_draft07_definitions_collision_and_ref_promotion():
  """Draft-07 `definitions` entries promote to `$defs` and disambiguate."""

  class Draft07ModelA(pydantic.BaseModel):

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
      del args, kwargs
      return {
          'type': 'object',
          'properties': {'item': {'$ref': '#/definitions/Item'}},
          'required': ['item'],
          'definitions': {
              'Item': {
                  'type': 'object',
                  'properties': {'x': {'type': 'integer'}},
                  'required': ['x'],
              }
          },
      }

  class Draft07ModelB(pydantic.BaseModel):

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
      del args, kwargs
      return {
          'type': 'object',
          'properties': {'item': {'$ref': '#/definitions/Item'}},
          'required': ['item'],
          'definitions': {
              'Item': {
                  'type': 'object',
                  'properties': {'y': {'type': 'string'}},
                  'required': ['y'],
              }
          },
      }

  def tool(a: Draft07ModelA, b: Draft07ModelB) -> str:
    return ''

  decl = afc_util.parse_function_declaration_json_schema(tool, None)
  schema = decl.parameters_json_schema
  assert schema is not None
  assert 'definitions' not in schema

  ref_a = schema['properties']['a']['properties']['item']['$ref']
  ref_b = schema['properties']['b']['properties']['item']['$ref']
  assert ref_a.startswith('#/$defs/')
  assert ref_b.startswith('#/$defs/')
  assert ref_a != ref_b
  assert (
      _resolve_local_ref(schema, ref_a)['properties']['x']['type'] == 'integer'
  )
  assert (
      _resolve_local_ref(schema, ref_b)['properties']['y']['type'] == 'string'
  )


def test_disambiguation_avoids_existing_prefixed_name_in_root_defs():
  """If `{param_name}_{key}` already exists in root_defs, adds numeric suffix."""

  class ExistingModelA(pydantic.BaseModel):

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
      del args, kwargs
      return {
          'type': 'object',
          'properties': {
              'item': {'$ref': '#/$defs/Item'},
              'other': {'$ref': '#/$defs/b_Item'},
          },
          '$defs': {
              'Item': {
                  'type': 'object',
                  'properties': {'x': {'type': 'integer'}},
              },
              'b_Item': {
                  'type': 'object',
                  'properties': {'keep': {'type': 'boolean'}},
              },
          },
      }

  class CollidingModelB(pydantic.BaseModel):

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
      del args, kwargs
      return {
          'type': 'object',
          'properties': {'item': {'$ref': '#/$defs/Item'}},
          '$defs': {
              'Item': {
                  'type': 'object',
                  'properties': {'y': {'type': 'string'}},
              },
          },
      }

  def tool(a: ExistingModelA, b: CollidingModelB) -> str:
    return ''

  decl = afc_util.parse_function_declaration_json_schema(tool, None)
  schema = decl.parameters_json_schema
  assert schema is not None

  ref_a_item = schema['properties']['a']['properties']['item']['$ref']
  ref_a_other = schema['properties']['a']['properties']['other']['$ref']
  ref_b_item = schema['properties']['b']['properties']['item']['$ref']
  assert len({ref_a_item, ref_a_other, ref_b_item}) == 3
  assert ref_b_item == '#/$defs/b_Item_2'
  assert (
      _resolve_local_ref(schema, ref_a_item)['properties']['x']['type']
      == 'integer'
  )
  assert (
      _resolve_local_ref(schema, ref_a_other)['properties']['keep']['type']
      == 'boolean'
  )
  assert (
      _resolve_local_ref(schema, ref_b_item)['properties']['y']['type']
      == 'string'
  )


def test_field_named_default_and_json_pointer_escaping():
  """Rewriting handles properties named `default` and RFC 6901 escaped keys."""

  class ModelA(pydantic.BaseModel):

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
      del args, kwargs
      return {
          'type': 'object',
          'properties': {
              'default': {'$ref': '#/$defs/ns~1Item~0v1'},
          },
          '$defs': {
              'ns/Item~v1': {
                  'type': 'object',
                  'properties': {'x': {'type': 'integer'}},
              },
          },
      }

  class ModelB(pydantic.BaseModel):

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
      del args, kwargs
      return {
          'type': 'object',
          'properties': {
              'default': {'$ref': '#/$defs/ns~1Item~0v1'},
              'literal_default': {
                  'type': 'object',
                  'default': {'$ref': '#/$defs/ns~1Item~0v1'},
              },
          },
          '$defs': {
              'ns/Item~v1': {
                  'type': 'object',
                  'properties': {'y': {'type': 'string'}},
              },
          },
      }

  def tool(a: ModelA, b: ModelB) -> str:
    return ''

  decl = afc_util.parse_function_declaration_json_schema(tool, None)
  schema = decl.parameters_json_schema
  assert schema is not None

  ref_a = schema['properties']['a']['properties']['default']['$ref']
  ref_b = schema['properties']['b']['properties']['default']['$ref']
  assert ref_a != ref_b
  assert (
      _resolve_local_ref(schema, ref_a)['properties']['x']['type'] == 'integer'
  )
  assert (
      _resolve_local_ref(schema, ref_b)['properties']['y']['type'] == 'string'
  )
  # Literal instance data in `default` is not mistakenly rewritten.
  assert schema['properties']['b']['properties']['literal_default'][
      'default'
  ] == {'$ref': '#/$defs/ns~1Item~0v1'}


def test_draft07_dependencies_rewrites_schema_refs_and_keeps_property_lists():
  """Draft-07 `dependencies` rewrites subschema refs even under a `default` key."""

  class ModelA(pydantic.BaseModel):

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
      del args, kwargs
      return {
          'type': 'object',
          'properties': {'default': {'type': 'string'}},
          'dependencies': {
              'default': {'$ref': '#/definitions/Extra'},
              'other': ['default'],
          },
          'definitions': {
              'Extra': {
                  'type': 'object',
                  'properties': {'x': {'type': 'integer'}},
              },
          },
      }

  class ModelB(pydantic.BaseModel):

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
      del args, kwargs
      return {
          'type': 'object',
          'properties': {'default': {'type': 'string'}},
          'dependencies': {
              'default': {'$ref': '#/definitions/Extra'},
              'other': ['default'],
          },
          'definitions': {
              'Extra': {
                  'type': 'object',
                  'properties': {'y': {'type': 'boolean'}},
              },
          },
      }

  def tool(a: ModelA, b: ModelB) -> str:
    return ''

  decl = afc_util.parse_function_declaration_json_schema(tool, None)
  schema = decl.parameters_json_schema
  assert schema is not None

  ref_a = schema['properties']['a']['dependencies']['default']['$ref']
  ref_b = schema['properties']['b']['dependencies']['default']['$ref']
  assert ref_a.startswith('#/$defs/')
  assert ref_b.startswith('#/$defs/')
  assert ref_a != ref_b
  assert (
      _resolve_local_ref(schema, ref_a)['properties']['x']['type'] == 'integer'
  )
  assert (
      _resolve_local_ref(schema, ref_b)['properties']['y']['type'] == 'boolean'
  )
  assert schema['properties']['a']['dependencies']['other'] == ['default']
  assert schema['properties']['b']['dependencies']['other'] == ['default']
