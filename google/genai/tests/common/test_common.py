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


"""Tests tools in the _common module."""

import collections
import concurrent.futures
from enum import Enum
import inspect
import logging
import sys
import textwrap
import threading
import typing
from typing import List, Optional
import warnings

import pydantic
import pytest

from ... import _common
from ... import types
from ... import errors


def test_warn_once():
  @_common.experimental_warning('Warning!')
  def func():
    pass

  with warnings.catch_warnings(record=True) as w:
    func()
    func()

  assert len(w) == 1
  assert w[0].category == errors.ExperimentalWarning

def test_warn_at_call_line():
  @_common.experimental_warning('Warning!')
  def func():
    pass

  with warnings.catch_warnings(record=True) as captured_warnings:
    call_line = inspect.currentframe().f_lineno + 1
    func()

  assert captured_warnings[0].lineno == call_line


def test_is_struct_type():
  assert _common._is_struct_type(list[dict[str, typing.Any]])
  assert _common._is_struct_type(typing.List[typing.Dict[str, typing.Any]])
  assert not _common._is_struct_type(list[dict[str, int]])
  assert not _common._is_struct_type(list[dict[int, typing.Any]])
  assert not _common._is_struct_type(list[str])
  assert not _common._is_struct_type(dict[str, typing.Any])
  assert not _common._is_struct_type(typing.List[typing.Dict[str, int]])
  assert not _common._is_struct_type(typing.List[typing.Dict[int, typing.Any]])
  assert not _common._is_struct_type(typing.List[str])
  assert not _common._is_struct_type(typing.Dict[str, typing.Any])



@pytest.mark.parametrize(
    "test_id, initial_target, update_dict, expected_target",
    [
        (
            "simple_update",
            {"a": 1, "b": 2},
            {"b": 3, "c": 4},
            {"a": 1, "b": 3, "c": 4},
        ),
        (
            "nested_update",
            {"a": 1, "b": {"x": 10, "y": 20}},
            {"b": {"y": 30, "z": 40}, "c": 3},
            {"a": 1, "b": {"x": 10, "y": 30, "z": 40}, "c": 3},
        ),
        (
            "add_new_nested_dict",
            {"a": 1},
            {"b": {"x": 10, "y": 20}},
            {"a": 1, "b": {"x": 10, "y": 20}},
        ),
        (
            "empty_target",
            {},
            {"a": 1, "b": {"x": 10}},
            {"a": 1, "b": {"x": 10}},
        ),
        (
            "empty_update",
            {"a": 1, "b": {"x": 10}},
            {},
            {"a": 1, "b": {"x": 10}},
        ),
        (
            "overwrite_non_dict_with_dict",
            {"a": 1, "b": 2},
            {"b": {"x": 10}},
            {"a": 1, "b": {"x": 10}},
        ),
        (
            "overwrite_dict_with_non_dict",
            {"a": 1, "b": {"x": 10}},
            {"b": 2},
            {"a": 1, "b": 2},
        ),
        (
            "deeper_nesting",
            {"a": {"b": {"c": 1, "d": 2}, "e": 3}},
            {"a": {"b": {"d": 4, "f": 5}, "g": 6}, "h": 7},
            {"a": {"b": {"c": 1, "d": 4, "f": 5}, "e": 3, "g": 6}, "h": 7},
        ),
        (
            "different_value_types",
            {"key1": "string_val", "key2": {"nested_int": 100}},
            {"key1": 123, "key2": {"nested_list": [1, 2, 3]}, "key3": True},
            {
                "key1": 123,
                "key2": {"nested_int": 100, "nested_list": [1, 2, 3]},
                "key3": True,
            },
        ),
        (
            "update_with_empty_nested_dict", # Existing nested dict in target should not be cleared
            {"a": {"b": 1}},
            {"a": {}},
            {"a": {"b": 1}},
        ),
        (
            "target_with_empty_nested_dict",
            {"a": {}},
            {"a": {"b": 1}},
            {"a": {"b": 1}},
        ),
        (
            "key_case_alignment_check",
            {"first_name": "John", "contact_info": {"email_address": "john@example.com"}},
            {"firstName": "Jane", "contact_info": {"email_address": "jane@example.com", "phone_number": "123"}},
            {"first_name": "Jane", "contact_info": {"email_address": "jane@example.com", "phone_number": "123"}},
        )
    ],
)
def test_recursive_dict_update(
    test_id: str, initial_target: dict, update_dict: dict, expected_target: dict
):
  _common.recursive_dict_update(initial_target, update_dict)
  assert initial_target == expected_target


@pytest.mark.parametrize(
    "test_id, initial_target, update_dict, expected_target, expect_warning, expected_log_message_part",
    [
        (
            "type_match_int",
            {"a": 1},
            {"a": 2},
            {"a": 2},
            False,
            "",
        ),
        (
            "type_match_dict",
            {"a": {"b": 1}},
            {"a": {"b": 2}},
            {"a": {"b": 2}},
            False,
            "",
        ),
        (
            "type_mismatch_int_to_str",
            {"a": 1},
            {"a": "hello"},
            {"a": "hello"},
            True,
            "Type mismatch for key 'a'. Existing type: <class 'int'>, new type: <class 'str'>. Overwriting.",
        ),
        (
            "type_mismatch_dict_to_int",
            {"a": {"b": 1}},
            {"a": 100},
            {"a": 100},
            True,
            "Type mismatch for key 'a'. Existing type: <class 'dict'>, new type: <class 'int'>. Overwriting.",
        ),
        (
            "type_mismatch_int_to_dict",
            {"a": 100},
            {"a": {"b": 1}},
            {"a": {"b": 1}},
            True,
            "Type mismatch for key 'a'. Existing type: <class 'int'>, new type: <class 'dict'>. Overwriting.",
        ),
        ("add_new_key", {"a": 1}, {"b": "new"}, {"a": 1, "b": "new"}, False, ""),
    ],
)
def test_recursive_dict_update_type_warnings(test_id, initial_target, update_dict, expected_target, expect_warning, expected_log_message_part, caplog):
    _common.recursive_dict_update(initial_target, update_dict)
    assert initial_target == expected_target
    if expect_warning:
        assert len(caplog.records) == 1
        assert caplog.records[0].levelname == "WARNING"
        assert expected_log_message_part in caplog.records[0].message
    else:
        for record in caplog.records:
            if record.levelname == "WARNING" and expected_log_message_part in record.message:
                 pytest.fail(f"Unexpected warning logged for {test_id}: {record.message}")


