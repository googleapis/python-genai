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


"""Tests for client initialization."""

import asyncio
import concurrent.futures
import inspect
import logging
import os
import ssl
import sys
import threading
from unittest import mock

import certifi
import google.auth
from google.auth import credentials
import pytest
import requests

from ... import _api_client as api_client
from ... import _base_url as base_url
from ... import _replay_api_client as replay_api_client
from ... import Client
from ... import client as client_module
from ... import types

if api_client._get_http_client_backend() == "httpx2":
  import httpx2 as httpx  # pylint: disable=g-import-not-at-top
  _SyncHttpxClient = api_client.SyncHttpx2Client
  _AsyncHttpxClient = api_client.AsyncHttpx2Client
else:
  import httpx  # pylint: disable=g-import-not-at-top
  _SyncHttpxClient = api_client.SyncHttpxClient
  _AsyncHttpxClient = api_client.AsyncHttpxClient

try:
  import aiohttp

  AIOHTTP_NOT_INSTALLED = False
except ImportError:
  AIOHTTP_NOT_INSTALLED = True
  aiohttp = mock.MagicMock()


requires_aiohttp = pytest.mark.skipif(
    AIOHTTP_NOT_INSTALLED, reason="aiohttp is not installed, skipping test."
)


def test_ml_dev_from_gemini_env_only(monkeypatch):
  api_key = "gemini_api_key"
  monkeypatch.setenv("GEMINI_API_KEY", api_key)
  monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

  client = Client()

  assert not client.models._api_client.vertexai
  assert client.models._api_client.api_key == api_key
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_ml_dev_from_gemini_env_with_google_env_empty(monkeypatch):
  api_key = "gemini_api_key"
  monkeypatch.setenv("GEMINI_API_KEY", api_key)
  monkeypatch.setenv("GOOGLE_API_KEY", "")

  client = Client()

  assert not client.models._api_client.vertexai
  assert client.models._api_client.api_key == api_key
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_ml_dev_from_google_env_only(monkeypatch):
  api_key = "google_api_key"
  monkeypatch.setenv("GOOGLE_API_KEY", api_key)
  monkeypatch.delenv("GEMINI_API_KEY", raising=False)

  client = Client()

  assert not client.models._api_client.vertexai
  assert client.models._api_client.api_key == api_key
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_ml_dev_both_env_key_set(monkeypatch, caplog):
  caplog.set_level(logging.DEBUG, logger="google_genai._api_client")
  google_api_key = "google_api_key"
  gemini_api_key = "gemini_api_key"
  monkeypatch.setenv("GOOGLE_API_KEY", google_api_key)
  monkeypatch.setenv("GEMINI_API_KEY", gemini_api_key)

  client = Client()

  assert not client.models._api_client.vertexai
  assert client.models._api_client.api_key == google_api_key
  assert isinstance(client.models._api_client, api_client.BaseApiClient)
  assert (
      "Both GOOGLE_API_KEY and GEMINI_API_KEY are set. Using GOOGLE_API_KEY."
      in caplog.text
  )


def test_api_key_with_new_line(monkeypatch, caplog):
  caplog.set_level(logging.DEBUG, logger="google_genai._api_client")
  api_key = "gemini_api_key\r\n"
  monkeypatch.setenv("GOOGLE_API_KEY", api_key)

  client = Client()

  assert client.models._api_client.api_key == "gemini_api_key"


def test_ml_dev_from_constructor():
  api_key = "google_api_key"

  client = Client(api_key=api_key)

  assert not client.models._api_client.vertexai
  assert client.models._api_client.api_key == api_key


def test_constructor_with_http_options():
  mldev_http_options = {
      "api_version": "v1main",
      "base_url": "https://placeholder-fake-url.com/",
      "headers": {"X-Custom-Header": "custom_value_mldev"},
      "timeout": 10000,
  }
  vertexai_http_options = {
      "api_version": "v1",
      "base_url": (
          "https://{self.location}-aiplatform.googleapis.com/{{api_version}}/"
      ),
      "headers": {"X-Custom-Header": "custom_value_vertexai"},
      "timeout": 11000,
  }

  mldev_client = Client(
      api_key="google_api_key", http_options=mldev_http_options
  )
  assert not mldev_client.models._api_client.vertexai
  assert (
      mldev_client.models._api_client.get_read_only_http_options()["base_url"]
      == "https://placeholder-fake-url.com/"
  )
  assert (
      mldev_client.models._api_client.get_read_only_http_options()[
          "api_version"
      ]
      == "v1main"
  )

  assert (
      mldev_client.models._api_client.get_read_only_http_options()["headers"][
          "X-Custom-Header"
      ]
      == "custom_value_mldev"
  )

  assert (
      mldev_client.models._api_client.get_read_only_http_options()["timeout"]
      == 10000
  )

  vertexai_client = Client(
      vertexai=True,
      project="fake_project_id",
      location="fake-location",
      http_options=vertexai_http_options,
  )
  assert vertexai_client.models._api_client.vertexai
  assert (
      vertexai_client.models._api_client.get_read_only_http_options()[
          "base_url"
      ]
      == "https://{self.location}-aiplatform.googleapis.com/{{api_version}}/"
  )
  assert (
      vertexai_client.models._api_client.get_read_only_http_options()[
          "api_version"
      ]
      == "v1"
  )
  assert (
      vertexai_client.models._api_client.get_read_only_http_options()[
          "headers"
      ]["X-Custom-Header"]
      == "custom_value_vertexai"
  )

  assert (
      vertexai_client.models._api_client.get_read_only_http_options()["timeout"]
      == 11000
  )


def test_constructor_with_invalid_http_options_key():
  mldev_http_options = {
      "invalid_version_key": "v1",
      "base_url": "https://placeholder-fake-url.com/",
      "headers": {"X-Custom-Header": "custom_value"},
  }
  vertexai_http_options = {
      "api_version": "v1",
      "base_url": (
          "https://{self.location}-aiplatform.googleapis.com/{{api_version}}/"
      ),
      "invalid_header_key": {"X-Custom-Header": "custom_value"},
  }

  # Expect value error when HTTPOptions is provided as a dict and contains
  # an invalid key.
  try:
    _ = Client(api_key="google_api_key", http_options=mldev_http_options)
  except Exception as e:
    assert isinstance(e, ValueError)
    assert "invalid_version_key" in str(e)

  # Expect value error when HTTPOptions is provided as a dict and contains
  # an invalid key.
  try:
    _ = Client(
        vertexai=True,
        project="fake_project_id",
        location="fake-location",
        http_options=vertexai_http_options,
    )
  except Exception as e:
    assert isinstance(e, ValueError)
    assert "invalid_header_key" in str(e)


def test_constructor_with_http_options_as_pydantic_type():
  mldev_http_options = types.HttpOptions(
      api_version="v1",
      base_url="https://placeholder-fake-url.com/",
      headers={"X-Custom-Header": "custom_value"},
  )
  vertexai_http_options = types.HttpOptions(
      api_version="v1",
      base_url=(
          "https://{self.location}-aiplatform.googleapis.com/{{api_version}}/"
      ),
      headers={"X-Custom-Header": "custom_value"},
  )

  # Test http_options for mldev client.
  mldev_client = Client(
      api_key="google_api_key", http_options=mldev_http_options
  )
  assert not mldev_client.models._api_client.vertexai
  assert (
      mldev_client.models._api_client.get_read_only_http_options()["base_url"]
      == mldev_http_options.base_url
  )
  assert (
      mldev_client.models._api_client.get_read_only_http_options()[
          "api_version"
      ]
      == mldev_http_options.api_version
  )

  assert (
      mldev_client.models._api_client.get_read_only_http_options()["headers"][
          "X-Custom-Header"
      ]
      == mldev_http_options.headers["X-Custom-Header"]
  )

  # Test http_options for vertexai client.
  vertexai_client = Client(
      vertexai=True,
      project="fake_project_id",
      location="fake-location",
      http_options=vertexai_http_options,
  )
  assert vertexai_client.models._api_client.vertexai
  assert (
      vertexai_client.models._api_client.get_read_only_http_options()[
          "base_url"
      ]
      == vertexai_http_options.base_url
  )
  assert (
      vertexai_client.models._api_client.get_read_only_http_options()[
          "api_version"
      ]
      == vertexai_http_options.api_version
  )
  assert (
      vertexai_client.models._api_client.get_read_only_http_options()[
          "headers"
      ]["X-Custom-Header"]
      == vertexai_http_options.headers["X-Custom-Header"]
  )


def test_vertexai_from_env_1(monkeypatch):
  project_id = "fake_project_id"
  location = "fake-location"
  monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "1")
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", project_id)
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", location)

  client = Client()

  assert client.models._api_client.vertexai
  assert client.models._api_client.project == project_id
  assert client.models._api_client.location == location


def test_vertexai_from_env_true(monkeypatch):
  project_id = "fake_project_id"
  location = "fake-location"
  monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", project_id)
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", location)

  client = Client()

  assert client.models._api_client.vertexai
  assert client.models._api_client.project == project_id
  assert client.models._api_client.location == location


def test_enterprise_constructor_true():
  client = Client(
      enterprise=True, project="fake_project_id", location="fake-location"
  )
  assert client.models._api_client.vertexai


def test_enterprise_constructor_false():
  client = Client(enterprise=False, api_key="fake_api_key")
  assert not client.models._api_client.vertexai


def test_enterprise_constructor_conflict():
  with pytest.raises(
      ValueError,
      match=(
          "enterprise and vertexai flags have conflicting values, please set"
          " enterprise value only."
      ),
  ):
    Client(enterprise=True, vertexai=False)


def test_enterprise_env_true(monkeypatch):
  monkeypatch.setenv("GOOGLE_GENAI_USE_ENTERPRISE", "true")
  client = Client(project="fake_project_id", location="fake-location")
  assert client.models._api_client.vertexai


def test_enterprise_env_false(monkeypatch):
  monkeypatch.setenv("GOOGLE_GENAI_USE_ENTERPRISE", "false")
  client = Client(api_key="fake_api_key")
  assert not client.models._api_client.vertexai


def test_enterprise_env_conflict_warning(monkeypatch):
  monkeypatch.setenv("GOOGLE_GENAI_USE_ENTERPRISE", "true")
  monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "false")

  with pytest.warns(
      UserWarning,
      match=(
          "Warning: Both GOOGLE_GENAI_USE_ENTERPRISE and"
          " GOOGLE_GENAI_USE_VERTEXAI are set with conflicting values. The"
          " value of GOOGLE_GENAI_USE_ENTERPRISE will be used."
      ),
  ):
    # In BaseApiClient, resolving this warning.
    client = Client(project="fake_project_id", location="fake-location")

  assert client.models._api_client.vertexai


def test_enterprise_constructor_precedence(monkeypatch):
  monkeypatch.setenv("GOOGLE_GENAI_USE_ENTERPRISE", "false")
  client = Client(
      enterprise=True, project="fake_project_id", location="fake-location"
  )
  assert client.models._api_client.vertexai


def test_enterprise_precedence_over_vertexai_constructor():
  client = Client(
      enterprise=True,
      vertexai=True,
      project="fake_project_id",
      location="fake-location",
  )
  assert client.models._api_client.vertexai


def test_enterprise_env_precedence_over_vertexai_env(monkeypatch):
  monkeypatch.setenv("GOOGLE_GENAI_USE_ENTERPRISE", "false")
  monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
  client = Client(api_key="fake_api_key")
  assert not client.models._api_client.vertexai


def test_vertexai_from_constructor():
  project_id = "fake_project_id"
  location = "fake-location"

  client = Client(
      vertexai=True,
      project=project_id,
      location=location,
  )

  assert client.models._api_client.vertexai
  assert client.models._api_client.project == project_id
  assert client.models._api_client.location == location
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_invalid_vertexai_constructor_empty(monkeypatch):
  with pytest.raises(ValueError):
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "")
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")

    def mock_auth_default(scopes=None):
      return None, None

    monkeypatch.setattr(google.auth, "default", mock_auth_default)
    Client(vertexai=True)


def test_vertexai_constructor_empty_base_url_override(monkeypatch):
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "")
  monkeypatch.setenv("GOOGLE_API_KEY", "")
  monkeypatch.setenv("GEMINI_API_KEY", "")

  def mock_auth_default(scopes=None):
    return None, None

  monkeypatch.setattr(google.auth, "default", mock_auth_default)
  # Including a base_url override skips the check for having proj/location or
  # api_key set.
  client = Client(
      vertexai=True, http_options={"base_url": "https://override.com/"}
  )
  assert client.models._api_client.location is None


