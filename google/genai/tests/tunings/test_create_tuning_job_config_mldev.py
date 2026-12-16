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

from ... import types
from ... import tunings


def test_learning_rate_multiplier_written_to_parent_object():
  """learning_rate_multiplier must land on the request, not the discarded to_object."""
  params = types._CreateTuningJobParametersPrivate(
      base_model='models/gemini-2.0-flash-001',
      training_dataset={
          'examples': [{'text_input': 'hi', 'output': 'hello'}]
      },
      config={
          'epoch_count': 3,
          'learning_rate': 0.001,
          'learning_rate_multiplier': 2.0,
      },
  )
  request_dict = tunings._CreateTuningJobParametersPrivate_to_mldev(
      params, None, params
  )
  hyperparams = request_dict['tuningTask']['hyperparameters']
  assert hyperparams['epochCount'] == 3
  assert hyperparams['learningRate'] == 0.001
  assert hyperparams['learningRateMultiplier'] == 2.0