@pytest.mark.parametrize(
    "test_id, target_dict, update_dict, expected_aligned_dict",
    [
        (
            "simple_snake_to_camel",
            {"first_name": "John", "last_name": "Doe"},
            {"firstName": "Jane", "lastName": "Doe"},
            {"first_name": "Jane", "last_name": "Doe"},
        ),
        (
            "simple_camel_to_snake",
            {"firstName": "John", "lastName": "Doe"},
            {"first_name": "Jane", "last_name": "Doe"},
            {"firstName": "Jane", "lastName": "Doe"},
        ),
        (
            "nested_dict_alignment",
            {"user_info": {"contact_details": {"email_address": ""}}},
            {"userInfo": {"contactDetails": {"emailAddress": "test@example.com"}}},
            {"user_info": {"contact_details": {"email_address": "test@example.com"}}},
        ),
        (
            "list_of_dicts_alignment",
            {"users_list": [{"user_id": 0, "user_name": ""}]},
            {"usersList": [{"userId": 1, "userName": "Alice"}]},
            {"users_list": [{"userId": 1, "userName": "Alice"}]},
        ),
        (
            "list_of_dicts_alignment_mixed_case_in_update",
            {"users_list": [{"user_id": 0, "user_name": ""}]},
            {"usersList": [{"user_id": 1, "UserName": "Alice"}]},
            {"users_list": [{"user_id": 1, "UserName": "Alice"}]},
        ),
        (
            "list_of_dicts_different_lengths_update_longer",
            {"items_data": [{"item_id": 0}]},
            {"itemsData": [{"itemId": 1}, {"item_id": 2, "itemName": "Extra"}]},
            {"items_data": [{"itemId": 1}, {"item_id": 2, "itemName": "Extra"}]},
        ),
        (
            "list_of_dicts_different_lengths_target_longer",
            {"items_data": [{"item_id": 0, "item_name": ""}, {"item_id": 1}]},
            {"itemsData": [{"itemId": 10}]},
            {"items_data": [{"itemId": 10}]},
        ),
        (
            "no_matching_keys_preserves_update_case",
            {"key_one": 1},
            {"KEY_TWO": 2, "keyThree": 3},
            {"KEY_TWO": 2, "keyThree": 3},
        ),
        (
            "mixed_match_and_no_match",
            {"first_name": "John", "age_years": 30},
            {"firstName": "Jane", "AGE_YEARS": 28, "occupation_title": "Engineer"},
            {"first_name": "Jane", "age_years": 28, "occupation_title": "Engineer"},
        ),
        (
            "empty_target_dict",
            {},
            {"new_key": "new_value", "anotherKey": "anotherValue"},
            {"new_key": "new_value", "anotherKey": "anotherValue"},
        ),
        (
            "empty_update_dict",
            {"existing_key": "value"},
            {},
            {},
        ),
        (
            "target_has_non_dict_value_for_nested_key",
            {"config_settings": 123},
            {"configSettings": {"themeName": "dark"}},
            {"config_settings": {"themeName": "dark"}}, # Overwrites as per recursive_dict_update logic
        ),
        (
            "update_has_non_dict_value_for_nested_key",
            {"config_settings": {"theme_name": "light"}},
            {"configSettings": "dark_theme_string"},
            {"config_settings": "dark_theme_string"}, # Overwrites
        ),
         (
            "deeply_nested_with_lists",
            {"level_one": {"list_items": [{"item_name": "", "item_value": 0}]}},
            {"levelOne": {"listItems": [{"itemName": "Test", "itemValue": 100}, {"itemName": "Test2", "itemValue": 200}]}},
            {"level_one": {"list_items": [{"itemName": "Test", "itemValue": 100}, {"itemName": "Test2", "itemValue": 200}]}},
        ),
    ],
)
def test_align_key_case(
    test_id: str, target_dict: dict, update_dict: dict, expected_aligned_dict: dict
):
  aligned_dict = _common.align_key_case(target_dict, update_dict)
  assert aligned_dict == expected_aligned_dict, f"Test failed for: {test_id}"



class SimpleModel(_common.BaseModel):
  name: str
  value: int
  is_active: bool = True
  none_field: Optional[str] = None


class Chain(_common.BaseModel):
  id: int
  child: Optional["Chain"] = None


Chain.model_rebuild()


class Tree(_common.BaseModel):
  id: int
  children: List["Tree"] = pydantic.Field(default_factory=list)


Tree.model_rebuild()


class ReprFalseModel(_common.BaseModel):
  visible: str
  hidden: str = pydantic.Field("secret", repr=False)


class NonPydantic:

  def __repr__(self):
    return "NonPydantic(\n  attr='value'\n)"


class MyEnum(Enum):
  ONE = 1
  TWO = 2


class EmptyModel(_common.BaseModel):
  pass


def test_repr_simple_model_defaults_and_no_none():
  obj = SimpleModel(name="Test Name", value=123)
  expected = textwrap.dedent("""
    SimpleModel(
      is_active=True,
      name='Test Name',
      value=123
    )
    """).strip()
  assert repr(obj) == expected


def test_repr_empty_model():
  obj = EmptyModel()
  expected = "EmptyModel()"
  assert repr(obj) == expected


def test_repr_nested_model():
  obj = Chain(id=1, child=Chain(id=2))
  expected = textwrap.dedent("""
    Chain(
      child=Chain(
        id=2
      ),
      id=1
    )
    """).strip()
  assert repr(obj) == expected


def test_repr_circular_model():
  obj1 = Chain(id=1)
  obj2 = Chain(id=2)
  obj1.child = obj2
  obj2.child = obj1  # Circular reference
  expected = textwrap.dedent("""
    Chain(
      child=Chain(
        child=<... Circular reference ...>,
        id=2
      ),
      id=1
    )
    """).strip()

  assert repr(obj1) == expected


def test_repr_circular_list():
  my_list = [1, 2]
  my_list.append(my_list)
  expected = textwrap.dedent("""
    [
      1,
      2,
      <... Circular reference ...>,
    ]
    """).strip()
  assert _common._pretty_repr(my_list) == expected


def test_repr_circular_dict():
  my_dict = {"a": 1}
  my_dict["self"] = my_dict
  expected = textwrap.dedent("""
    {
      'a': 1,
      'self': <... Circular reference ...>
    }
    """).strip()
  assert _common._pretty_repr(my_dict) == expected


def test_repr_max_items():
  lst = list(range(10))
  dct = {i: i for i in range(10)}
  st = set(range(10))
  tpl = tuple(range(10))

  assert (
      "<... 5 more items ...>" in
      _common._pretty_repr(lst, max_items=5)
  )
  assert (
      "<dict len=10>" in _common._pretty_repr(dct, max_items=5))
  assert (
      "<... 5 more items ...>" in _common._pretty_repr(st, max_items=5)
  )
  assert (
      "<... 5 more items ...>" in _common._pretty_repr(tpl, max_items=5)
  )


def test_repr_max_len_bytes():
  b_data = b"a" * 100
  assert len(_common._pretty_repr(b_data, max_len=90)) == 90 + 3
  assert repr(b_data) == _common._pretty_repr(b_data, max_len=200)


def test_repr_max_depth_dict():
  nested = {'a': {'a': {'a': {'a': 'a', 'b': 'b'}}}}
  assert "{<... 2 items at Max depth ...>}" in _common._pretty_repr(nested, depth=3)


def test_repr_max_depth_list():
  nested = [[[["d", "e", "e", "p"]]]]
  assert "[<... 4 items at Max depth ...>]" in _common._pretty_repr(nested, depth=3)


def test_repr_collections():
  obj = {
      "set": {3, 1, 2},
      "tuple": (4, 5, 6),
      "dict": {"b": 2, "a": 1},
      "list": [7, 8, 9],
  }
  expected = textwrap.dedent("""
    {
      'dict': {
        'a': 1,
        'b': 2
      },
      'list': [
        7,
        8,
        9,
      ],
      'set': {
        1,
        2,
        3,
      },
      'tuple': (
        4,
        5,
        6,
      )
    }
    """).strip()
  assert _common._pretty_repr(obj) == expected


def test_tuple_collections():
  obj = {
      "tuple0": (),
      "tuple1": (1,),
      "tuple2": (1, 2),
  }
  expected = textwrap.dedent("""
    {
      'tuple0': (),
      'tuple1': (
        1,
      ),
      'tuple2': (
        1,
        2,
      )
    }
    """).strip()
  assert _common._pretty_repr(obj) == expected