def test_invalid_mldev_constructor_empty(monkeypatch):
  with pytest.raises(ValueError):
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    Client()


def test_invalid_vertexai_constructor1():
  project_id = "fake_project_id"
  location = "fake-location"
  api_key = "fake-api_key"
  try:
    Client(
        vertexai=True,
        project=project_id,
        location=location,
        api_key=api_key,
    )
  except Exception as e:
    assert isinstance(e, ValueError)


def test_invalid_vertexai_constructor2():
  creds = credentials.AnonymousCredentials()
  api_key = "fake-api_key"
  with pytest.raises(ValueError):
    Client(
        vertexai=True,
        credentials=creds,
        api_key=api_key,
    )


def test_vertexai_default_location_to_global(monkeypatch):

  with monkeypatch.context() as m:
    m.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    project_id = "fake_project_id"
    client = Client(vertexai=True, project=project_id)
    assert client.models._api_client.location == "global"


def test_vertexai_default_location_to_global_with_credentials(monkeypatch):
  # Test case 1: When credentials are provided with project but no location
  creds = credentials.AnonymousCredentials()
  project_id = "fake_project_id"

  with monkeypatch.context() as m:
    m.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    m.setenv("GOOGLE_API_KEY", "")
    client = Client(vertexai=True, credentials=creds, project=project_id)
    assert client.models._api_client.location == "global"
    assert client.models._api_client.project == project_id


def test_vertexai_default_location_to_global_with_explicit_project_and_env_apikey(
    monkeypatch,
):
  # Test case 2: When explicit project is provided and env api_key exists
  project_id = "explicit_project_id"
  api_key = "env_api_key"

  with monkeypatch.context() as m:
    m.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    m.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    m.setenv("GOOGLE_API_KEY", api_key)
    client = Client(vertexai=True, project=project_id)
    # Explicit project takes precedence over implicit api_key
    assert client.models._api_client.location == "global"
    assert client.models._api_client.project == project_id
    assert not client.models._api_client.api_key


def test_vertexai_default_location_to_global_with_vertexai_base_url(
    monkeypatch,
):
  # Test case 4: When project and vertex base url are set
  project_id = "env_project_id"

  with monkeypatch.context() as m:
    m.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    m.setenv("GOOGLE_CLOUD_PROJECT", project_id)
    client = Client(
        vertexai=True,
        http_options={"base_url": "https://fake-url.googleapis.com"},
    )
    # Implicit project takes precedence over implicit api_key
    assert client.models._api_client.location == "global"
    assert client.models._api_client.project == project_id


def test_vertexai_default_location_to_global_with_arbitrary_base_url(
    monkeypatch,
):
  # Test case 5: When project and arbitrary base url (proxy) are set
  project_id = "env_project_id"

  with monkeypatch.context() as m:
    m.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    m.setenv("GOOGLE_CLOUD_PROJECT", project_id)
    client = Client(
        vertexai=True,
        http_options={"base_url": "https://fake-url.com"},
    )
    # Implicit project takes precedence over implicit api_key
    assert not client.models._api_client.location
    assert not client.models._api_client.project


def test_vertexai_default_location_to_global_with_env_project_and_env_apikey(
    monkeypatch,
):
  # Test case 3: When env project and env api_key both exist
  project_id = "env_project_id"
  api_key = "env_api_key"

  with monkeypatch.context() as m:
    m.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    m.setenv("GOOGLE_CLOUD_PROJECT", project_id)
    m.setenv("GOOGLE_API_KEY", api_key)
    client = Client(vertexai=True)
    # Implicit project takes precedence over implicit api_key
    assert client.models._api_client.location == "global"
    assert client.models._api_client.project == project_id
    assert not client.models._api_client.api_key


def test_vertexai_no_default_location_when_location_explicitly_set(monkeypatch):
  # Verify that location is NOT defaulted to global when explicitly set
  project_id = "fake_project_id"
  location = "us-central1"

  with monkeypatch.context() as m:
    m.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    client = Client(vertexai=True, project=project_id, location=location)
    assert client.models._api_client.location == location
    assert client.models._api_client.project == project_id


def test_vertexai_location_us_routing(monkeypatch):
  # Verify that location='us' correctly routes to the us.rep endpoint
  project_id = "fake_project_id"
  location = "us"

  with monkeypatch.context() as m:
    m.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    client = Client(vertexai=True, project=project_id, location=location)
    assert client.models._api_client.location == location
    assert client.models._api_client.project == project_id
    assert (
        client.models._api_client.get_read_only_http_options()["base_url"]
        == "https://aiplatform.us.rep.googleapis.com/"
    )


def test_vertexai_location_eu_routing(monkeypatch):
  # Verify that location='eu' correctly routes to the eu.rep endpoint
  project_id = "fake_project_id"
  location = "eu"

  with monkeypatch.context() as m:
    m.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    client = Client(vertexai=True, project=project_id, location=location)
    assert client.models._api_client.location == location
    assert client.models._api_client.project == project_id
    assert (
        client.models._api_client.get_read_only_http_options()["base_url"]
        == "https://aiplatform.eu.rep.googleapis.com/"
    )


def test_vertexai_location_us_routing_base_url_override(monkeypatch):
  # Verify that base_url override takes precedence over location='us' routing
  project_id = "fake_project_id"
  location = "us"

  with monkeypatch.context() as m:
    m.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    client = Client(
        vertexai=True,
        project=project_id,
        location=location,
        http_options={"base_url": "https://my-custom-url.com/"},
    )
    assert client.models._api_client.location == location
    assert client.models._api_client.project == project_id
    assert (
        client.models._api_client.get_read_only_http_options()["base_url"]
        == "https://my-custom-url.com/"
    )


def test_vertexai_no_default_location_when_env_location_set(monkeypatch):
  # Verify that location is NOT defaulted to global when set via environment
  project_id = "fake_project_id"
  location = "us-west1"

  with monkeypatch.context() as m:
    m.setenv("GOOGLE_CLOUD_LOCATION", location)
    m.setenv("GOOGLE_CLOUD_PROJECT", project_id)
    client = Client(vertexai=True)
    assert client.models._api_client.location == location
    assert client.models._api_client.project == project_id


def test_vertexai_no_default_location_with_apikey_only(monkeypatch):
  # Verify that location is NOT set when using API key mode (no project)
  api_key = "vertexai_api_key"

  with monkeypatch.context() as m:
    m.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    m.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    m.setenv("GOOGLE_API_KEY", "")
    client = Client(vertexai=True, api_key=api_key)
    assert not client.models._api_client.location
    assert not client.models._api_client.project
    assert client.models._api_client.api_key == api_key


def test_vertexai_explicit_credentials(monkeypatch):
  creds = credentials.AnonymousCredentials()
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "fake_project_id")
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "fake-location")
  monkeypatch.setenv("GOOGLE_API_KEY", "env_api_key")

  client = Client(vertexai=True, credentials=creds)

  assert client.models._api_client.vertexai
  assert client.models._api_client.project
  assert client.models._api_client.location
  assert not client.models._api_client.api_key
  assert client.models._api_client._credentials is creds
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_vertexai_explicit_arg_precedence1(monkeypatch):
  project_id = "constructor_project_id"
  location = "constructor-location"

  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "env_project_id")
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "env_location")
  monkeypatch.setenv("GOOGLE_API_KEY", "")

  client = Client(
      vertexai=True,
      project=project_id,
      location=location,
  )

  assert client.models._api_client.vertexai
  assert client.models._api_client.project == project_id
  assert client.models._api_client.location == location
  assert not client.models._api_client.api_key
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_vertexai_explicit_arg_precedence2(monkeypatch):
  api_key = "constructor_apikey"

  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "")
  monkeypatch.setenv("GOOGLE_API_KEY", "env_api_key")

  client = Client(
      vertexai=True,
      api_key=api_key,
  )

  assert client.models._api_client.vertexai
  assert not client.models._api_client.project
  assert not client.models._api_client.location
  assert client.models._api_client.api_key == api_key
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_invalid_mldev_constructor():
  project_id = "fake_project_id"
  location = "fake-location"
  api_key = "fake-api_key"
  try:
    Client(
        project=project_id,
        location=location,
        api_key=api_key,
    )
  except Exception as e:
    assert isinstance(e, ValueError)


def test_mldev_explicit_arg_precedence(monkeypatch, caplog):
  caplog.set_level(logging.DEBUG, logger="google_genai._api_client")
  api_key = "constructor_api_key"

  monkeypatch.setenv("GOOGLE_API_KEY", "google_env_api_key")
  monkeypatch.setenv("GEMINI_API_KEY", "gemini_env_api_key")

  client = Client(api_key=api_key)

  assert not client.models._api_client.vertexai
  assert client.models._api_client.api_key == api_key
  assert isinstance(client.models._api_client, api_client.BaseApiClient)
  assert (
      "Both GOOGLE_API_KEY and GEMINI_API_KEY are set. Using GOOGLE_API_KEY."
      not in caplog.text
  )


@pytest.mark.parametrize(
    ("env_vars", "client_kwargs", "expected_api_key", "expected_info_log"),
    [
        pytest.param(
            {"GOOGLE_CLOUD_PROJECT": "", "GOOGLE_CLOUD_LOCATION": ""},
            {"vertexai": True, "api_key": "constructor_api_key"},
            "constructor_api_key",
            None,
            id="explicit_api_key",
        ),
        pytest.param(
            {"GOOGLE_CLOUD_PROJECT": "", "GOOGLE_CLOUD_LOCATION": ""},
            {
                "vertexai": True,
                "project": "fake_project_id",
                "location": "us-central1",
            },
            None,
            (
                "The user provided project/location will take precedence over"
                " the Vertex AI API key from the environment variable."
            ),
            id="explicit_project_location",
        ),
        pytest.param(
            {
                "GOOGLE_CLOUD_PROJECT": "fake_project_id",
                "GOOGLE_CLOUD_LOCATION": "us-central1",
            },
            {
                "vertexai": True,
                "credentials": credentials.AnonymousCredentials(),
            },
            None,
            (
                "The user provided Google Cloud credentials will take"
                " precedence over the API key from the environment variable."
            ),
            id="explicit_credentials",
        ),
        pytest.param(
            {
                "GOOGLE_CLOUD_PROJECT": "fake_project_id",
                "GOOGLE_CLOUD_LOCATION": "us-central1",
            },
            {"vertexai": True},
            None,
            (
                "The project/location from the environment variables will take"
                " precedence over the API key from the environment variables."
            ),
            id="env_project_location",
        ),
    ],
)
def test_vertexai_no_env_api_key_warning(
    monkeypatch,
    caplog,
    env_vars,
    client_kwargs,
    expected_api_key,
    expected_info_log,
):
  """Vertex AI paths that do not use an env API key should not warn."""
  caplog.set_level(logging.DEBUG, logger="google_genai._api_client")

  monkeypatch.setenv("GOOGLE_API_KEY", "google_env_api_key")
  monkeypatch.setenv("GEMINI_API_KEY", "gemini_env_api_key")
  for env_key, env_value in env_vars.items():
    monkeypatch.setenv(env_key, env_value)

  client = Client(**client_kwargs)

  base_client = client.models._api_client  # pylint: disable=protected-access
  assert base_client.vertexai
  assert base_client.api_key == expected_api_key
  if expected_info_log is not None:
    assert expected_info_log in caplog.text
  assert (
      "Both GOOGLE_API_KEY and GEMINI_API_KEY are set. Using GOOGLE_API_KEY."
      not in caplog.text
  )


def test_replay_client_ml_dev_from_env(monkeypatch, use_vertex: bool):
  api_key = "google_api_key"
  monkeypatch.setenv("GOOGLE_API_KEY", api_key)
  monkeypatch.setenv("GOOGLE_GENAI_CLIENT_MODE", "replay")
  api_type = "vertex" if use_vertex else "mldev"
  monkeypatch.setenv("GOOGLE_GENAI_REPLAY_ID", "test_replay_id." + api_type)
  monkeypatch.setenv("GOOGLE_GENAI_REPLAYS_DIRECTORY", "test_replay_data")

  client = Client()

  assert not client.models._api_client.vertexai
  assert client.models._api_client.api_key == api_key
  assert isinstance(
      client.models._api_client, replay_api_client.ReplayApiClient
  )


