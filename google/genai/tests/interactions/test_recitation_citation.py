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
"""Tests for RecitationCitation in `google.genai.interactions`."""

from ... import interactions


def test_recitation_citation_roundtrip() -> None:
  citation = interactions.RecitationCitation(
      start_index=0,
      end_index=42,
      uri="https://example.com/repo",
      license="Apache-2.0",
  )

  dumped = citation.model_dump()
  assert dumped == {
      "type": "recitation_citation",
      "start_index": 0,
      "end_index": 42,
      "uri": "https://example.com/repo",
      "license": "Apache-2.0",
  }

  dumped_partial = interactions.RecitationCitation(
      uri="https://example.com/repo",
  ).model_dump(exclude_unset=True)
  assert dumped_partial == {
      "type": "recitation_citation",
      "uri": "https://example.com/repo",
  }

  dumped_by_field_name = citation.model_dump(by_alias=False)
  assert dumped_by_field_name == dumped

  text_content = interactions.TextContent.model_validate({
      "type": "text",
      "text": "Recited snippet",
      "annotations": [dumped],
  })
  assert text_content.annotations is not None
  assert len(text_content.annotations) == 1
  parsed = text_content.annotations[0]
  assert isinstance(parsed, interactions.RecitationCitation)
  assert parsed.type == "recitation_citation"
  assert parsed.start_index == 0
  assert parsed.end_index == 42
  assert parsed.uri == "https://example.com/repo"
  assert parsed.license == "Apache-2.0"