def test_repr_empty_collections():
  assert _common._pretty_repr([]) == "[]"
  assert _common._pretty_repr({}) == "{}"
  assert (
      _common._pretty_repr(set()) == "set()"
  )
  assert _common._pretty_repr(tuple()) == "()"
  assert (
      _common._pretty_repr({"empty_set": set()}) ==
      textwrap.dedent("""
        {
          'empty_set': set()
        }
      """).strip()
  )


def test_repr_strings():
  s1 = "line one"
  exp1 = "'line one'"
  assert _common._pretty_repr(s1) == exp1

  s2 = 'line one\nline two with """ inside'
  exp2 = '"""line one\nline two with \\"\\"\\" inside"""'
  assert _common._pretty_repr(s2) == exp2

  s3 = 'A string with """ inside'
  exp3 = '\'A string with """ inside\''
  assert _common._pretty_repr(s3) == exp3


def test_repr_repr_false():
  obj = ReprFalseModel(visible="show", hidden="hide")
  result = repr(obj)
  assert "visible='show'" in result
  assert "hidden" not in result
  expected = textwrap.dedent("""
    ReprFalseModel(
      visible='show'
    )
    """).strip()
  assert result == expected


def test_repr_none_fields():
  obj = SimpleModel(name="Only Name", value=0, none_field=None)
  result = repr(obj)
  assert "none_field" not in result
  expected = textwrap.dedent("""
    SimpleModel(
      is_active=True,
      name='Only Name',
      value=0
    )
    """).strip()
  assert result == expected


def test_repr_other_types():
  np = NonPydantic()
  en = MyEnum.TWO
  obj = {"np": np, "en": en}
  expected = textwrap.dedent("""
    {
      'en': <MyEnum.TWO: 2>,
      'np': NonPydantic(
          attr='value'
        )
    }
    """).strip()
  assert _common._pretty_repr(obj) == expected


def test_repr_indent_delta():
  obj = SimpleModel(name="Indent Test", value=1)
  expected = textwrap.dedent("""
    SimpleModel(
        is_active=True,
        name='Indent Test',
        value=1
    )
    """).strip()
  assert _common._pretty_repr(obj, indent_delta=4) == expected


def test_repr_complex_object():
  obj = types.GenerateContentResponse(
      automatic_function_calling_history=[],
      candidates=[
          types.Candidate(
              content=types.Content(
                  parts=[
                      types.Part(
                          text="""There isn't a single "best" LLM, as the ideal choice highly depends on your specific needs, use case, budget, and priorities. The field is evolving incredibly fast, with new models and improvements being released constantly.

However, we can talk about the **leading contenders** and what they are generally known for:..."""
                      )
                  ],
                  role="model"
              ),
              finish_reason=types.FinishReason.STOP,
              index=0
          )
      ],
      model_version='models/gemini-2.5-flash-preview-05-20',
      usage_metadata=types.GenerateContentResponseUsageMetadata(
          candidates_token_count=1086,
          prompt_token_count=7,
          prompt_tokens_details=[
              types.ModalityTokenCount(
                  modality=types.MediaModality.TEXT,
                  token_count=7
              )
          ],
          thoughts_token_count=860,
          total_token_count=1953
      )
  )

  expected = textwrap.dedent("""
      GenerateContentResponse(
        automatic_function_calling_history=[],
        candidates=[
          Candidate(
            content=Content(
              parts=[
                Part(
                  text=\"\"\"There isn't a single "best" LLM, as the ideal choice highly depends on your specific needs, use case, budget, and priorities. The field is evolving incredibly fast, with new models and improvements being released constantly.

      However, we can talk about the **leading contenders** and what they are generally known for:...\"\"\"
                ),
              ],
              role='model'
            ),
            finish_reason=<FinishReason.STOP: 'STOP'>,
            index=0
          ),
        ],
        model_version='models/gemini-2.5-flash-preview-05-20',
        usage_metadata=GenerateContentResponseUsageMetadata(
          candidates_token_count=1086,
          prompt_token_count=7,
          prompt_tokens_details=[
            ModalityTokenCount(
              modality=<MediaModality.TEXT: 'TEXT'>,
              token_count=7
            ),
          ],
          thoughts_token_count=860,
          total_token_count=1953
        )
      )
  """).strip()
  assert repr(obj) == expected


def test_move_value_by_path():
  """Test move_value_by_path function with array wildcard notation."""
  data = {
      "requests": [
          {
              "request": {
                  "content": {
                      "parts": [
                          {
                              "text": "1"
                          }
                      ]
                  }
              },
              "outputDimensionality": 64
          },
          {
              "request": {
                  "content": {
                      "parts": [
                          {
                              "text": "2"
                          }
                      ]
                  }
              },
              "outputDimensionality": 64
          },
          {
              "request": {
                  "content": {
                      "parts": [
                          {
                              "text": "3"
                          }
                      ]
                  }
              },
              "outputDimensionality": 64
          }
      ]
  }

  paths = {'requests[].*': 'requests[].request.*'}
  _common.move_value_by_path(data, paths)

  expected = {
      "requests": [
          {
              "request": {
                  "content": {
                      "parts": [
                          {
                              "text": "1"
                          }
                      ]
                  },
                  "outputDimensionality": 64
              }
          },
          {
              "request": {
                  "content": {
                      "parts": [
                          {
                              "text": "2"
                          }
                      ]
                  },
                  "outputDimensionality": 64
              }
          },
          {
              "request": {
                  "content": {
                      "parts": [
                          {
                              "text": "3"
                          }
                      ]
                  },
                  "outputDimensionality": 64
              }
          }
      ]
  }

  assert data == expected


class _ExtraFieldsModel(_common.BaseModel):
  model_config = pydantic.ConfigDict(extra="allow")

  name: Optional[str] = None


class _CaseInsensitiveDict(dict):

  def __contains__(self, key):
    return super().__contains__(key.lower())

  def __getitem__(self, key):
    return super().__getitem__(key.lower())


_ROWS = {"rows": [{"id": 1, "tag": {"k": "x"}}, {"id": 2}, {}]}