def test_replay_client_vertexai_from_env(monkeypatch, use_vertex: bool):
  project_id = "fake_project_id"
  location = "fake-location"
  monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "1")
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", project_id)
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", location)
  monkeypatch.setenv("GOOGLE_GENAI_CLIENT_MODE", "replay")
  api_type = "vertex" if use_vertex else "mldev"
  monkeypatch.setenv("GOOGLE_GENAI_REPLAY_ID", "test_replay_id." + api_type)
  monkeypatch.setenv("GOOGLE_GENAI_REPLAYS_DIRECTORY", "test_replay_data")

  client = Client()

  assert client.models._api_client.vertexai
  assert client.models._api_client.project == project_id
  assert client.models._api_client.location == location
  assert isinstance(
      client.models._api_client, replay_api_client.ReplayApiClient
  )


def test_change_client_mode_from_env(monkeypatch, use_vertex: bool):
  api_key = "google_api_key"
  monkeypatch.setenv("GOOGLE_API_KEY", api_key)
  monkeypatch.setenv("GOOGLE_GENAI_CLIENT_MODE", "replay")

  client1 = Client()
  assert isinstance(
      client1.models._api_client, replay_api_client.ReplayApiClient
  )
  monkeypatch.setenv("GOOGLE_GENAI_CLIENT_MODE", "")

  client2 = Client()
  assert isinstance(client2.models._api_client, api_client.BaseApiClient)


def test_vertexai_apikey_from_constructor(monkeypatch):
  # Vertex AI Express mode uses API key on Vertex AI.
  api_key = "vertexai_api_key"

  # Due to proj/location taking precedence, need to clear proj/location env
  # variables.
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "")
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")

  client = Client(api_key=api_key, vertexai=True)

  assert client.models._api_client.vertexai
  assert not client.models._api_client.project
  assert not client.models._api_client.location
  assert client.models._api_client.api_key == api_key
  assert "aiplatform" in client._api_client._http_options.base_url
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_vertexai_apikey_from_env_google_api_key_only(monkeypatch):
  # Vertex AI Express mode uses API key on Vertex AI.
  api_key = "vertexai_api_key"
  monkeypatch.setenv("GOOGLE_API_KEY", api_key)
  monkeypatch.delenv("GEMINI_API_KEY", raising=False)

  # Due to proj/location taking precedence, need to clear proj/location env
  # variables.
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "")
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")

  client = Client(vertexai=True)

  assert client.models._api_client.vertexai
  assert client.models._api_client.api_key == api_key
  assert not client.models._api_client.project
  assert not client.models._api_client.location
  assert "aiplatform" in client._api_client._http_options.base_url
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_vertexai_apikey_from_env_gemini_api_key_only(monkeypatch):
  # Vertex AI Express mode uses API key on Vertex AI.
  api_key = "vertexai_api_key"
  monkeypatch.setenv("GEMINI_API_KEY", api_key)
  monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

  # Due to proj/location taking precedence, need to clear proj/location env
  # variables.
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "")
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")

  client = Client(vertexai=True)

  assert client.models._api_client.vertexai
  assert client.models._api_client.api_key == api_key
  assert not client.models._api_client.project
  assert not client.models._api_client.location
  assert "aiplatform" in client._api_client._http_options.base_url
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_vertexai_apikey_from_env_gemini_api_key_with_google_api_key_empty(
    monkeypatch,
):
  # Vertex AI Express mode uses API key on Vertex AI.
  api_key = "vertexai_api_key"
  monkeypatch.setenv("GEMINI_API_KEY", api_key)
  monkeypatch.setenv("GOOGLE_API_KEY", "")

  # Due to proj/location taking precedence, need to clear proj/location env
  # variables.
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "")
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")

  client = Client(vertexai=True)

  assert client.models._api_client.vertexai
  assert client.models._api_client.api_key == api_key
  assert not client.models._api_client.project
  assert not client.models._api_client.location
  assert "aiplatform" in client._api_client._http_options.base_url
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_vertexai_apikey_from_env_both_api_keys(monkeypatch, caplog):
  caplog.set_level(logging.DEBUG, logger="google_genai._api_client")
  # Vertex AI Express mode uses API key on Vertex AI.
  google_api_key = "google_api_key"
  gemini_api_key = "vertexai_api_key"
  monkeypatch.setenv("GEMINI_API_KEY", gemini_api_key)
  monkeypatch.setenv("GOOGLE_API_KEY", google_api_key)

  # Due to proj/location taking precedence, need to clear proj/location env
  # variables.
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "")
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")

  client = Client(vertexai=True)

  assert client.models._api_client.vertexai
  assert client.models._api_client.api_key == google_api_key
  assert not client.models._api_client.project
  assert not client.models._api_client.location
  assert "aiplatform" in client._api_client._http_options.base_url
  assert isinstance(client.models._api_client, api_client.BaseApiClient)
  assert (
      "Both GOOGLE_API_KEY and GEMINI_API_KEY are set. Using GOOGLE_API_KEY."
      in caplog.text
  )


def test_gemini_project_location_invalid(monkeypatch):
  monkeypatch.setenv("GOOGLE_API_KEY", "test_key")
  with pytest.raises(
      ValueError, match="Gemini API does not support project/location."
  ):
    Client(project="fake_project_id", vertexai=False)


def test_vertexai_apikey_with_project_and_location(monkeypatch):
  api_key = "vertexai_api_key"
  project_id = "fake_project_id"
  location = "us-central1"
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "")
  monkeypatch.setenv("GOOGLE_API_KEY", "")

  client = Client(
      api_key=api_key,
      project=project_id,
      location=location,
      vertexai=True,
  )

  assert client.models._api_client.vertexai
  assert client.models._api_client.api_key == api_key
  assert client.models._api_client.project == project_id
  assert client.models._api_client.location == location
  assert client._api_client._http_options.base_url == (
      "https://us-central1-aiplatform.googleapis.com/"
  )
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_vertexai_apikey_combo1(monkeypatch):
  # Vertex AI Express mode uses API key on Vertex AI.
  api_key = "vertexai_api_key"
  project_id = "fake_project_id"
  location = "fake-location"
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", project_id)
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", location)
  monkeypatch.setenv("GOOGLE_API_KEY", "")

  # Explicit api_key takes precedence over implicit project/location.
  client = Client(vertexai=True, api_key=api_key)

  assert client.models._api_client.vertexai
  assert client.models._api_client.api_key == api_key
  assert not client.models._api_client.project
  assert not client.models._api_client.location
  assert "aiplatform" in client._api_client._http_options.base_url
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_vertexai_apikey_combo2(monkeypatch):
  # Vertex AI Express mode uses API key on Vertex AI.
  api_key = "vertexai_api_key"
  project_id = "fake_project_id"
  location = "fake-location"
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "")
  monkeypatch.setenv("GOOGLE_API_KEY", api_key)

  # Explicit project/location takes precedence over implicit api_key.
  client = Client(vertexai=True, project=project_id, location=location)

  assert client.models._api_client.vertexai
  assert not client.models._api_client.api_key
  assert client.models._api_client.project == project_id
  assert client.models._api_client.location == location
  assert "aiplatform" in client._api_client._http_options.base_url
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_vertexai_apikey_combo3(monkeypatch):
  # Vertex AI Express mode uses API key on Vertex AI.
  project_id = "fake_project_id"
  location = "fake-location"
  api_key = "vertexai_api_key"
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", project_id)
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", location)
  monkeypatch.setenv("GOOGLE_API_KEY", api_key)

  # Implicit project/location takes precedence over implicit api_key.
  client = Client(vertexai=True)

  assert client.models._api_client.vertexai
  assert not client.models._api_client.api_key
  assert client.models._api_client.project == project_id
  assert client.models._api_client.location == location
  assert "aiplatform" in client._api_client._http_options.base_url
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_vertexai_global_endpoint(monkeypatch):
  # Vertex AI uses global endpoint when location is global.
  project_id = "fake_project_id"
  location = "global"
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", project_id)
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", location)

  client = Client(vertexai=True, location=location)

  assert client.models._api_client.vertexai
  assert client.models._api_client.project == project_id
  assert client.models._api_client.location == location
  assert client.models._api_client._http_options.base_url == (
      "https://aiplatform.googleapis.com/"
  )
  assert isinstance(client.models._api_client, api_client.BaseApiClient)


def test_client_logs_to_logger_instance(monkeypatch, caplog):
  caplog.set_level(logging.DEBUG, logger="google_genai._api_client")

  project_id = "fake_project_id"
  location = "fake-location"
  api_key = "vertexai_api_key"
  monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", project_id)
  monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", location)

  _ = Client(vertexai=True, api_key=api_key)

  assert "INFO" in caplog.text
  assert (
      "The user provided Vertex AI API key will take precedence" in caplog.text
  )


def test_client_ssl_context_implicit_initialization():
  client_args, async_client_args = (
      api_client.BaseApiClient._ensure_httpx_ssl_ctx(types.HttpOptions())
  )

  assert client_args["verify"]
  assert isinstance(client_args["verify"], ssl.SSLContext)
  try:
    import aiohttp  # pylint: disable=g-import-not-at-top

    async_client_args = api_client.BaseApiClient._ensure_aiohttp_ssl_ctx(
        types.HttpOptions()
    )
    assert async_client_args["ssl"]
    assert isinstance(async_client_args["ssl"], ssl.SSLContext)
  except ImportError:
    assert async_client_args["verify"]
    assert isinstance(async_client_args["verify"], ssl.SSLContext)


def test_client_ssl_context_explicit_initialization_same_args():
  ctx = ssl.create_default_context(
      cafile=os.environ.get("SSL_CERT_FILE", certifi.where()),
      capath=os.environ.get("SSL_CERT_DIR"),
  )

  options = types.HttpOptions(
      client_args={"verify": ctx}, async_client_args={"verify": ctx}
  )
  client_args, async_client_args = (
      api_client.BaseApiClient._ensure_httpx_ssl_ctx(options)
  )

  assert client_args["verify"] == ctx
  try:
    import aiohttp  # pylint: disable=g-import-not-at-top

    async_client_args = api_client.BaseApiClient._ensure_aiohttp_ssl_ctx(
        options
    )
    assert async_client_args["ssl"]
    assert isinstance(async_client_args["ssl"], ssl.SSLContext)
  except ImportError:
    assert async_client_args["verify"]
    assert isinstance(async_client_args["verify"], ssl.SSLContext)


def test_client_ssl_context_explicit_initialization_separate_args():
  ctx = ssl.create_default_context(
      cafile=os.environ.get("SSL_CERT_FILE", certifi.where()),
      capath=os.environ.get("SSL_CERT_DIR"),
  )

  async_ctx = ssl.create_default_context(
      cafile=os.environ.get("SSL_CERT_FILE", certifi.where()),
      capath=os.environ.get("SSL_CERT_DIR"),
  )

  options = types.HttpOptions(
      client_args={"verify": ctx}, async_client_args={"verify": async_ctx}
  )
  client_args, async_client_args = (
      api_client.BaseApiClient._ensure_httpx_ssl_ctx(options)
  )

  assert client_args["verify"] == ctx
  try:
    import aiohttp  # pylint: disable=g-import-not-at-top

    async_client_args = api_client.BaseApiClient._ensure_aiohttp_ssl_ctx(
        options
    )
    assert async_client_args["ssl"]
    assert isinstance(async_client_args["ssl"], ssl.SSLContext)
  except ImportError:
    assert async_client_args["verify"]
    assert isinstance(async_client_args["verify"], ssl.SSLContext)


def test_client_ssl_context_explicit_initialization_sync_args():
  ctx = ssl.create_default_context(
      cafile=os.environ.get("SSL_CERT_FILE", certifi.where()),
      capath=os.environ.get("SSL_CERT_DIR"),
  )

  options = types.HttpOptions(client_args={"verify": ctx})
  client_args, async_client_args = (
      api_client.BaseApiClient._ensure_httpx_ssl_ctx(options)
  )

  assert client_args["verify"] == ctx
  try:
    import aiohttp  # pylint: disable=g-import-not-at-top

    async_client_args = api_client.BaseApiClient._ensure_aiohttp_ssl_ctx(
        options
    )
    assert async_client_args["ssl"]
    assert isinstance(async_client_args["ssl"], ssl.SSLContext)
  except ImportError:
    assert async_client_args["verify"]
    assert isinstance(async_client_args["verify"], ssl.SSLContext)


