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

"""Unit tests for the reference image configs sent by models.edit_image.

These assert the exact request body, because the replay tests match recorded
bodies ignoring key casing and would not catch snake_case keys on the wire.
"""

import json
from unittest import mock

from ... import _api_client
from ... import models
from ... import types


def _make_vertex_api_client() -> mock.MagicMock:
  api_client = mock.MagicMock(spec=_api_client.BaseApiClient)
  api_client.vertexai = True
  api_client.project = 'test-project'
  api_client.location = 'us-central1'
  setattr(api_client, '_http_options', {'headers': {}})
  api_client.request.return_value = types.HttpResponse(
      headers={'content-type': 'application/json'},
      body=json.dumps({'predictions': []}),
  )
  return api_client


def _edit_image_request_body(api_client: mock.MagicMock) -> dict[str, object]:
  """Returns the JSON body that edit_image hands to the API client."""
  models.Models(api_client).edit_image(
      model='imagen-3.0-capability-001',
      prompt='A church in the mountain.',
      reference_images=[
          types.StyleReferenceImage(
              reference_id=1,
              reference_image=types.Image(gcs_uri='gs://bucket/style.png'),
              config=types.StyleReferenceConfig(
                  style_description='glowing style',
              ),
          ),
          types.SubjectReferenceImage(
              reference_id=2,
              reference_image=types.Image(gcs_uri='gs://bucket/subject.png'),
              config=types.SubjectReferenceConfig(
                  subject_type=types.SubjectReferenceType.SUBJECT_TYPE_PRODUCT,
                  subject_description='A multi-colored letter G',
              ),
          ),
      ],
      config=types.EditImageConfig(number_of_images=1),
  )
  api_client.request.assert_called_once()
  _, _, request_dict, _ = api_client.request.call_args.args
  return json.loads(json.dumps(request_dict))


def test_style_reference_config_uses_camel_case_keys():
  """style_image_config fields are sent as styleImageConfig.styleDescription."""
  api_client = _make_vertex_api_client()

  body = _edit_image_request_body(api_client)

  assert body['instances'][0]['referenceImages'][0] == {
      'referenceImage': {'gcsUri': 'gs://bucket/style.png'},
      'referenceId': 1,
      'referenceType': 'REFERENCE_TYPE_STYLE',
      'styleImageConfig': {'styleDescription': 'glowing style'},
  }


def test_subject_reference_config_uses_camel_case_keys():
  """subject_image_config fields are sent as subjectType/subjectDescription."""
  api_client = _make_vertex_api_client()

  body = _edit_image_request_body(api_client)

  assert body['instances'][0]['referenceImages'][1] == {
      'referenceImage': {'gcsUri': 'gs://bucket/subject.png'},
      'referenceId': 2,
      'referenceType': 'REFERENCE_TYPE_SUBJECT',
      'subjectImageConfig': {
          'subjectType': 'SUBJECT_TYPE_PRODUCT',
          'subjectDescription': 'A multi-colored letter G',
      },
  }


def test_reference_configs_accept_dicts():
  """Dict inputs are converted to camelCase keys as well."""
  api_client = _make_vertex_api_client()

  models.Models(api_client).edit_image(
      model='imagen-3.0-capability-001',
      prompt='A church in the mountain.',
      reference_images=[
          {
              'reference_id': 1,
              'reference_image': {'gcs_uri': 'gs://bucket/style.png'},
              'style_image_config': {'style_description': 'glowing style'},
          },
          {
              'reference_id': 2,
              'reference_image': {'gcs_uri': 'gs://bucket/subject.png'},
              'subject_image_config': {
                  'subject_type': 'SUBJECT_TYPE_PERSON',
                  'subject_description': 'A person',
              },
          },
      ],
  )
  api_client.request.assert_called_once()
  _, _, request_dict, _ = api_client.request.call_args.args
  reference_images = json.loads(json.dumps(request_dict))['instances'][0][
      'referenceImages'
  ]

  assert reference_images[0]['styleImageConfig'] == {
      'styleDescription': 'glowing style'
  }
  assert reference_images[1]['subjectImageConfig'] == {
      'subjectType': 'SUBJECT_TYPE_PERSON',
      'subjectDescription': 'A person',
  }