@pytest.mark.parametrize(
    "data, keys, default_value, expected",
    [
        pytest.param({"a": 1}, ["a"], None, 1, id="dict_key"),
        pytest.param({"a": 0}, ["a"], "d", 0, id="dict_falsy_value"),
        pytest.param({"a": None}, ["a"], "d", None, id="dict_none_value"),
        pytest.param({"a": 1}, ["b"], None, None, id="dict_missing_key"),
        pytest.param({"a": 1}, ["b"], "d", "d", id="dict_missing_key_default"),
        pytest.param(
            {"a": {"b": {"c": 3}}}, ["a", "b", "c"], None, 3, id="nested"
        ),
        pytest.param(
            {"a": {"b": 2}}, ["a", "x", "c"], "d", "d", id="nested_missing"
        ),
        pytest.param({"a": {}}, ["a", "b"], "d", "d", id="nested_empty_parent"),
        pytest.param({"a": 1}, [], "d", {"a": 1}, id="no_keys"),
        pytest.param({"a": 1}, ["_self"], "d", {"a": 1}, id="self"),
        pytest.param({}, ["_self"], "d", {}, id="self_empty_dict"),
        pytest.param(None, ["_self"], "d", None, id="self_none"),
        pytest.param(
            {"_self": {"a": 1}}, ["_self", "a"], "d", 1, id="self_as_key"
        ),
        pytest.param(
            {"a": {"_self": 1}}, ["a", "_self"], "d", 1, id="nested_self"
        ),
        pytest.param(None, ["a"], "d", "d", id="none_data"),
        pytest.param({}, ["a"], "d", "d", id="empty_dict"),
        pytest.param([], ["a"], "d", "d", id="empty_list"),
        pytest.param(0, ["a"], "d", "d", id="zero"),
        pytest.param(_ROWS, ["rows[]", "id"], "d", [1, 2, "d"], id="array"),
        pytest.param(
            _ROWS,
            ["rows[]", "tag", "k"],
            None,
            ["x", None, None],
            id="array_nested",
        ),
        pytest.param(_ROWS, ["rows[]"], "d", _ROWS["rows"], id="array_items"),
        pytest.param(
            _ROWS, ["rows[]", "_self"], "d", _ROWS["rows"], id="array_self"
        ),
        pytest.param({"rows": []}, ["rows[]", "id"], "d", [], id="array_empty"),
        pytest.param({"a": 1}, ["rows[]", "id"], "d", "d", id="array_missing"),
        pytest.param(
            {"a": {"rows": [{"id": 1}]}},
            ["a", "rows[]", "id"],
            None,
            [1],
            id="array_under_key",
        ),
        pytest.param(
            {"a": [{"b": [{"c": 1}, {"c": 2}]}, {"b": [{"c": 3}]}]},
            ["a[]", "b[]", "c"],
            None,
            [[1, 2], [3]],
            id="array_in_array",
        ),
        pytest.param(_ROWS, ["rows[0]", "id"], "d", 1, id="first"),
        pytest.param(
            _ROWS, ["rows[0]", "tag", "k"], "d", "x", id="first_nested"
        ),
        pytest.param(
            _ROWS, ["rows[0]"], "d", _ROWS["rows"][0], id="first_item"
        ),
        pytest.param(_ROWS, ["rows[0]", "x"], "d", "d", id="first_missing_key"),
        pytest.param(
            {"rows": []}, ["rows[0]", "id"], "d", "d", id="first_empty"
        ),
        pytest.param({"a": 1}, ["rows[0]", "id"], "d", "d", id="first_missing"),
        pytest.param({"a[1]": 5}, ["a[1]"], "d", 5, id="other_index_is_a_key"),
        pytest.param(
            collections.OrderedDict(a={"b": 1}),
            ["a", "b"],
            None,
            1,
            id="ordered_dict",
        ),
        pytest.param(
            _CaseInsensitiveDict(a={"b": 1}),
            ["A", "b"],
            None,
            1,
            id="dict_subclass_lookup",
        ),
        pytest.param(
            _CaseInsensitiveDict(a=[{"b": 1}]),
            ["A[]", "b"],
            None,
            [1],
            id="dict_subclass_array",
        ),
        pytest.param(
            collections.UserDict(a={"b": 1}),
            ["a", "b"],
            None,
            1,
            id="mapping_key",
        ),
        pytest.param(
            collections.UserDict(a=1),
            ["b"],
            "d",
            "d",
            id="mapping_missing_key",
        ),
        pytest.param(
            SimpleModel(name="n", value=0), ["name"], "d", "n", id="model_field"
        ),
        pytest.param(
            SimpleModel(name="n", value=0),
            ["value"],
            "d",
            0,
            id="model_falsy_field",
        ),
        pytest.param(
            SimpleModel(name="n", value=0),
            ["none_field"],
            "d",
            None,
            id="model_none_field",
        ),
        pytest.param(
            SimpleModel(name="n", value=0),
            ["missing"],
            "d",
            "d",
            id="model_missing_field",
        ),
        pytest.param(
            Chain(id=1, child=Chain(id=2)),
            ["child", "id"],
            None,
            2,
            id="model_nested",
        ),
        pytest.param(
            Chain(id=1), ["child", "id"], "d", "d", id="model_nested_none"
        ),
        pytest.param(
            {"a": Chain(id=1, child=Chain(id=2))},
            ["a", "child", "id"],
            None,
            2,
            id="model_in_dict",
        ),
        pytest.param(
            _ExtraFieldsModel(name="n", other={"k": 1}),
            ["other", "k"],
            None,
            1,
            id="model_extra_field",
        ),
        pytest.param(
            _ExtraFieldsModel(name="n"),
            ["other"],
            "d",
            "d",
            id="model_extra_field_missing",
        ),
        pytest.param(
            Tree(id=1, children=[Tree(id=2)]),
            ["children[]", "id"],
            "d",
            "d",
            id="model_array_is_default",
        ),
        pytest.param(
            Tree(id=1, children=[Tree(id=2)]),
            ["children[0]", "id"],
            "d",
            "d",
            id="model_first_is_default",
        ),
        pytest.param(
            {"a": [Tree(id=1), Tree(id=2)]},
            ["a[]", "id"],
            None,
            [1, 2],
            id="models_in_array",
        ),
    ],
)
def test_get_value_by_path(data, keys, default_value, expected):
  """Reads keys, arrays and defaults from dicts, mappings and models."""
  actual = _common.get_value_by_path(data, keys, default_value=default_value)

  assert actual == expected
  assert type(actual) is type(expected)


def test_get_value_by_path_default_value_defaults_to_none():
  assert _common.get_value_by_path({"a": 1}, ["b"]) is None


def test_get_value_by_path_returns_the_stored_object():
  inner = {"b": 1}
  model = Chain(id=1, child=Chain(id=2))

  assert _common.get_value_by_path({"a": inner}, ["a"]) is inner
  assert _common.get_value_by_path(model, ["child"]) is model.child
  assert _common.get_value_by_path(model, ["_self"]) is model


def test_get_value_by_path_does_not_add_keys_to_defaultdict():
  data = collections.defaultdict(dict, a=1)

  assert _common.get_value_by_path(data, ["b", "c"], default_value="d") == "d"
  assert list(data) == ["a"]


def test_get_value_by_path_reads_model_without_iterating_it():
  """A model field is read by attribute, never by iterating the model."""

  class NotIterable(_common.BaseModel):
    name: Optional[str] = None

    def __iter__(self):
      raise AssertionError("model was iterated")

  model = NotIterable(name="n")

  assert _common.get_value_by_path(model, ["name"]) == "n"
  assert _common.get_value_by_path({"a": model}, ["a", "name"]) == "n"
  assert _common.get_value_by_path(model, ["missing"], default_value="d") == "d"


def test_get_value_by_path_reads_model_by_attribute_not_by_item():

  class ItemModel(_common.BaseModel):
    name: Optional[str] = "attr"

    def __contains__(self, key):
      return key == "name"

    def __getitem__(self, key):
      return "item"

  assert _common.get_value_by_path(ItemModel(), ["name"]) == "attr"


def test_get_value_by_path_reads_model_attribute_once():
  reads = []

  class CountsReads(_common.BaseModel):

    @property
    def computed(self):
      reads.append(1)
      return "value"

  assert _common.get_value_by_path(CountsReads(), ["computed"]) == "value"
  assert reads == [1]


def test_get_value_by_path_does_not_read_non_sdk_pydantic_model():

  class Plain(pydantic.BaseModel):
    name: Optional[str] = "n"

  assert _common.get_value_by_path(Plain(), ["name"], default_value="d") == "d"


def test_get_value_by_path_property_attribute_error_is_default():

  class Raises(_common.BaseModel):

    @property
    def computed(self):
      raise AttributeError("missing")

  actual = _common.get_value_by_path(Raises(), ["computed"], default_value="d")

  assert actual == "d"


def test_get_value_by_path_property_error_propagates():

  class Raises(_common.BaseModel):

    @property
    def computed(self):
      raise ValueError("boom")

  with pytest.raises(ValueError):
    _common.get_value_by_path(Raises(), ["computed"])