def test_client_ssl_context_explicit_initialization_async_args():
  ctx = ssl.create_default_context(
      cafile=os.environ.get("SSL_CERT_FILE", certifi.where()),
      capath=os.environ.get("SSL_CERT_DIR"),
  )

  options = types.HttpOptions(async_client_args={"verify": ctx})
  client_args, async_client_args = (
      api_client.BaseApiClient._ensure_httpx_ssl_ctx(options)
  )

  assert client_args["verify"] == ctx
  try:
    import aiohttp  # pylint: disable=g-import-not-at-top

    async_client_args = api_client.BaseApiClient._ensure_aiohttp_ssl_ctx(
        options
    )
    assert async_client_args["ssl"]
    assert isinstance(async_client_args["ssl"], ssl.SSLContext)
  except ImportError:
    assert async_client_args["verify"]
    assert isinstance(async_client_args["verify"], ssl.SSLContext)


def test_client_initializes_httpx_clients_vertex_and_mldev():
  """Verifies both Vertex and MLDev clients initialize non-null httpx clients with timeout=None."""
  # Keep the async path on httpx even when aiohttp is installed.
  api_client.has_aiohttp = False
  mldev_client = Client(api_key="fake-api-key")
  assert mldev_client._api_client._httpx_client is not None
  assert mldev_client._api_client._async_httpx_client is not None
  assert mldev_client._api_client._httpx_client.timeout == httpx.Timeout(None)
  assert mldev_client._api_client._async_httpx_client.timeout == httpx.Timeout(None)

  vertex_client = Client(
      vertexai=True,
      project="fake-proj",
      location="us-central1",
  )
  assert vertex_client._api_client._httpx_client is not None
  assert vertex_client._api_client._async_httpx_client is not None
  assert vertex_client._api_client._httpx_client.timeout == httpx.Timeout(None)
  assert vertex_client._api_client._async_httpx_client.timeout == httpx.Timeout(None)


def test_client_respects_custom_httpx_client():
  """Verifies that user-provided httpx_client and httpx_async_client are preserved."""
  custom_sync = httpx.Client(timeout=42.0)
  custom_async = httpx.AsyncClient(timeout=84.0)

  client = Client(
      vertexai=True,
      project="fake-proj",
      location="us-central1",
      http_options={
          "httpx_client": custom_sync,
          "httpx_async_client": custom_async,
      },
  )
  assert client._api_client._httpx_client is custom_sync
  assert client._api_client._async_httpx_client is custom_async
  assert client._api_client._httpx_client.timeout == httpx.Timeout(42.0)
  assert client._api_client._async_httpx_client.timeout == httpx.Timeout(84.0)


def test_constructor_with_base_url_from_http_options():
  mldev_http_options = {
      "base_url": "https://placeholder-fake-url.com/",
  }
  vertexai_http_options = {
      "base_url": (
          "https://{self.location}-aiplatform.googleapis.com/{{api_version}}/"
      ),
  }

  mldev_client = Client(
      api_key="google_api_key", http_options=mldev_http_options
  )
  assert not mldev_client.models._api_client.vertexai
  assert (
      mldev_client.models._api_client.get_read_only_http_options()["base_url"]
      == "https://placeholder-fake-url.com/"
  )

  vertexai_client = Client(
      vertexai=True,
      project="fake_project_id",
      location="fake-location",
      http_options=vertexai_http_options,
  )
  assert vertexai_client.models._api_client.vertexai
  assert (
      vertexai_client.models._api_client.get_read_only_http_options()[
          "base_url"
      ]
      == "https://{self.location}-aiplatform.googleapis.com/{{api_version}}/"
  )


def test_constructor_with_base_url_from_set_default_base_urls():
  base_url.set_default_base_urls(
      gemini_url="https://gemini-base-url.com/",
      vertex_url="https://vertex-base-url.com/",
  )
  mldev_client = Client(api_key="google_api_key")
  assert not mldev_client.models._api_client.vertexai
  assert (
      mldev_client.models._api_client.get_read_only_http_options()["base_url"]
      == "https://gemini-base-url.com/"
  )

  vertexai_client = Client(
      vertexai=True,
      project="fake_project_id",
      location="fake-location",
  )
  assert vertexai_client.models._api_client.vertexai
  assert (
      vertexai_client.models._api_client.get_read_only_http_options()[
          "base_url"
      ]
      == "https://vertex-base-url.com/"
  )
  base_url.set_default_base_urls(gemini_url=None, vertex_url=None)


def test_constructor_with_constructor_base_url_overrides_set_default_base_urls():
  mldev_http_options = {
      "base_url": "https://gemini-constructor-base-url.com/",
  }
  vertexai_http_options = {
      "base_url": "https://vertex-constructor-base-url.com/",
  }

  base_url.set_default_base_urls(
      gemini_url="https://gemini-base-url.com/",
      vertex_url="https://vertex-base-url.com/",
  )
  mldev_client = Client(
      api_key="google_api_key", http_options=mldev_http_options
  )
  assert not mldev_client.models._api_client.vertexai
  assert (
      mldev_client.models._api_client.get_read_only_http_options()["base_url"]
      == "https://gemini-constructor-base-url.com/"
  )

  vertexai_client = Client(
      vertexai=True,
      project="fake_project_id",
      location="fake-location",
      http_options=vertexai_http_options,
  )
  assert vertexai_client.models._api_client.vertexai
  assert (
      vertexai_client.models._api_client.get_read_only_http_options()[
          "base_url"
      ]
      == "https://vertex-constructor-base-url.com/"
  )
  base_url.set_default_base_urls(gemini_url=None, vertex_url=None)


def test_constructor_with_constructor_base_url_overrides_environment_variables(
    monkeypatch,
):
  monkeypatch.setenv(
      "GOOGLE_GEMINI_BASE_URL", "https://gemini-env-base-url.com/"
  )
  monkeypatch.setenv(
      "GOOGLE_VERTEX_BASE_URL", "https://vertex-env-base-url.com/"
  )

  mldev_http_options = {
      "base_url": "https://gemini-constructor-base-url.com/",
  }
  vertexai_http_options = {
      "base_url": "https://vertex-constructor-base-url.com/",
  }

  mldev_client = Client(
      api_key="google_api_key", http_options=mldev_http_options
  )
  assert not mldev_client.models._api_client.vertexai
  assert (
      mldev_client.models._api_client.get_read_only_http_options()["base_url"]
      == "https://gemini-constructor-base-url.com/"
  )

  vertexai_client = Client(
      vertexai=True,
      project="fake_project_id",
      location="fake-location",
      http_options=vertexai_http_options,
  )
  assert vertexai_client.models._api_client.vertexai
  assert (
      vertexai_client.models._api_client.get_read_only_http_options()[
          "base_url"
      ]
      == "https://vertex-constructor-base-url.com/"
  )
  base_url.set_default_base_urls(gemini_url=None, vertex_url=None)


def test_constructor_with_base_url_from_set_default_base_urls_overrides_environment_variables(
    monkeypatch,
):
  monkeypatch.setenv(
      "GOOGLE_GEMINI_BASE_URL", "https://gemini-env-base-url.com/"
  )
  monkeypatch.setenv(
      "GOOGLE_VERTEX_BASE_URL", "https://vertex-env-base-url.com/"
  )

  base_url.set_default_base_urls(
      gemini_url="https://gemini-base-url.com/",
      vertex_url="https://vertex-base-url.com/",
  )
  mldev_client = Client(api_key="google_api_key")
  assert not mldev_client.models._api_client.vertexai
  assert (
      mldev_client.models._api_client.get_read_only_http_options()["base_url"]
      == "https://gemini-base-url.com/"
  )

  vertexai_client = Client(
      vertexai=True,
      project="fake_project_id",
      location="fake-location",
  )
  assert vertexai_client.models._api_client.vertexai
  assert (
      vertexai_client.models._api_client.get_read_only_http_options()[
          "base_url"
      ]
      == "https://vertex-base-url.com/"
  )
  base_url.set_default_base_urls(gemini_url=None, vertex_url=None)


def test_constructor_with_base_url_from_environment_variables(monkeypatch):
  monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "https://gemini-base-url.com/")
  monkeypatch.setenv("GOOGLE_VERTEX_BASE_URL", "https://vertex-base-url.com/")

  mldev_client = Client(api_key="google_api_key")
  assert not mldev_client.models._api_client.vertexai
  assert (
      mldev_client.models._api_client.get_read_only_http_options()["base_url"]
      == "https://gemini-base-url.com/"
  )

  vertexai_client = Client(
      vertexai=True,
      project="fake_project_id",
      location="fake-location",
  )
  assert vertexai_client.models._api_client.vertexai
  assert (
      vertexai_client.models._api_client.get_read_only_http_options()[
          "base_url"
      ]
      == "https://vertex-base-url.com/"
  )


def test_async_transport_absence_allows_aiohttp_to_be_used():
  client = Client(
      vertexai=True,
      project="fake_project_id",
      location="fake-location",
  )

  api_client.has_aiohttp = False
  assert not client._api_client._use_aiohttp()

  api_client.has_aiohttp = True
  assert client._api_client._use_aiohttp()


def test_async_async_client_args_without_transport_allows_aiohttp_to_be_used():
  client = Client(
      vertexai=True,
      project="fake_project_id",
      location="fake-location",
      http_options=types.HttpOptions(async_client_args={}),
  )

  api_client.has_aiohttp = False
  assert not client._api_client._use_aiohttp()

  api_client.has_aiohttp = True
  assert client._api_client._use_aiohttp()


def test_async_transport_forces_httpx_regardless_of_aiohttp_availability():

  client = Client(
      vertexai=True,
      project="fake_project_id",
      location="fake-location",
      http_options=types.HttpOptions(
          async_client_args={"transport": httpx.AsyncBaseTransport()}
      ),
  )

  api_client.has_aiohttp = False
  assert not client._api_client._use_aiohttp()

  api_client.has_aiohttp = True
  assert not client._api_client._use_aiohttp()


@pytest.mark.asyncio
async def test_get_async_auth_lock_basic_functionality():
  """Tests that _get_async_auth_lock returns an asyncio.Lock."""
  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )

  lock = await client._api_client._get_async_auth_lock()
  assert isinstance(lock, asyncio.Lock)
  loop = asyncio.get_running_loop()
  assert client._api_client._async_auth_locks[loop] is lock


@pytest.mark.asyncio
async def test_get_async_auth_lock_returns_same_instance():
  """Tests that multiple calls return the same lock instance."""
  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )
  lock1 = await client._api_client._get_async_auth_lock()
  lock2 = await client._api_client._get_async_auth_lock()
  lock3 = await client._api_client._get_async_auth_lock()
  assert lock1 is lock2
  assert lock2 is lock3
  assert isinstance(lock1, asyncio.Lock)


def test_threaded_generate_content_locking(monkeypatch):
  """Tests that synchronous API calls are thread-safe."""
  monkeypatch.delenv("GOOGLE_GENAI_CLIENT_MODE", raising=False)
  # Mock credentials
  mock_creds = mock.Mock(spec=credentials.Credentials)
  mock_creds.token = "initial-token"
  mock_creds.expired = False
  mock_creds.quota_project_id = None

  # Mock google.auth.default
  mock_auth_default = mock.Mock(return_value=(mock_creds, "test-project"))
  monkeypatch.setattr(google.auth, "default", mock_auth_default)

  # Mock Credentials.refresh
  def refresh_side_effect(request):
    mock_creds.token = "refreshed-token"
    mock_creds.expired = False

  mock_refresh = mock.Mock(side_effect=refresh_side_effect)
  mock_creds.refresh = mock_refresh

  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )
  # Mock the actual request to avoid network calls
  if client._api_client._use_google_auth_sync():
    # Cloud environment enables mTLS and uses requests.Response
    mock_http_response = requests.Response()
    mock_http_response.status_code = 200
    mock_http_response.headers = {}
    mock_http_response._content = (
        b'{"candidates": [{"content": {"parts": [{"text": "response"}]}}]}'
    )
    mock_request = mock.Mock(return_value=mock_http_response)
    monkeypatch.setattr(
        google.auth.transport.requests.AuthorizedSession,
        "request",
        mock_request,
    )
  else:
    # Non-cloud environment w/o certificates uses httpx.Response
    mock_httpx_response = httpx.Response(
        status_code=200,
        headers={},
        text='{"candidates": [{"content": {"parts": [{"text": "response"}]}}]}',
    )
    mock_request = mock.Mock(return_value=mock_httpx_response)
    monkeypatch.setattr(_SyncHttpxClient, "send", mock_request)

  # Reset credentials to test initialization to ensure the sync lock is tested.
  client._api_client._credentials = None

  # 1. Test initial credential loading in multiple threads
  with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
    futures = [
        executor.submit(
            client.models.generate_content, model="gemini-pro", contents=str(i)
        )
        for i in range(10)
    ]
    for future in concurrent.futures.as_completed(futures):
      assert future.result().text == "response"

  mock_auth_default.assert_called_once()
  mock_refresh.assert_not_called()
  assert len(mock_request.call_args_list) == 10

  # 2. Test credential refreshing in multiple threads
  mock_creds.expired = True
  with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
    futures = [
        executor.submit(
            client.models.generate_content, model="gemini-pro", contents=str(i)
        )
        for i in range(10)
    ]
    for future in concurrent.futures.as_completed(futures):
      assert future.result().text == "response"

  mock_auth_default.assert_called_once()
  mock_refresh.assert_called_once()
  assert len(mock_request.call_args_list) == 20


