from google.genai import errors


def test_403_gateway_prompt_denial_without_iam_error_info():
  payload = {"error": {"code": 403, "message": "Failed to generate content: permission denied.", "status": "PERMISSION_DENIED"}}
  err = errors.ClientError(403, payload)
  assert err.code == 403
  assert err.status == "PERMISSION_DENIED"
  assert err.error_reason is None
  assert err.error_domain is None
  assert err.is_gateway_prompt_denial is True
  assert "likely transient session desync or gateway pre-filter rejection" in str(err)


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