@pytest.mark.parametrize(
    "data",
    [
        pytest.param("abc", id="str"),
        pytest.param(["a"], id="list"),
        pytest.param(5, id="int"),
        pytest.param(object(), id="object"),
    ],
)
def test_get_value_by_path_non_mapping_raises_type_error(data):
  with pytest.raises(TypeError):
    _common.get_value_by_path(data, ["a"])


class _FalsyModel(SimpleModel):

  def __bool__(self):
    return False


class _ItemModel(SimpleModel):

  def __contains__(self, key):
    return key == "name"

  def __getitem__(self, key):
    return "item"


class _PlainPydanticModel(pydantic.BaseModel):
  name: Optional[str] = "n"


@pytest.mark.parametrize(
    "data",
    [
        {"name": "n", "value": None},
        {},
        SimpleModel(name="n", value=0),
        _FalsyModel(name="n", value=0),
        _ItemModel(name="n", value=0),
        _PlainPydanticModel(),
        _ExtraFieldsModel(name="n", other=1),
        collections.OrderedDict(name="n"),
        _CaseInsensitiveDict(name="n"),
        collections.defaultdict(str),
        "a string",
        "",
        ["a list"],
        0,
        None,
    ],
)
@pytest.mark.parametrize("key", ["name", "NAME", "value", "other", "missing"])
@pytest.mark.parametrize("default", [None, "d"])
def test_field_getter_reads_like_get_value_by_path(data, key, default):
  """Every kind of object gives what `get_value_by_path` gives for one key."""
  expected = _common.get_value_by_path(data, [key], default_value=default)

  assert _common.field_getter(data)(key, default) == expected


def test_field_getter_does_not_add_keys_to_defaultdict():
  data = collections.defaultdict(dict, a=1)

  assert _common.field_getter(data)("b", None) is None
  assert list(data) == ["a"]


def test_field_getter_reads_dict_and_model_directly(monkeypatch):
  model = SimpleModel(name="n", value=0)
  monkeypatch.setattr(_common, "get_value_by_path", None)

  assert _common.field_getter({"name": "n"})("name", "d") == "n"
  assert _common.field_getter(model)("name", "d") == "n"


def test_field_getter_defaults_on_attribute_error_only():
  """AttributeError returns the default; other property errors propagate."""

  class Raises(_common.BaseModel):

    @property
    def missing(self):
      raise AttributeError("missing")

    @property
    def broken(self):
      raise ValueError("boom")

  read = _common.field_getter(Raises())

  assert read("missing", "d") == "d"
  with pytest.raises(ValueError):
    read("broken", "d")


def test_check_field_type_mismatches_no_warning_for_correct_types(caplog):
  """Test that no warning is logged when types match."""

  class ModelA(_common.BaseModel):
    value: int

  class TestModel(_common.BaseModel):
    model_a: ModelA

  # Should not warn - dict will be converted to ModelA by Pydantic
  data = {"model_a": {"value": 123}}

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    result = TestModel.model_validate(data)

  assert result.model_a.value == 123
  assert len(caplog.records) == 0


def test_check_field_type_mismatches_warns_on_pydantic_type_mismatch(caplog):
  """Test that warning is logged when Pydantic model types mismatch."""

  class ModelA(_common.BaseModel):
    value: int

  class ModelB(_common.BaseModel):
    value: str

  class TestModel(_common.BaseModel):
    model_field: ModelA

  # Create an instance of ModelB (wrong type)
  model_b_instance = ModelB(value="test")

  # Pass the wrong Pydantic model instance
  data = {"model_field": model_b_instance}

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    TestModel._check_field_type_mismatches(data)

  assert len(caplog.records) == 1
  assert "Type mismatch in TestModel.model_field" in caplog.records[0].message
  assert "expected ModelA, got ModelB" in caplog.records[0].message


def test_check_field_type_mismatches_no_warning_for_none_values(caplog):
  """Test that no warning is logged for None values."""

  class ModelA(_common.BaseModel):
    value: int

  class TestModel(_common.BaseModel):
    model_field: Optional[ModelA] = None

  data = {"model_field": None}

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    result = TestModel.model_validate(data)

  assert result.model_field is None
  assert len(caplog.records) == 0


def test_check_field_type_mismatches_no_warning_for_missing_fields(caplog):
  """Test that no warning is logged for missing fields."""

  class ModelA(_common.BaseModel):
    value: int

  class TestModel(_common.BaseModel):
    model_field: Optional[ModelA] = None

  data = {}

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    result = TestModel.model_validate(data)

  assert result.model_field is None
  assert len(caplog.records) == 0


def test_check_field_type_mismatches_no_warning_for_primitive_types(caplog):
  """Test that no warning is logged for primitive type mismatches."""

  class TestModel(_common.BaseModel):
    int_field: int
    str_field: str

  # Even though we're passing wrong primitive types, we should not warn
  # (Pydantic will handle validation)
  data = {"int_field": "123", "str_field": "test"}

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    # This will succeed because Pydantic can coerce "123" to int
    result = TestModel.model_validate(data)

  assert result.int_field == 123
  assert result.str_field == "test"
  assert len(caplog.records) == 0


def test_check_field_type_mismatches_handles_optional_unwrapping(caplog):
  """Test that Optional types are properly unwrapped before checking."""

  class ModelA(_common.BaseModel):
    value: int

  class ModelB(_common.BaseModel):
    value: str

  class TestModel(_common.BaseModel):
    model_field: Optional[ModelA] = None

  # Pass wrong Pydantic model type
  model_b_instance = ModelB(value="test")
  data = {"model_field": model_b_instance}

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    TestModel._check_field_type_mismatches(data)

  assert len(caplog.records) == 1
  assert "expected ModelA, got ModelB" in caplog.records[0].message


def test_check_field_type_mismatches_no_warning_for_correct_pydantic_instance(caplog):
  """Test that no warning is logged when correct Pydantic instance is provided."""

  class ModelA(_common.BaseModel):
    value: int

  class TestModel(_common.BaseModel):
    model_field: ModelA

  # Pass correct Pydantic model instance
  model_a_instance = ModelA(value=42)
  data = {"model_field": model_a_instance}

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    result = TestModel.model_validate(data)

  assert result.model_field.value == 42
  assert len(caplog.records) == 0


def test_check_field_type_mismatches_with_multiple_fields(caplog):
  """Test checking multiple fields with mixed scenarios."""

  class ModelA(_common.BaseModel):
    value: int

  class ModelB(_common.BaseModel):
    value: str

  class TestModel(_common.BaseModel):
    field_a: ModelA
    field_b: Optional[ModelA] = None
    field_c: str

  model_b_instance = ModelB(value="wrong")
  data = {
      "field_a": model_b_instance,  # Wrong type - should warn
      "field_b": None,  # None - should not warn
      "field_c": "test",  # Primitive - should not warn
  }

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    TestModel._check_field_type_mismatches(data)

  # Should only warn about field_a
  assert len(caplog.records) == 1
  assert "field_a" in caplog.records[0].message
  assert "expected ModelA, got ModelB" in caplog.records[0].message


def test_check_field_type_mismatches_generic_type_no_error(caplog):
  """Test that validation doesn't crash on generic types like list[str]."""
  class TestModel(_common.BaseModel):
    tags: list[str]

  data = {"tags": ["a", "b"]}

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    TestModel.model_validate(data)

  assert len(caplog.records) == 0


# pylint: disable=protected-access