@pytest.mark.asyncio
async def test_async_access_token_locking(monkeypatch):
  """Tests that _async_access_token uses locks to prevent race conditions."""
  # Mock credentials
  mock_creds = mock.Mock(spec=credentials.Credentials)
  mock_creds.token = "initial-token"
  mock_creds.expired = False
  mock_creds.quota_project_id = None

  # Mock google.auth.default
  mock_auth_default = mock.Mock(return_value=(mock_creds, "test-project"))
  monkeypatch.setattr(google.auth, "default", mock_auth_default)

  # Mock Credentials.refresh
  def refresh_side_effect(request):
    mock_creds.token = "refreshed-token"
    mock_creds.expired = False

  mock_refresh = mock.Mock(side_effect=refresh_side_effect)
  mock_creds.refresh = mock_refresh

  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )
  # Reset credentials to test initialization to ensure the async lock is tested.
  client._api_client._credentials = None

  # 1. Test initial credential loading
  # Running them concurrently should result in only one call to load_auth.
  tokens = await asyncio.gather(
      client._api_client._async_access_token(),
      client._api_client._async_access_token(),
      client._api_client._async_access_token(),
  )

  assert tokens == ["initial-token", "initial-token", "initial-token"]
  mock_auth_default.assert_called_once()
  mock_refresh.assert_not_called()

  # 2. Test credential refreshing
  # Now the token is "expired", so the next call should refresh it.
  mock_creds.expired = True

  # Running them concurrently should result in only one call to refresh.
  tokens = await asyncio.gather(
      client._api_client._async_access_token(),
      client._api_client._async_access_token(),
      client._api_client._async_access_token(),
  )

  assert tokens == ["refreshed-token", "refreshed-token", "refreshed-token"]
  # google.auth.default should still have been called only once in total.
  mock_auth_default.assert_called_once()
  mock_refresh.assert_called_once()


@pytest.mark.asyncio
async def test_get_async_auth_lock_concurrent_access():
  """Tests that concurrent access to _get_async_auth_lock is thread-safe."""
  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )

  # Run multiple concurrent calls
  async def get_lock_task(task_id: int):
    lock = await client._api_client._get_async_auth_lock()
    return task_id, id(lock)

  tasks = [get_lock_task(i) for i in range(20)]
  results = await asyncio.gather(*tasks)

  # All tasks should get the same lock instance
  lock_ids = [result[1] for result in results]
  assert all(
      lock_id == lock_ids[0] for lock_id in lock_ids
  ), "All tasks should get the same lock instance"

  # All tasks should complete
  task_ids = [result[0] for result in results]
  assert sorted(task_ids) == list(range(20)), "All tasks should complete"


@pytest.mark.asyncio
async def test_get_async_auth_lock_doesnt_block_other_operations():
  """Tests that _get_async_auth_lock doesn't interfere with other async operations."""
  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )

  # Track completion of other async operations
  completed_operations = []

  async def mock_async_operation(op_id: int):
    await asyncio.sleep(0.01)  # Small delay to simulate async work
    completed_operations.append(op_id)
    return f"operation_{op_id}"

  # Start auth lock requests and other operations simultaneously
  start_time = asyncio.get_event_loop().time()

  auth_tasks = [client._api_client._get_async_auth_lock() for _ in range(10)]
  work_tasks = [mock_async_operation(i) for i in range(15)]

  auth_results, work_results = await asyncio.gather(
      asyncio.gather(*auth_tasks), asyncio.gather(*work_tasks)
  )

  end_time = asyncio.get_event_loop().time()
  total_time = end_time - start_time

  # Verify all operations completed
  assert len(auth_results) == 10, "All auth lock requests should complete"
  assert len(work_results) == 15, "All work tasks should complete"
  assert len(completed_operations) == 15, "All async operations should complete"

  # All auth requests should return the same lock
  lock_ids = [id(lock) for lock in auth_results]
  assert all(lock_id == lock_ids[0] for lock_id in lock_ids)

  # Should complete quickly since operations run concurrently
  assert total_time < 0.1, (
      f"Operations took too long ({total_time:.3f}s), suggesting blocking"
      " occurred"
  )


@pytest.mark.asyncio
async def test_get_async_auth_lock_creation_lock_lifecycle():
  """Tests the creation lock lifecycle and cleanup."""
  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )

  # Initially, dict should be empty, sync lock should exist
  assert not client._api_client._async_auth_locks
  assert client._api_client._sync_auth_lock is not None
  assert isinstance(client._api_client._sync_auth_lock, type(threading.Lock()))

  # After first call, lock should exist in dict for current loop
  lock1 = await client._api_client._get_async_auth_lock()
  loop = asyncio.get_running_loop()
  assert loop in client._api_client._async_auth_locks
  assert client._api_client._async_auth_locks[loop] is lock1
  assert isinstance(lock1, asyncio.Lock)

  # Sync lock should remain the same
  sync_lock = client._api_client._sync_auth_lock
  assert sync_lock is not lock1

  # Subsequent calls should reuse the lock
  lock2 = await client._api_client._get_async_auth_lock()
  assert lock2 is lock1
  assert client._api_client._async_auth_locks[loop] is lock1
  assert client._api_client._sync_auth_lock is sync_lock


@pytest.mark.asyncio
async def test_get_async_auth_lock_under_load():
  """Tests _get_async_auth_lock under heavy concurrent load."""
  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )

  num_concurrent_calls = 100

  async def get_lock_with_timing(call_id: int):
    start = asyncio.get_event_loop().time()
    lock = await client._api_client._get_async_auth_lock()
    end = asyncio.get_event_loop().time()
    return call_id, id(lock), end - start

  # Run many concurrent calls
  start_time = asyncio.get_event_loop().time()
  tasks = [get_lock_with_timing(i) for i in range(num_concurrent_calls)]
  results = await asyncio.gather(*tasks)
  total_time = asyncio.get_event_loop().time() - start_time

  # Verify all calls succeeded and got the same lock
  call_ids = [r[0] for r in results]
  lock_ids = [r[1] for r in results]
  call_times = [r[2] for r in results]

  assert len(results) == num_concurrent_calls
  assert sorted(call_ids) == list(range(num_concurrent_calls))
  assert all(
      lock_id == lock_ids[0] for lock_id in lock_ids
  ), "All calls should get same lock"

  # Performance checks
  max_call_time = max(call_times)
  assert total_time < 1.0, f"Total time ({total_time:.3f}s) suggests blocking"
  assert (
      max_call_time < 0.1
  ), f"Max individual call time ({max_call_time:.3f}s) too high"


@pytest.mark.asyncio
async def test_get_async_auth_lock_interleaved_with_auth_operations():
  """Tests _get_async_auth_lock working correctly with actual auth operations."""
  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )

  # Mock credentials for this test
  mock_creds = mock.Mock(spec=credentials.Credentials)
  mock_creds.token = "test-token"
  mock_creds.expired = False
  mock_creds.quota_project_id = None
  client._api_client._credentials = mock_creds

  # Mix lock requests with simulated auth operations
  async def auth_operation(op_id: int):
    # This simulates what _async_access_token does
    lock = await client._api_client._get_async_auth_lock()
    async with lock:
      await asyncio.sleep(0.001)  # Simulate auth work
      return f"auth_op_{op_id}"

  async def lock_request(req_id: int):
    lock = await client._api_client._get_async_auth_lock()
    return req_id, id(lock)

  # Interleave different types of operations
  auth_tasks = [auth_operation(i) for i in range(10)]
  lock_tasks = [lock_request(i) for i in range(10)]

  auth_results, lock_results = await asyncio.gather(
      asyncio.gather(*auth_tasks), asyncio.gather(*lock_tasks)
  )

  # Verify all operations completed
  assert len(auth_results) == 10
  assert len(lock_results) == 10

  # All lock requests should return the same lock ID
  lock_ids = [result[1] for result in lock_results]
  assert all(lock_id == lock_ids[0] for lock_id in lock_ids)

  # Auth operations should complete successfully
  assert all(result.startswith("auth_op_") for result in auth_results)


@pytest.mark.asyncio
async def test_get_async_auth_lock_with_event_loop_switch():
  """Tests that _get_async_auth_lock works correctly with event loop context."""

  async def create_client_and_get_lock():
    client = Client(
        vertexai=True, project="fake_project_id", location="fake-location"
    )
    lock = await client._api_client._get_async_auth_lock()
    return client, lock

  # Create client and get lock in current event loop
  client, lock1 = await create_client_and_get_lock()

  # Get lock again in same event loop
  lock2 = await client._api_client._get_async_auth_lock()

  assert lock1 is lock2
  assert isinstance(lock1, asyncio.Lock)

  # Verify the locks work correctly
  async def test_lock_functionality():
    async with lock1:
      await asyncio.sleep(0.001)
      return "success"

  result = await test_lock_functionality()
  assert result == "success"


@pytest.mark.asyncio
async def test_get_async_auth_lock_double_checked_locking():
  """Tests the double-checked locking pattern implementation."""
  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )

  original_lock_init = asyncio.Lock.__init__
  lock_creation_count = [0]

  def counting_lock_init(self):
    lock_creation_count[0] += 1
    return original_lock_init(self)

  # Patch asyncio.Lock to count creations
  asyncio.Lock.__init__ = counting_lock_init

  try:
    # Run many concurrent requests
    tasks = [client._api_client._get_async_auth_lock() for _ in range(50)]
    locks = await asyncio.gather(*tasks)

    # All should be the same instance
    assert all(lock is locks[0] for lock in locks)

    # Should only create 2 locks: creation_lock + auth_lock
    # (Could be slightly more due to asyncio internals, but should be minimal)
    assert (
        lock_creation_count[0] <= 5
    ), f"Created {lock_creation_count[0]} locks, expected ~2"

  finally:
    asyncio.Lock.__init__ = original_lock_init


@pytest.mark.asyncio
async def test_get_async_auth_lock_memory_efficiency():
  """Tests that _get_async_auth_lock doesn't leak memory under repeated use."""
  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )
  initial_lock = await client._api_client._get_async_auth_lock()
  initial_sync_lock = client._api_client._sync_auth_lock

  # Run many operations
  for _ in range(100):
    lock = await client._api_client._get_async_auth_lock()
    assert lock is initial_lock
    assert client._api_client._sync_auth_lock is initial_sync_lock
    assert len(client._api_client._async_auth_locks) == 1

  # Verify no new objects were created
  final_lock = await client._api_client._get_async_auth_lock()
  final_sync_lock = client._api_client._sync_auth_lock

  assert final_lock is initial_lock
  assert final_sync_lock is initial_sync_lock
  assert len(client._api_client._async_auth_locks) == 1


@requires_aiohttp
@pytest.mark.asyncio
async def test_get_aiohttp_session():
  """Tests that _get_async_auth_lock works correctly with aiohttp session lock."""

  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )
  api_client.has_aiohttp = True
  initial_session = await client._api_client._get_aiohttp_session()
  assert initial_session is not None
  session = await client._api_client._get_aiohttp_session()
  assert session is initial_session


