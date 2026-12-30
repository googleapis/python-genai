"""Unit tests for context limit mapping and downloadable limits report."""

from __future__ import annotations

import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
  sys.path.insert(0, str(REPO_ROOT))

from scripts import export_context_limits


def test_sdk_supports_1m_and_2m_context_limits() -> None:
  results = export_context_limits.verify_sdk_context_limit_mapping()
  by_label = {item['label']: item for item in results}

  assert by_label['decimal_1m']['input_token_limit'] == 1_000_000
  assert by_label['observed_ai_studio_failure']['input_token_limit'] == 1_014_951
  assert by_label['binary_1m_2_pow_20']['input_token_limit'] == 1_048_576
  assert by_label['binary_2m_2_pow_21']['input_token_limit'] == 2_097_152
  assert all(item['sdk_accepts'] is True for item in results)


def test_export_report_writes_json_and_markdown(
    tmp_path: Path, monkeypatch
) -> None:
  monkeypatch.delenv('GEMINI_API_KEY', raising=False)
  monkeypatch.delenv('GOOGLE_API_KEY', raising=False)

  outputs = export_context_limits.export_report(tmp_path)
  assert outputs['json'].exists()
  assert outputs['markdown'].exists()

  payload = json.loads(outputs['json'].read_text(encoding='utf-8'))
  assert payload['live_probe_status'] == 'skipped_no_api_key'
  assert payload['context_boundaries']['binary_2m_2_pow_21'] == 2_097_152
  md_text = outputs['markdown'].read_text(encoding='utf-8')
  assert '2,097,152' in md_text
  assert '1,014,951' in md_text