def test_check_field_type_mismatches_inspects_annotations_once(monkeypatch):
  """Test that a class's annotations are not inspected on every validation."""

  class ModelA(_common.BaseModel):
    value: int

  class TestModel(_common.BaseModel):
    model_field: Optional[ModelA] = None
    str_field: Optional[str] = None

  inspected = []
  get_origin = _common.get_origin

  def counting_get_origin(annotation):
    inspected.append(annotation)
    return get_origin(annotation)

  monkeypatch.setattr(_common, "get_origin", counting_get_origin)
  TestModel(model_field=ModelA(value=1), str_field="a")
  assert inspected
  inspected.clear()

  TestModel(model_field=ModelA(value=2), str_field="b")

  assert not inspected


def test_check_field_type_mismatches_without_model_fields_skips_the_input():
  """Test that a class with no model fields does not read its input."""

  class TestModel(_common.BaseModel):
    str_field: Optional[str] = None

  class UnreadDict(dict):

    def __iter__(self):
      raise AssertionError("input was read")

    def get(self, key, default=None):
      raise AssertionError("input was read")

  data = UnreadDict(str_field="a")

  assert TestModel._check_field_type_mismatches(data) is data


def test_check_field_type_mismatches_uses_get_for_dict_subclasses(caplog):
  """Test that dict subclasses use get() without iterating or indexing."""

  class ModelA(_common.BaseModel):
    value: int

  class ModelB(_common.BaseModel):
    value: int

  class TestModel(_common.BaseModel):
    field_a: Optional[ModelA] = None
    field_b: Optional[ModelA] = None

  class UnreadDict(dict):

    def __iter__(self):
      raise AssertionError("input was iterated")

    def __getitem__(self, key):
      raise AssertionError("input was indexed")

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    config = types.GenerateContentConfig.model_validate(
        UnreadDict(max_output_tokens=1)
    )
    assert config.max_output_tokens == 1
    assert not caplog.records

    wrong = ModelB(value=1)
    data = UnreadDict(field_b=wrong, field_a=wrong)
    assert TestModel._check_field_type_mismatches(data) is data

  assert [record.message for record in caplog.records] == [
      "Type mismatch in TestModel.field_a: expected ModelA, got ModelB",
      "Type mismatch in TestModel.field_b: expected ModelA, got ModelB",
  ]


def test_check_field_type_mismatches_uses_declared_name_for_enum_key(caplog):
  """Test that non-plain string keys log the declared field name."""

  class FieldName(str, Enum):
    MODEL_FIELD = "model_field"

  class RenamedKey(str):

    def __str__(self):
      return "custom_str"

  class ModelA(_common.BaseModel):
    value: int

  class ModelB(_common.BaseModel):
    value: int

  class TestModel(_common.BaseModel):
    model_field: Optional[ModelA] = None

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    for key in (FieldName.MODEL_FIELD, RenamedKey("model_field")):
      data = {key: ModelB(value=1)}
      assert TestModel._check_field_type_mismatches(data) is data

  assert [record.message for record in caplog.records] == [
      "Type mismatch in TestModel.model_field: expected ModelA, got ModelB",
      "Type mismatch in TestModel.model_field: expected ModelA, got ModelB",
  ]


def test_check_field_type_mismatches_warns_on_every_validation(caplog):
  """Test that building a model warns each time, not only the first."""

  class ModelA(_common.BaseModel):
    value: int

  class ModelB(_common.BaseModel):
    value: int

  class TestModel(_common.BaseModel):
    model_field: Optional[ModelA] = None
    str_field: Optional[str] = None

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    first = TestModel(model_field=ModelB(value=1), str_field="a")
    second = TestModel.model_validate({"model_field": ModelB(value=2)})

  assert isinstance(first.model_field, ModelA)
  assert isinstance(second.model_field, ModelA)
  assert [record.message for record in caplog.records] == [
      "Type mismatch in TestModel.model_field: expected ModelA, got ModelB",
      "Type mismatch in TestModel.model_field: expected ModelA, got ModelB",
  ]


def test_check_field_type_mismatches_warns_for_model_input(caplog):
  """Test that a Pydantic model input is checked through its attributes."""

  class ModelA(_common.BaseModel):
    value: int

  class ModelB(_common.BaseModel):
    value: int

  class TestModel(_common.BaseModel):
    model_field: Optional[ModelA] = None
    str_field: Optional[str] = None

  class LookalikeModel(_common.BaseModel):
    model_field: Optional[ModelB] = None

  class UnrelatedModel(_common.BaseModel):
    value: Optional[int] = None

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    TestModel._check_field_type_mismatches(UnrelatedModel(value=1))
    TestModel._check_field_type_mismatches(LookalikeModel())
    assert len(caplog.records) == 0

    result = TestModel.model_validate(
        LookalikeModel(model_field=ModelB(value=1))
    )

  assert isinstance(result.model_field, ModelA)
  assert [record.message for record in caplog.records] == [
      "Type mismatch in TestModel.model_field: expected ModelA, got ModelB"
  ]


def test_check_field_type_mismatches_checks_plain_pydantic_models(caplog):
  """Test that non-SDK Pydantic inputs, fields and values are checked."""

  class PlainA(pydantic.BaseModel):
    value: int

  class PlainB(pydantic.BaseModel):
    value: int

  class TestModel(_common.BaseModel):
    model_field: Optional[PlainA] = None

  class PlainInput(pydantic.BaseModel):
    model_field: Optional[PlainB] = None

  class NotAModel:
    model_field = PlainB(value=1)

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    TestModel._check_field_type_mismatches(NotAModel())
    assert not caplog.records

    TestModel._check_field_type_mismatches(
        PlainInput(model_field=PlainB(value=1))
    )

  assert [record.message for record in caplog.records] == [
      "Type mismatch in TestModel.model_field: expected PlainA, got PlainB"
  ]


def test_check_field_type_mismatches_warns_in_field_order(caplog):
  """Test that several mismatches are reported in the order of the fields."""

  class ModelA(_common.BaseModel):
    value: int

  class ModelB(_common.BaseModel):
    value: str

  class TestModel(_common.BaseModel):
    field_a: Optional[ModelA] = None
    field_b: ModelA
    field_c: Optional[ModelA] = None

  wrong = ModelB(value="wrong")
  data = {"field_c": wrong, "field_b": wrong, "field_a": wrong}

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    result = TestModel._check_field_type_mismatches(data)

  assert result is data
  assert [record.message for record in caplog.records] == [
      "Type mismatch in TestModel.field_a: expected ModelA, got ModelB",
      "Type mismatch in TestModel.field_b: expected ModelA, got ModelB",
      "Type mismatch in TestModel.field_c: expected ModelA, got ModelB",
  ]


def test_check_field_type_mismatches_checks_each_class_own_fields(caplog):
  """Test that a subclass is checked against its own and inherited fields."""

  class ModelA(_common.BaseModel):
    value: int

  class ModelB(_common.BaseModel):
    value: str

  class ParentModel(_common.BaseModel):
    parent_field: Optional[ModelA] = None

  class ChildModel(ParentModel):
    child_field: Optional[ModelA] = None

  wrong = ModelB(value="wrong")
  data = {"parent_field": wrong, "child_field": wrong}

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    ParentModel._check_field_type_mismatches(data)
    ChildModel._check_field_type_mismatches(data)
    ParentModel._check_field_type_mismatches(data)

  assert [record.message for record in caplog.records] == [
      "Type mismatch in ParentModel.parent_field: expected ModelA, got ModelB",
      "Type mismatch in ChildModel.parent_field: expected ModelA, got ModelB",
      "Type mismatch in ChildModel.child_field: expected ModelA, got ModelB",
      "Type mismatch in ParentModel.parent_field: expected ModelA, got ModelB",
  ]


