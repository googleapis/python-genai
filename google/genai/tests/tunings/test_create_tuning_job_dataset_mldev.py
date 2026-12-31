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

from ... import tunings
from ... import types


def test_examples_dataset_written_to_parent_object():
  """Inline examples must land on the mldev request, not a discarded dict."""
  params = types._CreateTuningJobParametersPrivate(
      base_model='models/gemini-2.0-flash-001',
      training_dataset=types.TuningDataset(
          examples=[
              types.TuningExample(text_input='hi', output='hello'),
              types.TuningExample(text_input='bye', output='goodbye'),
          ]
      ),
      config=types.CreateTuningJobConfig(epoch_count=3),
  )
  request_dict = tunings._CreateTuningJobParametersPrivate_to_mldev(
      params, None, params
  )
  examples = request_dict['tuningTask']['trainingData']['examples']['examples']
  assert len(examples) == 2
  assert request_dict['tuningTask']['hyperparameters']['epochCount'] == 3
