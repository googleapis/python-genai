"""Generate a structured JSON and Markdown report of Gemini SDK context token limits."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

from google import genai
from google.genai import models as genai_models
from google.genai import types


CONTEXT_BOUNDARIES: dict[str, int] = {
    'decimal_1m': 1_000_000,
    'observed_ai_studio_failure': 1_014_951,
    'binary_1m_2_pow_20': 1_048_576,
    'binary_2m_2_pow_21': 2_097_152,
}


def verify_sdk_context_limit_mapping() -> list[dict[str, Any]]:
  """Verify SDK model parsing across 1M decimal, 1M binary, and 2M limits."""
  cases: list[dict[str, Any]] = []
  for label, input_limit in CONTEXT_BOUNDARIES.items():
    raw_payload = {
        'name': f'models/context-probe-{label}',
        'displayName': f'Context Probe ({label})',
        'inputTokenLimit': input_limit,
        'outputTokenLimit': 65_536,
        'supportedGenerationMethods': ['generateContent', 'countTokens'],
    }
    mapped = genai_models._Model_from_mldev(raw_payload)
    model_obj = types.Model._from_response(response=mapped, kwargs={})
    if model_obj.input_token_limit != input_limit:
      raise AssertionError(
          f'{label}: expected {input_limit}, got {model_obj.input_token_limit}'
      )
    cases.append({
        'label': label,
        'input_token_limit': model_obj.input_token_limit,
        'output_token_limit': model_obj.output_token_limit,
        'supported_actions': model_obj.supported_actions,
        'sdk_accepts': True,
    })
  return cases


def probe_live_model_limits() -> tuple[str, list[dict[str, Any]]]:
  """Collect live model input/output token limits when an API key is present."""
  api_key = os.environ.get('GEMINI_API_KEY') or os.environ.get('GOOGLE_API_KEY')
  if not api_key:
    return 'skipped_no_api_key', []

  client = genai.Client(api_key=api_key)
  rows: list[dict[str, Any]] = []
  for model in client.models.list():
    rows.append({
        'name': model.name,
        'display_name': model.display_name,
        'input_token_limit': model.input_token_limit,
        'output_token_limit': model.output_token_limit,
        'supported_actions': model.supported_actions,
    })
  return 'ok', rows


def build_markdown_summary(report: dict[str, Any]) -> str:
  """Render the context-limits report as human-readable Markdown."""
  lines = [
      '# Gemini Context Limits & SDK Audit Report',
      '',
      f"- **Generated (UTC):** `{report['generated_at_utc']}`",
      f"- **Reference Issue:** `{report['reference_issue']}`",
      f"- **Live API Probe:** `{report['live_probe_status']}`",
      '',
      '## 1. Context Limit Boundaries (SDK Verification)',
      '',
      '| Boundary | Input Tokens | Output Tokens | SDK Accepts |',
      '| :--- | ---: | ---: | :--- |',
  ]
  for row in report['sdk_boundary_checks']:
    lines.append(
        f"| `{row['label']}` | `{row['input_token_limit']:,}` "
        f"| `{row['output_token_limit']:,}` | `{row['sdk_accepts']}` |"
    )

  if report['live_models']:
    lines.extend([
        '',
        '## 2. Live API Models (`client.models.list()`)',
        '',
        '| Model | Input Token Limit | Output Token Limit |',
        '| :--- | ---: | ---: |',
    ])
    for item in report['live_models']:
      in_lim = item.get('input_token_limit')
      out_lim = item.get('output_token_limit')
      in_str = f'{in_lim:,}' if isinstance(in_lim, int) else 'N/A'
      out_str = f'{out_lim:,}' if isinstance(out_lim, int) else 'N/A'
      lines.append(f"| `{item.get('name')}` | `{in_str}` | `{out_str}` |")

  lines.append('')
  return '\n'.join(lines)


def export_report(out_dir: Path) -> dict[str, Path]:
  """Generate and write JSON and Markdown context-limit reports to out_dir."""
  out_dir.mkdir(parents=True, exist_ok=True)
  sdk_checks = verify_sdk_context_limit_mapping()
  live_status, live_models = probe_live_model_limits()

  report: dict[str, Any] = {
      'generated_at_utc': datetime.now(timezone.utc).isoformat(),
      'reference_issue': 'https://github.com/googleapis/python-genai/issues/3598',
      'context_boundaries': CONTEXT_BOUNDARIES,
      'sdk_boundary_checks': sdk_checks,
      'live_probe_status': live_status,
      'live_models': live_models,
  }

  json_path = out_dir / 'context_limits_report.json'
  md_path = out_dir / 'context_limits_report.md'
  json_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
  md_path.write_text(build_markdown_summary(report), encoding='utf-8')
  return {'json': json_path, 'markdown': md_path}


def main() -> None:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument(
      '--out-dir',
      type=Path,
      default=Path('artifacts/context_limits'),
      help='Directory where context_limits_report.{json,md} will be written.',
  )
  args = parser.parse_args()
  outputs = export_report(args.out_dir)
  print(f"Wrote {outputs['json']} and {outputs['markdown']}")


if __name__ == '__main__':
  main()