def test_check_field_type_mismatches_compares_by_isinstance(caplog):
  """Test that a subclass instance matches and a parent instance does not."""

  class ModelA(_common.BaseModel):
    value: int

  class SubModelA(ModelA):
    pass

  class TestModel(_common.BaseModel):
    base_field: Optional[ModelA] = None
    sub_field: Optional[SubModelA] = None

  data = {"base_field": SubModelA(value=1), "sub_field": ModelA(value=2)}

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    TestModel._check_field_type_mismatches(data)

  assert [record.message for record in caplog.records] == [
      "Type mismatch in TestModel.sub_field: expected SubModelA, got ModelA"
  ]


def test_check_field_type_mismatches_no_warning_for_unchecked_fields(caplog):
  """Test that only fields annotated with one model class are checked."""

  class ModelA(_common.BaseModel):
    value: int

  class ModelB(_common.BaseModel):
    value: str

  class ModelC(_common.BaseModel):
    value: int

  class TestModel(_common.BaseModel):
    two_models: Optional[typing.Union[ModelA, ModelC]] = None
    model_list: Optional[List[ModelA]] = None
    any_field: Optional[typing.Any] = None
    str_field: Optional[str] = None
    model_field: Optional[ModelA] = None

  wrong = ModelB(value="wrong")
  data = {
      "two_models": wrong,
      "model_list": [wrong],
      "any_field": wrong,
      "str_field": wrong,
      "unknown_field": wrong,
      "model_field": {"value": 1},
  }

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    assert TestModel._check_field_type_mismatches(data) is data
    for other_input in ([wrong], "text", 5, None):
      assert TestModel._check_field_type_mismatches(other_input) is other_input

  assert len(caplog.records) == 0


def test_check_field_type_mismatches_after_forward_reference_resolves(caplog):
  """Test that a field is checked once a rebuild resolves its annotation."""

  class FieldModel(_common.BaseModel):
    later: Optional["LaterModel"] = None

  class OtherModel(_common.BaseModel):
    value: Optional[str] = None

  data = {"later": OtherModel(value="a")}

  with caplog.at_level(logging.WARNING, logger="google_genai._common"):
    FieldModel._check_field_type_mismatches(data)
    assert not caplog.records

    class LaterModel(_common.BaseModel):
      value: Optional[str] = None

    FieldModel.model_rebuild()
    FieldModel._check_field_type_mismatches(data)

  assert [record.message for record in caplog.records] == [
      "Type mismatch in FieldModel.later: expected LaterModel, got OtherModel"
  ]


# pylint: enable=protected-access


class _ForwardRefOuterModel(_common.BaseModel):
  # Declared before the model it points at, the way the generated types
  # sometimes are, so the annotation is a forward reference.
  items: Optional[List["_ForwardRefInnerModel"]] = None


class _ForwardRefInnerModel(_common.BaseModel):
  value: Optional[str] = None


def test_from_response_resolves_forward_references():
  """Extra fields are pruned from nested models declared as forward references.

  Models are built on first use, so until something builds the outer model its
  `items` annotation holds an unresolved reference to `_ForwardRefInnerModel`
  rather than the class, and the pruning walk has nothing to recurse into.
  """
  assert not _ForwardRefOuterModel.__pydantic_complete__

  result = _ForwardRefOuterModel._from_response(
      response={"items": [{"value": "a", "extraField": 1}]}, kwargs={}
  )

  assert result.items is not None
  assert result.items[0].value == "a"


class _PrunedNestedModel(_common.BaseModel):
  name: Optional[str] = None


class _FreeFormJsonModel(_common.BaseModel):
  # Mirrors PredictResponse: model servers return arbitrary JSON here.
  predictions: Optional[List[typing.Any]] = None
  metadata: Optional[typing.Any] = None
  nested: Optional[_PrunedNestedModel] = None
  nested_list: Optional[List[_PrunedNestedModel]] = None


@pytest.mark.parametrize(
    "response,field,expected",
    [
        pytest.param(
            {"predictions": [{"content": "a", "score": 0.9}]},
            "predictions",
            [{"content": "a", "score": 0.9}],
            id="dicts_in_list_of_any",
        ),
        pytest.param(
            {"predictions": ["a", {"content": "b"}, [0.1, 0.2]]},
            "predictions",
            ["a", {"content": "b"}, [0.1, 0.2]],
            id="mixed_items_in_list_of_any",
        ),
        pytest.param(
            {"metadata": {"tokens": 3, "extraField": True}},
            "metadata",
            {"tokens": 3, "extraField": True},
            id="dict_in_any",
        ),
    ],
)
def test_from_response_keeps_free_form_json(response, field, expected):
  """Dicts in `Any`-typed fields are free-form JSON and are kept verbatim."""
  result = _FreeFormJsonModel._from_response(response=response, kwargs={})

  assert getattr(result, field) == expected


def test_from_response_still_prunes_nested_models_next_to_any_fields():
  """Pruning still recurses into BaseModel fields alongside `Any` fields."""
  result = _FreeFormJsonModel._from_response(
      response={
          "predictions": [{"content": "a"}],
          "nested": {"name": "n", "extraField": 1},
          "nestedList": [{"name": "m", "extraField": 2}],
          "unknownTopLevel": 3,
      },
      kwargs={},
  )

  assert result.predictions == [{"content": "a"}]
  assert result.nested.name == "n"
  assert "extra_field" not in result.nested.model_dump()
  assert result.nested_list[0].name == "m"
  assert "unknown_top_level" not in result.model_dump()


class _AnnotatedNestedModel(_common.BaseModel):
  nested: Optional[typing.Annotated[_PrunedNestedModel, "metadata"]] = None
  nested_list: Optional[
      List[typing.Annotated[_PrunedNestedModel, "metadata"]]
  ] = None


def test_from_response_prunes_annotated_nested_models():
  """`Annotated[Model, ...]` fields are pruned like `Model` fields."""
  result = _AnnotatedNestedModel._from_response(
      response={
          "nested": {"name": "n", "extraField": 1},
          "nestedList": [{"name": "m", "extraField": 2}],
      },
      kwargs={},
  )

  assert result.nested.name == "n"
  assert result.nested_list[0].name == "m"


# pylint: disable=protected-access


class _PrunePlanModel(_common.BaseModel):
  nested_model: Optional[_PrunedNestedModel] = None
  nested_list: Optional[List[_PrunedNestedModel]] = None
  struct_list: Optional[List[typing.Dict[str, typing.Any]]] = None
  free_form: Optional[typing.Any] = None
  name: Optional[str] = None


def test_prune_plan_covers_field_names_and_aliases():
  """Both spellings of a field map to the models its value is pruned against."""
  assert _common._prune_plan(_PrunePlanModel) == {
      "nested_model": (_PrunedNestedModel, None),
      "nestedModel": (_PrunedNestedModel, None),
      "nested_list": (None, _PrunedNestedModel),
      "nestedList": (None, _PrunedNestedModel),
      "struct_list": (None, None),
      "structList": (None, None),
      "free_form": (None, None),
      "freeForm": (None, None),
      "name": (None, None),
  }


def test_prune_plan_is_worked_out_once_per_model():
  assert _common._prune_plan(_PrunePlanModel) is _common._prune_plan(
      _PrunePlanModel
  )


