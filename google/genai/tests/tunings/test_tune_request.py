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

"""Unit tests for the request body built by tunings.tune().

These assert the exact JSON keys sent to the API. The replay tests compare
request bodies ignoring key casing, so they cannot catch snake_case keys
being sent where the API expects camelCase.
"""

from unittest import mock

from google.auth import credentials as google_auth_credentials

from ... import Client
from ... import types


def _build_test_client() -> Client:
  return Client(
      vertexai=True,
      project='project-id',
      location='us-central1',
      credentials=google_auth_credentials.AnonymousCredentials(),
  )


def _capture_request_dict(client: Client, **tune_kwargs) -> dict[str, object]:
  """Calls tunings.tune() without sending a request and returns the body."""
  with mock.patch.object(
      client._api_client, 'request', autospec=True
  ) as mock_request:
    mock_request.return_value = types.HttpResponse(
        headers={},
        body=(
            '{"name": "projects/project-id/locations/us-central1/tuningJobs/1"}'
        ),
    )
    client.tunings.tune(**tune_kwargs)
  return mock_request.call_args.args[2]


def test_pretuned_model_with_checkpoint_id_uses_camel_case_keys():
  client = _build_test_client()

  request_dict = _capture_request_dict(
      client,
      base_model='projects/project-id/locations/us-central1/models/2',
      training_dataset=types.TuningDataset(gcs_uri='gs://bucket/train.jsonl'),
      config=types.CreateTuningJobConfig(pre_tuned_model_checkpoint_id='3'),
  )

  assert request_dict['preTunedModel'] == {
      'tunedModelName': 'projects/project-id/locations/us-central1/models/2',
      'checkpointId': '3',
  }


def test_pretuned_model_without_checkpoint_id_uses_camel_case_keys():
  client = _build_test_client()

  request_dict = _capture_request_dict(
      client,
      base_model='projects/project-id/locations/us-central1/models/2',
      training_dataset=types.TuningDataset(gcs_uri='gs://bucket/train.jsonl'),
  )

  assert request_dict['preTunedModel'] == {
      'tunedModelName': 'projects/project-id/locations/us-central1/models/2',
  }
