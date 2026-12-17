import pickle
from google.genai import errors


def test_403_gateway_prompt_denial_without_iam_error_info():
  payload = {"error": {"code": 403, "message": "Failed to generate content: permission denied.", "status": "PERMISSION_DENIED"}}
  err = errors.ClientError(403, payload)
  assert err.code == 403
  assert err.status == "PERMISSION_DENIED"
  assert err.error_reason is None
  assert err.error_domain is None
  assert err.is_gateway_prompt_denial is True
  assert 'verify IAM permissions or API key restrictions first, or check for gateway/proxy policy filtering on the request payload' in str(err)


def test_403_gateway_policy_reason_detected():
  payload = {"error": {"code": 403, "message": "Permission denied by policy gateway.", "status": "PERMISSION_DENIED", "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "PROHIBITED_CONTENT", "domain": "generativelanguage.googleapis.com", "metadata": {"stage": "pre_filter"}}]}}
  err = errors.ClientError(403, payload)
  assert err.error_reason == "PROHIBITED_CONTENT"
  assert err.error_domain == "generativelanguage.googleapis.com"
  assert err.error_metadata == {"stage": "pre_filter"}
  assert err.is_gateway_prompt_denial is True
  assert "reason=PROHIBITED_CONTENT" in str(err)


def test_403_real_iam_error_not_misclassified_as_gateway_prompt_denial():
  payload = {"error": {"code": 403, "message": "API key not valid. Please pass a valid API key.", "status": "PERMISSION_DENIED", "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "API_KEY_INVALID", "domain": "googleapis.com", "metadata": {"service": "generativelanguage.googleapis.com"}}]}}
  err = errors.ClientError(403, payload)
  assert err.error_reason == "API_KEY_INVALID"
  assert err.is_gateway_prompt_denial is False
  assert "reason=API_KEY_INVALID" in str(err)
  assert "gateway pre-filter rejection" not in str(err)


def test_403_non_permission_denied_status_not_gateway_denial():
  err = errors.APIError(
      403,
      {
          "error": {
              "code": 403,
              "status": "RESOURCE_EXHAUSTED",
              "message": "Permission denied due to quota limit",
          }
      },
  )
  assert err.is_gateway_prompt_denial is False
  assert "[" not in str(err)


def test_iam_reason_without_domain_not_gateway_denial():
  err = errors.APIError(
      403,
      {
          "error": {
              "code": 403,
              "status": "PERMISSION_DENIED",
              "message": "Permission denied",
              "details": [
                  {
                      "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                      "reason": "IAM_PERMISSION_DENIED",
                  }
              ],
          }
      },
  )
  assert err.error_reason == "IAM_PERMISSION_DENIED"
  assert err.error_domain is None
  assert err.is_gateway_prompt_denial is False


def test_non_403_client_error_string_format():
  err = errors.ClientError(
      400,
      {
          "error": {
              "code": 400,
              "status": "INVALID_ARGUMENT",
              "message": "Request contains an invalid argument.",
          }
      },
  )
  assert str(err) == "400 INVALID_ARGUMENT. Request contains an invalid argument."


def test_server_error_5xx_no_diagnostic_brackets():
  err = errors.ServerError(
      503,
      {
          "error": {
              "code": 503,
              "status": "UNAVAILABLE",
              "message": "The service is currently unavailable.",
          }
      },
  )
  assert str(err) == "503 UNAVAILABLE. The service is currently unavailable."
  assert "[" not in str(err)


def test_api_error_error_info_survives_pickle():
  err = errors.APIError(
      403,
      {
          "error": {
              "code": 403,
              "status": "PERMISSION_DENIED",
              "message": "Permission denied",
              "details": [
                  {
                      "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                      "reason": "IAM_PERMISSION_DENIED",
                      "domain": "iam.googleapis.com",
                      "metadata": {"permission": "aiplatform.endpoints.predict"},
                  }
              ],
          }
      },
  )
  restored = pickle.loads(pickle.dumps(err))
  assert restored.error_reason == "IAM_PERMISSION_DENIED"
  assert restored.error_domain == "iam.googleapis.com"
  assert restored.error_metadata == {"permission": "aiplatform.endpoints.predict"}
  assert restored.is_gateway_prompt_denial is False
  assert str(restored).startswith("403 PERMISSION_DENIED.")