@requires_aiohttp
@pytest.mark.asyncio
async def test_async_mtls_uses_refreshable_credentials(monkeypatch):
  """Tests that _RefreshableAsyncCredentials is used in async mTLS path."""
  from google.genai import _api_client

  # Mock AsyncAuthorizedSession and google.auth.aio modules
  mock_session = mock.MagicMock()
  mock_auth_aio = mock.MagicMock()
  monkeypatch.setitem(sys.modules, "google.auth.aio", mock_auth_aio)
  monkeypatch.setitem(
      sys.modules, "google.auth.aio.credentials", mock_auth_aio.credentials
  )
  monkeypatch.setitem(
      sys.modules, "google.auth.aio.transport", mock_auth_aio.transport
  )
  monkeypatch.setitem(
      sys.modules,
      "google.auth.aio.transport.sessions",
      mock_auth_aio.transport.sessions,
  )
  mock_auth_aio.transport.sessions.AsyncAuthorizedSession = mock_session
  mock_auth_aio.credentials.Credentials = mock.MagicMock

  # Mock credentials
  mock_creds = mock.MagicMock()
  mock_creds.expired = False
  mock_creds.token = "initial_token"
  monkeypatch.setattr(
      google.auth, "default", lambda scopes=None: (mock_creds, "fake-project")
  )

  client = Client(vertexai=True, project="fake-project")
  client._api_client._credentials = mock_creds

  # Ensure _use_google_auth_async returns True
  with mock.patch.object(
      client._api_client, "_use_google_auth_async", return_value=True
  ):
    # Trigger session creation
    await client._api_client._get_aiohttp_session()

    # Verify AsyncAuthorizedSession was called with _RefreshableAsyncCredentials
    assert mock_session.call_count == 1
    passed_creds = mock_session.call_args[0][0]
    assert type(passed_creds).__name__ == "_RefreshableAsyncCredentials"

    # Verify valid property
    assert passed_creds.valid == True
    mock_creds.expired = True
    assert passed_creds.valid == False


@requires_aiohttp
@pytest.mark.asyncio
async def test_refreshable_async_credentials_refresh_forces_refresh_when_unexpired(
    monkeypatch,
):
  """Tests that refresh() calls refresh_auth even when credentials are unexpired."""
  mock_session = mock.MagicMock()
  mock_auth_aio = mock.MagicMock()
  monkeypatch.setitem(sys.modules, "google.auth.aio", mock_auth_aio)
  monkeypatch.setitem(
      sys.modules, "google.auth.aio.credentials", mock_auth_aio.credentials
  )
  monkeypatch.setitem(
      sys.modules, "google.auth.aio.transport", mock_auth_aio.transport
  )
  monkeypatch.setitem(
      sys.modules,
      "google.auth.aio.transport.sessions",
      mock_auth_aio.transport.sessions,
  )
  mock_auth_aio.transport.sessions.AsyncAuthorizedSession = mock_session
  mock_auth_aio.credentials.Credentials = object

  mock_creds = mock.MagicMock()
  mock_creds.expired = False
  mock_creds.token = "initial-token"
  mock_creds.quota_project_id = None

  def _do_refresh(unused_request):
    mock_creds.token = "refreshed-token"

  mock_creds.refresh.side_effect = _do_refresh

  client = Client(
      vertexai=True, project="fake-project", credentials=mock_creds
  )

  with mock.patch.object(
      client._api_client, "_use_google_auth_async", return_value=True
  ):
    await client._api_client._get_aiohttp_session()

  passed_creds = mock_session.call_args[0][0]
  await passed_creds.refresh(mock.MagicMock())

  assert mock_creds.refresh.call_count == 1
  assert mock_creds.token == "refreshed-token"


@requires_aiohttp
@pytest.mark.asyncio
async def test_refreshable_async_credentials_refresh_loads_credentials_when_none(
    monkeypatch,
):
  """Tests that refresh() loads credentials via load_auth when unset."""
  mock_session = mock.MagicMock()
  mock_auth_aio = mock.MagicMock()
  monkeypatch.setitem(sys.modules, "google.auth.aio", mock_auth_aio)
  monkeypatch.setitem(
      sys.modules, "google.auth.aio.credentials", mock_auth_aio.credentials
  )
  monkeypatch.setitem(
      sys.modules, "google.auth.aio.transport", mock_auth_aio.transport
  )
  monkeypatch.setitem(
      sys.modules,
      "google.auth.aio.transport.sessions",
      mock_auth_aio.transport.sessions,
  )
  mock_auth_aio.transport.sessions.AsyncAuthorizedSession = mock_session
  mock_auth_aio.credentials.Credentials = object

  mock_creds = mock.MagicMock()
  mock_creds.expired = False
  mock_creds.token = "loaded-token"
  mock_creds.quota_project_id = None
  monkeypatch.setattr(
      google.auth, "default", lambda scopes=None: (mock_creds, "loaded-project")
  )

  client = Client(vertexai=True, project="fake-project")
  client._api_client._credentials = None
  client._api_client.project = None

  with mock.patch.object(
      client._api_client, "_use_google_auth_async", return_value=True
  ):
    await client._api_client._get_aiohttp_session()

  passed_creds = mock_session.call_args[0][0]
  await passed_creds.refresh(mock.MagicMock())

  assert client._api_client._credentials is mock_creds
  assert client._api_client.project == "loaded-project"
  assert mock_creds.refresh.call_count == 1


@requires_aiohttp
@pytest.mark.asyncio
async def test_async_authorized_session_401_invokes_refresh_and_retries():
  """Tests that AsyncAuthorizedSession 401 recovery refreshes and retries."""
  sessions_mod = pytest.importorskip("google.auth.aio.transport.sessions")
  async_authorized_session_cls = sessions_mod.AsyncAuthorizedSession

  mock_creds = mock.MagicMock()
  mock_creds.expired = False
  mock_creds.token = "initial-token"
  mock_creds.quota_project_id = None

  def _do_refresh(unused_request):
    mock_creds.token = "refreshed-token"

  mock_creds.refresh.side_effect = _do_refresh

  client = Client(
      vertexai=True, project="fake-project", credentials=mock_creds
  )

  with mock.patch.object(
      client._api_client, "_use_google_auth_async", return_value=True
  ):
    session = await client._api_client._get_aiohttp_session()

  assert isinstance(session, async_authorized_session_cls)
  orig_auth_request = session._auth_request
  resp_401 = mock.MagicMock(
      status_code=401, headers={}, close=mock.AsyncMock()
  )
  resp_200 = mock.MagicMock(
      status_code=200, headers={}, close=mock.AsyncMock()
  )
  mock_auth_request = mock.AsyncMock(side_effect=[resp_401, resp_200])
  session._auth_request = mock_auth_request

  try:
    if not hasattr(session, "_refresh_counter"):
      pytest.skip("google-auth < 2.59 lacks AsyncAuthorizedSession 401 refresh")
    response = await session.request(
        "POST", "https://us-central1-aiplatform.googleapis.com/v1/models"
    )
    assert response.status_code == 200
    assert mock_auth_request.call_count == 2
    assert mock_creds.refresh.call_count == 1
    assert (
        mock_auth_request.call_args_list[0].args[3]["Authorization"]
        == "Bearer initial-token"
    )
    assert (
        mock_auth_request.call_args_list[1].args[3]["Authorization"]
        == "Bearer refreshed-token"
    )
  finally:
    if hasattr(orig_auth_request, "close"):
      res = orig_auth_request.close()
      if inspect.isawaitable(res):
        await res
    await session.close()


def _run_on_fresh_loops(coro_fn, count):
  """Runs coro_fn() count times, each on its own thread and its own loop.

  This is the shape ADK's sync `Runner.run()` gives Agent Engine: every request
  gets a new thread and a new `asyncio.run()` loop that is closed on the way
  out, while the genai client itself is a long-lived singleton.

  Args:
    coro_fn: Zero-argument callable returning the coroutine to run.
    count: How many loops to run it on, one after another.
  """
  for _ in range(count):
    thread = threading.Thread(target=lambda: asyncio.run(coro_fn()))
    thread.start()
    thread.join()


@requires_aiohttp
def test_aiohttp_sessions_not_retained_for_closed_event_loops():
  """Sessions belonging to finished loops must not accumulate. b/496663148."""
  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )
  api_client.has_aiohttp = True
  base_client = client._api_client

  _run_on_fresh_loops(base_client._get_aiohttp_session, 10)

  # Reaping happens on access, so the newest loop's entry survives until the
  # next call. What matters is that the cache stays bounded by the number of
  # live loops rather than growing once per request served.
  assert len(base_client._aiohttp_sessions) <= 1


def test_async_auth_locks_not_retained_for_closed_event_loops():
  """Auth locks belonging to finished loops must not accumulate. b/496663148."""
  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )
  base_client = client._api_client

  _run_on_fresh_loops(base_client._get_async_auth_lock, 10)

  assert len(base_client._async_auth_locks) <= 1


@requires_aiohttp
def test_aiohttp_session_kept_per_live_event_loop():
  """Each live loop keeps its own session; reaping must not steal it.

  Reusing one loop's session on another is what raised `RuntimeError: ... got
  Future ... attached to a different loop` in b/496663148.
  """
  client = Client(
      vertexai=True, project="fake_project_id", location="fake-location"
  )
  api_client.has_aiohttp = True
  base_client = client._api_client
  sessions = []
  barrier = threading.Barrier(3)

  def hold_loop_open():
    async def run():
      session = await base_client._get_aiohttp_session()
      sessions.append(session)
      # Keep this loop alive until every thread has its own session.
      await asyncio.get_running_loop().run_in_executor(None, barrier.wait)
      assert await base_client._get_aiohttp_session() is session

    asyncio.run(run())

  threads = [threading.Thread(target=hold_loop_open) for _ in range(3)]
  for thread in threads:
    thread.start()
  for thread in threads:
    thread.join()

  assert len({id(session) for session in sessions}) == 3


@pytest.mark.parametrize(
    "url, expected",
    [
        (
            "https://us-central1-aiplatform.googleapis.com/v1/models",
            "https://us-central1-aiplatform.mtls.googleapis.com/v1/models",
        ),
        (
            "https://secretmanager.us-central1.rep.googleapis.com/v1/secrets",
            "https://secretmanager.us-central1.rep.mtls.googleapis.com/v1/secrets",
        ),
        (
            "https://aiplatform.us.rep.googleapis.com/v1/models",
            "https://aiplatform.us.rep.googleapis.com/v1/models",
        ),
        (
            "https://aiplatform.eu.rep.googleapis.com/v1/models",
            "https://aiplatform.eu.rep.googleapis.com/v1/models",
        ),
        (
            "https://aiplatform.us.rep.sandbox.googleapis.com/v1/models",
            "https://aiplatform.us.rep.sandbox.googleapis.com/v1/models",
        ),
        (
            "https://aiplatform.eu.rep.sandbox.googleapis.com/v1/models",
            "https://aiplatform.eu.rep.sandbox.googleapis.com/v1/models",
        ),
        (
            "wss://aiplatform.googleapis.com/ws",
            "wss://aiplatform.mtls.googleapis.com/ws",
        ),
        (
            "https://foo.sandbox.googleapis.com/v1",
            "https://foo.mtls.sandbox.googleapis.com/v1",
        ),
        (
            "https://aiplatform.mtls.googleapis.com/v1",
            "https://aiplatform.mtls.googleapis.com/v1",
        ),
        (
            "https://foo.mtls.sandbox.googleapis.com/v1",
            "https://foo.mtls.sandbox.googleapis.com/v1",
        ),
        (
            "https://example.com/sandbox/googleapis.com",
            "https://example.com/sandbox/googleapis.com",
        ),
    ],
)
def test_to_mtls_url(url, expected):
  assert api_client.to_mtls_url(url) == expected


@pytest.fixture
def mock_client_cert(monkeypatch):
  """Simulates an environment with a default client certificate configured."""
  from google.auth.transport import mtls

  monkeypatch.delenv("GOOGLE_API_USE_MTLS_ENDPOINT", raising=False)
  monkeypatch.setattr(
      mtls, "should_use_client_cert", lambda: True, raising=False
  )
  monkeypatch.setattr(mtls, "has_default_client_cert_source", lambda: True)
  monkeypatch.setattr(
      mtls, "get_default_ssl_context", lambda: ssl.create_default_context()
  )
  monkeypatch.setattr(
      api_client.BaseApiClient, "_access_token", lambda self: "token"
  )

  async def _async_access_token(self):
    return "token"

  monkeypatch.setattr(
      api_client.BaseApiClient, "_async_access_token", _async_access_token
  )


def _mtls_test_client(**http_options):
  return Client(
      vertexai=True,
      project="fake-project",
      location="us-central1",
      http_options=http_options,
  )