def test_prune_plan_of_a_subclass_covers_its_own_fields():
  """A plan cached for a parent class is not reused for its subclass."""

  class Parent(_common.BaseModel):
    name: Optional[str] = None

  class Child(Parent):
    nested_model: Optional[_PrunedNestedModel] = None

  assert _common._prune_plan(Parent) == {"name": (None, None)}
  assert _common._prune_plan(Child) == {
      "name": (None, None),
      "nested_model": (_PrunedNestedModel, None),
      "nestedModel": (_PrunedNestedModel, None),
  }


def test_prune_plan_skips_a_field_without_an_alias():

  class PlainModel(pydantic.BaseModel):
    name: Optional[str] = None

  assert _common._prune_plan(PlainModel) == {"name": (None, None)}
  assert not hasattr(PlainModel, "_prune_plan_cache")


def test_remove_extra_fields_prunes_every_level_in_place():
  """Unknown keys go at every level; free-form values are left alone."""
  response = {
      "nestedModel": {"name": "a", "extraField": 1},
      "nested_model": None,
      "nested_list": [{"name": "b", "extra_field": 2}, "not a dict"],
      "nestedList": None,
      "structList": [{"extraField": 3}],
      "freeForm": {"extraField": 4},
      "name": {"extraField": 5},
      "extraField": 6,
      "extra_field": 7,
  }

  _common._remove_extra_fields(_PrunePlanModel, response)

  assert response == {
      "nestedModel": {"name": "a"},
      "nested_model": None,
      "nested_list": [{"name": "b"}, "not a dict"],
      "nestedList": None,
      "structList": [{"extraField": 3}],
      "freeForm": {"extraField": 4},
      "name": {"extraField": 5},
  }


def test_remove_extra_fields_follows_forward_reference_resolved_later():
  """A model that could not be built yet is looked at again once it can be."""

  class Outer(_common.BaseModel):
    items: Optional[List["Inner"]] = None

  response = {"items": [{"value": "a", "extraField": 1}]}
  _common._remove_extra_fields(Outer, response)
  assert response == {"items": [{"value": "a", "extraField": 1}]}
  assert Outer._prune_plan_cache is None

  class Inner(_common.BaseModel):
    value: Optional[str] = None

  Outer.model_rebuild()
  _common._remove_extra_fields(Outer, response)

  assert response == {"items": [{"value": "a"}]}


def test_remove_extra_fields_follows_a_forced_rebuild():
  """A model rebuilt after its fields were changed is looked at again."""

  class Inner(_common.BaseModel):
    value: Optional[str] = None

  class Outer(_common.BaseModel):
    item: Optional[typing.Any] = None

  response = {"item": {"value": "a", "extraField": 1}}
  _common._remove_extra_fields(Outer, response)
  assert response == {"item": {"value": "a", "extraField": 1}}

  Outer.model_fields["item"].annotation = Optional[Inner]
  Outer.model_rebuild(force=True)
  _common._remove_extra_fields(Outer, response)

  assert response == {"item": {"value": "a"}}


def test_from_response_reuses_cached_plan_across_response_shapes():
  """A plan cached on a partial response still prunes later shapes."""

  class Response(_common.BaseModel):
    nested_model: Optional[_PrunedNestedModel] = None
    nested_list: Optional[List[_PrunedNestedModel]] = None
    free_form: Optional[typing.Any] = None

  assert Response._prune_plan_cache is None

  first_response = {"nestedModel": {"name": "a", "extraField": 1}}
  first = Response._from_response(response=first_response, kwargs={})
  cached_plan = Response._prune_plan_cache

  second_response = {
      "nested_list": [{"name": "b", "extraField": 2}],
      "freeForm": {"extraField": 3, "nested": {"unknownKey": 4}},
  }
  second = Response._from_response(response=second_response, kwargs={})

  assert cached_plan is not None
  assert Response._prune_plan_cache is cached_plan
  assert first == Response(nested_model=_PrunedNestedModel(name="a"))
  assert first_response == {"nestedModel": {"name": "a"}}
  assert second == Response(
      nested_list=[_PrunedNestedModel(name="b")],
      free_form={"extraField": 3, "nested": {"unknownKey": 4}},
  )
  assert second_response["nested_list"] == [{"name": "b"}]


# pylint: enable=protected-access


def _build_from_threads(model_class, num_threads):
  """Instantiates `model_class` from threads released together."""
  barrier = threading.Barrier(num_threads)

  def build():
    barrier.wait()
    return model_class(max_output_tokens=1, seed=42).max_output_tokens

  with concurrent.futures.ThreadPoolExecutor(num_threads) as executor:
    futures = [executor.submit(build) for _ in range(num_threads)]
  errors_seen = [f.exception() for f in futures if f.exception()]
  results = [f.result() for f in futures if not f.exception()]
  return results, errors_seen


def test_concurrent_first_use_does_not_race_model_build(monkeypatch):
  """Threads that first use a model together build it one at a time."""
  # Unserialized builds of one class can delete each other's validator.
  original = pydantic.BaseModel.__dict__["model_rebuild"].__func__
  threads_inside = collections.Counter()
  counter_lock = threading.Lock()
  max_threads_inside = 0
  first_call = True
  second_thread_entered = threading.Event()

  def tracking(
      cls,
      *,
      force=False,
      raise_errors=True,
      _parent_namespace_depth=2,
      _types_namespace=None,
  ):
    nonlocal max_threads_inside, first_call
    ident = threading.get_ident()
    with counter_lock:
      threads_inside[ident] += 1
      max_threads_inside = max(max_threads_inside, len(threads_inside))
      is_first = first_call
      first_call = False
      if len(threads_inside) > 1:
        second_thread_entered.set()
    try:
      if is_first:
        second_thread_entered.wait(timeout=1.0)
      return original(
          cls,
          force=force,
          raise_errors=raise_errors,
          _parent_namespace_depth=(
              _parent_namespace_depth + 1 if _parent_namespace_depth > 0 else 0
          ),
          _types_namespace=_types_namespace,
      )
    finally:
      with counter_lock:
        threads_inside[ident] -= 1
        if not threads_inside[ident]:
          del threads_inside[ident]

  monkeypatch.setattr(
      pydantic.BaseModel, "model_rebuild", classmethod(tracking)
  )

  class _FreshConfig(types.GenerateContentConfig):
    pass

  results, errors_seen = _build_from_threads(_FreshConfig, 8)

  assert not errors_seen
  assert results == [1] * 8
  assert max_threads_inside == 1


def test_concurrent_first_use_of_fresh_models_succeeds():
  """Many threads can instantiate a model nothing has built yet.

  A smoke test only: the race does not reproduce reliably this way, so
  `test_concurrent_first_use_does_not_race_model_build` is the regression test.
  """
  original_interval = sys.getswitchinterval()
  sys.setswitchinterval(1e-6)
  try:
    for _ in range(3):

      class _FreshConfig(types.GenerateContentConfig):
        pass

      results, errors_seen = _build_from_threads(_FreshConfig, 16)
      assert not errors_seen
      assert results == [1] * 16
  finally:
    sys.setswitchinterval(original_interval)


def test_model_rebuild_returns_none_when_built():
  """A built model skips the rebuild unless `force` is set."""

  class Model(_common.BaseModel):
    x: int

  Model(x=1)

  assert Model.model_rebuild() is None
  assert Model.model_rebuild(force=True)
  assert Model(x=2).x == 2


def test_model_rebuild_resolves_caller_namespace():
  """`model_rebuild` resolves forward references in the caller's locals.

  The alias is defined after the class, so only the caller frame has it.
  """

  class Model(_common.BaseModel):
    x: "later_int"

  later_int = int

  Model.model_rebuild()

  assert Model.model_fields["x"].annotation is later_int
  assert Model(x=1).x == 1