def test_sync_httpx_uses_mtls_endpoint_with_client_cert(mock_client_cert):
  # Custom client_args without an SSL context keep the SDK's SSL context, but
  # route requests through httpx rather than AuthorizedSession.
  client = _mtls_test_client(client_args={"follow_redirects": True})
  assert not client._api_client._use_google_auth_sync()
  mock_send = mock.Mock(return_value=httpx.Response(200, text="{}"))

  with mock.patch.object(_SyncHttpxClient, "send", mock_send):
    client._api_client.request("post", "models/gemini:generateContent", {})

  assert mock_send.call_args[0][0].url.host == (
      "us-central1-aiplatform.mtls.googleapis.com"
  )


@pytest.mark.asyncio
async def test_async_httpx_uses_mtls_endpoint_with_client_cert(
    mock_client_cert,
):
  api_client.has_aiohttp = False
  client = _mtls_test_client()
  mock_request = mock.AsyncMock(return_value=httpx.Response(200, text="{}"))

  with mock.patch.object(_AsyncHttpxClient, "request", mock_request):
    await client._api_client.async_request(
        "post", "models/gemini:generateContent", {}
    )

  assert mock_request.call_args.kwargs["url"].startswith(
      "https://us-central1-aiplatform.mtls.googleapis.com/"
  )


@pytest.mark.asyncio
async def test_async_httpx_download_uses_mtls_endpoint_with_client_cert(
    mock_client_cert,
):
  api_client.has_aiohttp = False
  client = _mtls_test_client()
  mock_request = mock.AsyncMock(return_value=httpx.Response(200, content=b""))

  with mock.patch.object(_AsyncHttpxClient, "request", mock_request):
    await client._api_client.async_download_file("files/abc:download")

  assert mock_request.call_args.kwargs["url"].startswith(
      "https://us-central1-aiplatform.mtls.googleapis.com/"
  )


def test_websocket_uses_mtls_endpoint_with_client_cert(mock_client_cert):
  client = _mtls_test_client()
  assert client._api_client._websocket_base_url() == (
      "wss://us-central1-aiplatform.mtls.googleapis.com/"
  )


def test_mtls_endpoint_not_used_without_client_cert(monkeypatch):
  from google.auth.transport import mtls

  monkeypatch.delenv("GOOGLE_API_USE_MTLS_ENDPOINT", raising=False)
  monkeypatch.setattr(
      mtls, "should_use_client_cert", lambda: False, raising=False
  )
  client = _mtls_test_client()
  assert client._api_client._websocket_base_url() == (
      "wss://us-central1-aiplatform.googleapis.com/"
  )
  assert (
      client._api_client._httpx_url(
          "https://us-central1-aiplatform.googleapis.com/v1", is_async=True
      )
      == "https://us-central1-aiplatform.googleapis.com/v1"
  )


def test_mtls_endpoint_not_used_with_custom_transport(mock_client_cert):
  client = _mtls_test_client(
      httpx_async_client=httpx.AsyncClient(),
      async_client_args={"ssl": ssl.create_default_context()},
  )
  url = "https://us-central1-aiplatform.googleapis.com/v1"
  assert client._api_client._httpx_url(url, is_async=True) == url
  assert not client._api_client._aiohttp_use_mtls_endpoint
  assert client._api_client._websocket_base_url() == (
      "wss://us-central1-aiplatform.googleapis.com/"
  )


@pytest.mark.parametrize(
    "use_mtls_endpoint, expected_host",
    [
        ("always", "us-central1-aiplatform.mtls.googleapis.com"),
        ("never", "us-central1-aiplatform.googleapis.com"),
    ],
)
def test_mtls_endpoint_env_override(
    mock_client_cert, monkeypatch, use_mtls_endpoint, expected_host
):
  monkeypatch.setenv("GOOGLE_API_USE_MTLS_ENDPOINT", use_mtls_endpoint)
  client = _mtls_test_client(httpx_async_client=httpx.AsyncClient())
  assert (
      client._api_client._httpx_url(
          "https://us-central1-aiplatform.googleapis.com/v1", is_async=True
      )
      == f"https://{expected_host}/v1"
  )


def test_mtls_endpoint_not_used_for_gemini_api(mock_client_cert):
  client = Client(api_key="test-api-key")
  assert client._api_client._websocket_base_url() == (
      "wss://generativelanguage.googleapis.com/"
  )


@pytest.mark.parametrize(
    "get_default_ssl_context",
    [
        lambda: None,
        mock.Mock(side_effect=ValueError("malformed client certificate")),
    ],
)
def test_mtls_endpoint_not_used_when_client_cert_fails_to_load(
    mock_client_cert, monkeypatch, get_default_ssl_context
):
  from google.auth.transport import mtls

  # The SDK falls back to a one-way SSL context, so the transports must not
  # switch to the mTLS endpoint.
  monkeypatch.setattr(mtls, "get_default_ssl_context", get_default_ssl_context)
  client = _mtls_test_client()
  url = "https://us-central1-aiplatform.googleapis.com/v1"
  assert client._api_client._httpx_url(url, is_async=False) == url
  assert client._api_client._httpx_url(url, is_async=True) == url
  assert client._api_client._websocket_base_url() == (
      "wss://us-central1-aiplatform.googleapis.com/"
  )


@pytest.mark.parametrize(
    "client_args, async_client_args, sync_mtls, async_mtls",
    [
        # client_args without `verify` gets the SDK's SSL context even when
        # async_client_args has a custom one.
        ({"follow_redirects": True}, {"verify": "custom"}, True, False),
        # With no client_args, the custom async `verify` is used for both.
        (None, {"verify": "custom"}, False, False),
        ({"verify": "custom"}, None, False, False),
    ],
)
def test_httpx_mtls_endpoint_tracks_each_client_ssl_ctx(
    mock_client_cert, client_args, async_client_args, sync_mtls, async_mtls
):
  custom_ctx = ssl.create_default_context()
  for args in (client_args, async_client_args):
    if args and args.get("verify") == "custom":
      args["verify"] = custom_ctx
  client = _mtls_test_client(
      client_args=client_args, async_client_args=async_client_args
  )
  url = "https://us-central1-aiplatform.googleapis.com/v1"
  mtls_url = "https://us-central1-aiplatform.mtls.googleapis.com/v1"
  assert client._api_client._httpx_url(url, is_async=False) == (
      mtls_url if sync_mtls else url
  )
  assert client._api_client._httpx_url(url, is_async=True) == (
      mtls_url if async_mtls else url
  )


@requires_aiohttp
@pytest.mark.asyncio
@pytest.mark.parametrize("call", ["request", "stream", "download"])
async def test_aiohttp_uses_mtls_endpoint_without_google_auth_aio(
    mock_client_cert, monkeypatch, call
):
  # Without google.auth.aio, requests go through a plain aiohttp session that
  # presents the client certificate via the per-request `ssl` argument. Patch
  # before constructing the client so initialization takes that path too.
  api_client.has_aiohttp = True
  monkeypatch.setattr(
      api_client.BaseApiClient, "_use_google_auth_async", lambda self: False
  )
  client = _mtls_test_client()
  base_client = client._api_client

  mock_response = mock.create_autospec(aiohttp.ClientResponse, instance=True)
  mock_response.status = 200
  mock_response.headers = {}
  mock_response.text.return_value = "{}"
  mock_response.read.return_value = b""
  mock_session = mock.create_autospec(aiohttp.ClientSession, instance=True)
  mock_session.request = mock.AsyncMock(return_value=mock_response)

  with mock.patch.object(
      base_client, "_get_aiohttp_session", return_value=mock_session
  ):
    if call == "download":
      await base_client.async_download_file("files/abc:download")
    else:
      http_request = base_client._build_request(
          "post", "models/gemini:generateContent", {}, None
      )
      await base_client._async_request_once(
          http_request, stream=call == "stream"
      )

  assert mock_session.request.call_args.kwargs["url"].startswith(
      "https://us-central1-aiplatform.mtls.googleapis.com/"
  )


@pytest.fixture
def mock_google_auth_aio(monkeypatch):
  """Simulates an environment where google.auth.aio is installed."""
  mock_auth_aio = mock.MagicMock()
  monkeypatch.setitem(sys.modules, "google.auth.aio", mock_auth_aio)
  monkeypatch.setitem(
      sys.modules, "google.auth.aio.credentials", mock_auth_aio.credentials
  )


@requires_aiohttp
def test_aiohttp_mtls_endpoint_kept_with_custom_aiohttp_client(
    mock_client_cert, mock_google_auth_aio
):
  # A custom aiohttp_client is a plain aiohttp session, not a google-auth one,
  # and still receives the SDK's SSL context through the per-request `ssl`
  # argument.
  api_client.has_aiohttp = True
  client = _mtls_test_client(
      aiohttp_client=mock.create_autospec(aiohttp.ClientSession, instance=True)
  )
  assert not client._api_client._use_google_auth_async()
  assert client._api_client._aiohttp_use_mtls_endpoint


@requires_aiohttp
def test_google_auth_async_not_used_with_custom_ssl(
    mock_client_cert, mock_google_auth_aio
):
  api_client.has_aiohttp = True
  custom_ctx = ssl.create_default_context()
  client = _mtls_test_client(async_client_args={"ssl": custom_ctx})
  assert not client._api_client._use_google_auth_async()
  assert client._api_client._async_client_session_request_args["ssl"] is (
      custom_ctx
  )
  assert not client._api_client._aiohttp_use_mtls_endpoint


@requires_aiohttp
def test_google_auth_async_used_by_default(
    mock_client_cert, mock_google_auth_aio
):
  api_client.has_aiohttp = True
  client = _mtls_test_client()
  assert client._api_client._use_google_auth_async()


@pytest.mark.parametrize("call", ["request", "download"])
def test_google_auth_sync_respects_mtls_endpoint_env_override(
    mock_client_cert, monkeypatch, call
):
  monkeypatch.setenv("GOOGLE_API_USE_MTLS_ENDPOINT", "never")
  client = _mtls_test_client()
  base_client = client._api_client
  assert base_client._use_google_auth_sync()

  mock_response = mock.MagicMock()
  mock_response.status_code = 200
  mock_response.headers = {}
  mock_response.text = "{}"
  mock_response.content = b""
  mock_session = mock.MagicMock()
  mock_session._is_mtls = True
  mock_session.request = mock.Mock(return_value=mock_response)
  base_client._authorized_session = mock_session

  if call == "download":
    base_client.download_file("files/abc:download")
  else:
    base_client.request("post", "models/gemini:generateContent", {})

  assert mock_session.request.call_args.kwargs["url"].startswith(
      "https://us-central1-aiplatform.googleapis.com/"
  )


@requires_aiohttp
@pytest.mark.asyncio
@pytest.mark.parametrize("call", ["request", "stream", "download"])
async def test_google_auth_async_respects_mtls_endpoint_env_override(
    mock_client_cert, mock_google_auth_aio, monkeypatch, call
):
  from google.auth.transport import mtls

  api_client.has_aiohttp = True
  monkeypatch.setenv("GOOGLE_API_USE_MTLS_ENDPOINT", "never")
  monkeypatch.setattr(mtls, "default_client_cert_source", lambda: None)
  client = _mtls_test_client()
  base_client = client._api_client
  assert base_client._use_google_auth_async()

  mock_response = mock.create_autospec(aiohttp.ClientResponse, instance=True)
  mock_response.status = 200
  mock_response.headers = {}
  mock_response.text.return_value = "{}"
  mock_response.read.return_value = b""
  mock_session = mock.MagicMock()
  mock_session._is_mtls = True
  mock_session.configure_mtls_channel = mock.AsyncMock()
  mock_session.request = mock.AsyncMock(return_value=mock_response)

  with mock.patch.object(
      base_client, "_get_aiohttp_session", return_value=mock_session
  ):
    if call == "download":
      await base_client.async_download_file("files/abc:download")
    else:
      http_request = base_client._build_request(
          "post", "models/gemini:generateContent", {}, None
      )
      await base_client._async_request_once(
          http_request, stream=call == "stream"
      )

  assert mock_session.request.call_args.kwargs["url"].startswith(
      "https://us-central1-aiplatform.googleapis.com/"
  )


def test_client_init_default_api_version(monkeypatch):
  monkeypatch.delenv("GOOGLE_GENAI_API_VERSION", raising=False)
  client = Client(api_key="test-api-key")
  assert (
      client._api_client._http_options.api_version
      == api_client.GOOGLE_AI_API_DEFAULT_VERSION
  )


def test_client_init_with_env_api_version(monkeypatch):
  monkeypatch.setenv("GOOGLE_GENAI_API_VERSION", "v1alpha")
  client = Client(api_key="test-api-key")
  assert client._api_client._http_options.api_version == "v1alpha"


def test_client_init_vertexai_with_env_api_version(monkeypatch):
  monkeypatch.setenv("GOOGLE_GENAI_API_VERSION", "v1")
  vertex_client = Client(
      vertexai=True, project="test-project", location="us-central1"
  )
  mldev_client = Client(api_key="test-api-key")
  assert vertex_client._api_client._http_options.api_version == "v1"
  assert mldev_client._api_client._http_options.api_version == "v1"


def test_client_init_with_beta_env_api_version(monkeypatch):
  monkeypatch.setenv("GOOGLE_GENAI_API_VERSION", "beta")
  vertex_client = Client(
      vertexai=True, project="test-project", location="us-central1"
  )
  mldev_client = Client(api_key="test-api-key")
  assert vertex_client._api_client._http_options.api_version == "v1beta1"
  assert mldev_client._api_client._http_options.api_version == "v1beta"


def test_client_init_http_options_api_version_overrides_env(monkeypatch):
  monkeypatch.setenv("GOOGLE_GENAI_API_VERSION", "v1alpha")
  client = Client(
      api_key="test-api-key", http_options={"api_version": "v1"}
  )
  vertex_client = Client(
      vertexai=True,
      project="test-project",
      location="us-central1",
      http_options={"api_version": "v1"},
  )
  assert client._api_client._http_options.api_version == "v1"
  assert vertex_client._api_client._http_options.api_version == "v1"


def test_client_init_empty_env_api_version_uses_default(monkeypatch):
  monkeypatch.setenv("GOOGLE_GENAI_API_VERSION", "")
  client = Client(api_key="test-api-key")
  vertex_client = Client(
      vertexai=True, project="test-project", location="us-central1"
  )
  assert (
      client._api_client._http_options.api_version
      == api_client.GOOGLE_AI_API_DEFAULT_VERSION
  )
  assert vertex_client._api_client._http_options.api_version == "v1beta1"


def test_client_init_vertexai_default_api_version_unaffected(monkeypatch):
  monkeypatch.delenv("GOOGLE_GENAI_API_VERSION", raising=False)
  client = Client(
      vertexai=True, project="test-project", location="us-central1"
  )
  assert client._api_client._http_options.api_version == "v1beta1"


def test_is_default_api_version_true_when_unconfigured(monkeypatch):
  """Verifies is_default_api_version is True when no API version is set."""
  monkeypatch.delenv("GOOGLE_GENAI_API_VERSION", raising=False)
  mldev_client = Client(api_key="test-api-key")
  assert mldev_client.is_default_api_version
  assert mldev_client.aio.is_default_api_version

  enterprise_client = Client(
      enterprise=True, project="test-project", location="us-central1"
  )
  assert enterprise_client.is_default_api_version
  assert enterprise_client.aio.is_default_api_version

  non_version_options = {
      "base_url": "https://custom.example.com/",
      "headers": {"X-Test": "1"},
      "timeout": 5000,
  }
  mldev_with_options = Client(
      api_key="test-api-key", http_options=non_version_options
  )
  assert mldev_with_options.is_default_api_version
  assert mldev_with_options.aio.is_default_api_version

  enterprise_with_options = Client(
      enterprise=True,
      project="test-project",
      location="us-central1",
      http_options=types.HttpOptions(**non_version_options),
  )
  assert enterprise_with_options.is_default_api_version
  assert enterprise_with_options.aio.is_default_api_version

  for empty_opts in ({}, {"api_version": None}):
    mldev_empty_opts = Client(api_key="test-api-key", http_options=empty_opts)
    assert mldev_empty_opts.is_default_api_version
    assert mldev_empty_opts.aio.is_default_api_version

  monkeypatch.setenv(
      "GOOGLE_GEMINI_BASE_URL", "https://gemini-env.example.com/"
  )
  mldev_with_env_base_url = Client(api_key="test-api-key")
  assert mldev_with_env_base_url.is_default_api_version


def test_is_default_api_version_false_when_http_options_api_version_set(
    monkeypatch,
):
  """Verifies False when http_options sets api_version."""
  monkeypatch.delenv("GOOGLE_GENAI_API_VERSION", raising=False)
  for version in (
      api_client.GOOGLE_AI_API_DEFAULT_VERSION,
      "v1",
      "v1beta",
      "v1alpha",
      "",
  ):
    mldev_client = Client(
        api_key="test-api-key",
        http_options={"api_version": version},
    )
    assert not mldev_client.is_default_api_version
    assert not mldev_client.aio.is_default_api_version

  for version in ("v1beta1", "v1", ""):
    enterprise_client = Client(
        enterprise=True,
        project="test-project",
        location="us-central1",
        http_options=types.HttpOptions(api_version=version),
    )
    assert not enterprise_client.is_default_api_version
    assert not enterprise_client.aio.is_default_api_version


def test_is_default_api_version_env_var_handling(monkeypatch):
  """Verifies GOOGLE_GENAI_API_VERSION handling for is_default_api_version."""
  non_version_options = {
      "base_url": "https://custom.example.com/",
      "headers": {"X-Test": "1"},
      "timeout": 5000,
  }
  for env_version in ("v1", "v1alpha", "beta"):
    monkeypatch.setenv("GOOGLE_GENAI_API_VERSION", env_version)
    mldev_client = Client(api_key="test-api-key")
    enterprise_client = Client(
        enterprise=True, project="test-project", location="us-central1"
    )
    mldev_with_options = Client(
        api_key="test-api-key", http_options=non_version_options
    )
    enterprise_with_options = Client(
        enterprise=True,
        project="test-project",
        location="us-central1",
        http_options=types.HttpOptions(**non_version_options),
    )
    assert not mldev_client.is_default_api_version
    assert not mldev_client.aio.is_default_api_version
    assert not enterprise_client.is_default_api_version
    assert not enterprise_client.aio.is_default_api_version
    assert not mldev_with_options.is_default_api_version
    assert not mldev_with_options.aio.is_default_api_version
    assert not enterprise_with_options.is_default_api_version
    assert not enterprise_with_options.aio.is_default_api_version

  monkeypatch.setenv("GOOGLE_GENAI_API_VERSION", "")
  empty_env_mldev = Client(api_key="test-api-key")
  empty_env_enterprise = Client(
      enterprise=True, project="test-project", location="us-central1"
  )
  empty_env_explicit = Client(
      api_key="test-api-key", http_options={"api_version": "v1"}
  )
  assert empty_env_mldev.is_default_api_version
  assert empty_env_mldev.aio.is_default_api_version
  assert empty_env_enterprise.is_default_api_version
  assert empty_env_enterprise.aio.is_default_api_version
  assert not empty_env_explicit.is_default_api_version
  assert not empty_env_explicit.aio.is_default_api_version


def test_is_default_api_version_replay_client(monkeypatch):
  """Verifies is_default_api_version works on ReplayApiClient."""
  monkeypatch.delenv("GOOGLE_GENAI_API_VERSION", raising=False)
  debug_cfg = client_module.DebugConfig(
      client_mode="replay",
      replay_id="fake-id",
      replays_directory="/tmp",
  )
  default_replay = Client(api_key="test-api-key", debug_config=debug_cfg)
  assert default_replay.is_default_api_version
  assert default_replay.aio.is_default_api_version

  configured_replay = Client(
      api_key="test-api-key",
      debug_config=debug_cfg,
      http_options={"api_version": "v1alpha"},
  )
  assert not configured_replay.is_default_api_version
  assert not configured_replay.aio.is_default_api_version


def test_sub_api_modules_are_lazily_initialized():
  """Verifies Client and AsyncClient defer sub-API imports and construction."""
  import importlib  # pylint: disable=g-import-not-at-top
  import typing  # pylint: disable=g-import-not-at-top

  public_api_client = getattr(api_client, "public_api_client", api_client)
  pkg_name = public_api_client.__package__
  assert pkg_name is not None
  deferred_modules = tuple(
      f"{pkg_name}.{sub}"
      for sub in (
          "client",
          "_replay_api_client",
          "batches",
          "caches",
          "chats",
          "file_search_stores",
          "files",
          "live",
          "models",
          "operations",
          "tokens",
          "tunings",
      )
  )
  saved = {k: sys.modules.pop(k) for k in deferred_modules if k in sys.modules}
  genai_pkg = sys.modules.get(pkg_name)
  saved_pkg_attrs = {}
  if genai_pkg is not None:
    for mod_name in deferred_modules:
      attr = mod_name.rsplit(".", 1)[-1]
      if attr in genai_pkg.__dict__:
        saved_pkg_attrs[attr] = genai_pkg.__dict__[attr]
  try:
    fresh_client_mod = importlib.import_module(f"{pkg_name}.client")
    for mod_name in deferred_modules[1:]:
      assert mod_name not in sys.modules

    init_hints = typing.get_type_hints(fresh_client_mod.Client.__init__)
    assert "credentials" in init_hints
    mod_dir = dir(fresh_client_mod)
    for name in fresh_client_mod._LAZY_EXPORTS:  # pylint: disable=protected-access
      assert name in mod_dir
    for mod_name in deferred_modules[1:]:
      assert mod_name not in sys.modules

    client = fresh_client_mod.Client(api_key="test-api-key")
    for attr in (
        "_models",
        "_tunings",
        "_caches",
        "_file_search_stores",
        "_batches",
        "_files",
        "_tokens",
        "_operations",
    ):
      assert getattr(client, attr) is None
      assert getattr(client.aio, attr) is None
    assert client.aio._live_client is None  # pylint: disable=protected-access
    for mod_name in deferred_modules[1:]:
      assert mod_name not in sys.modules

    for prop in (
        "models",
        "tunings",
        "caches",
        "file_search_stores",
        "batches",
        "files",
        "auth_tokens",
        "operations",
    ):
      sync_first = getattr(client, prop)
      sync_second = getattr(client, prop)
      assert sync_first is not None
      assert sync_first is sync_second
      async_first = getattr(client.aio, prop)
      async_second = getattr(client.aio, prop)
      assert async_first is not None
      assert async_first is async_second

    live_first = client.aio.live
    live_second = client.aio.live
    assert live_first is not None
    assert live_first is live_second
    assert client.chats is not None
    assert client.aio.chats is not None
    assert (
        fresh_client_mod.AsyncModels is sys.modules[
            f"{pkg_name}.models"
        ].AsyncModels
    )
    assert (
        fresh_client_mod.ReplayApiClient is sys.modules[
            f"{pkg_name}._replay_api_client"
        ].ReplayApiClient
    )
  finally:
    for k in deferred_modules:
      sys.modules.pop(k, None)
    sys.modules.update(saved)
    if genai_pkg is not None:
      for mod_name in deferred_modules:
        attr = mod_name.rsplit(".", 1)[-1]
        if attr in saved_pkg_attrs:
          setattr(genai_pkg, attr, saved_pkg_attrs[attr])
        elif attr in genai_pkg.__dict__:
          delattr(genai_pkg, attr)


def test_lazy_sub_api_respects_client_module_patch():
  """Verifies patching google.genai.client.<SubAPI> intercepts lazy properties."""
  from ... import client as client_mod  # pylint: disable=g-import-not-at-top

  with mock.patch.object(client_mod, "Models") as mock_models_cls:
    client = client_mod.Client(api_key="test-api-key")
    assert client.models is mock_models_cls.return_value
    mock_models_cls.assert_called_once_with(client._api_client)  # pylint: disable=protected-access

  with mock.patch.object(client_mod, "AsyncModels") as mock_async_models_cls:
    client = client_mod.Client(api_key="test-api-key")
    assert client.aio.models is mock_async_models_cls.return_value
    mock_async_models_cls.assert_called_once_with(client._api_client)  # pylint: disable=protected-access


def test_client_getattr_survives_patched_import_module():
  """Verifies client.__getattr__ uses cached import_module when patched."""
  import importlib  # pylint: disable=g-import-not-at-top
  from ... import client as client_mod  # pylint: disable=g-import-not-at-top

  saved = client_mod.__dict__.pop("Tunings", None)
  try:
    with mock.patch.object(
        importlib, "import_module", side_effect=ImportError("patched")
    ):
      resolved = getattr(client_mod, "Tunings")
      assert resolved.__name__ == "Tunings"
  finally:
    if saved is not None:
      client_mod.__dict__["Tunings"] = saved
