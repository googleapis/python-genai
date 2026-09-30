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

"""Syncs generated Speakeasy Python output to the target _gaos directory."""

from __future__ import annotations

import argparse
import ast
import json
import pathlib
import re
import shutil
import textwrap
from typing import Any

PYTHON_LICENSE_HEADER = textwrap.dedent("""\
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
    # pyformat: disable
    # pylint: skip-file
    """)

PRESERVED_PATHS = frozenset({"google_genai.py"})

_STALE_PY_EMBEDDED_IMPORT_RE = re.compile(
    r"^\s*(?:from|import)\s+google\.genai(?:\b|\.)"
)

_PY_TYPING_IMPORT_RE = re.compile(
    r"^from typing import ([^\n]+)$", re.MULTILINE
)

_PY_BASEMODEL_ANCHOR_RE = re.compile(
    r"(class BaseModel\(PydanticBaseModel\):\n"
    r"    model_config = ConfigDict\(\n"
    r"        [^\n]+\n"
    r"    \)\n)"
)

_PY_BASEMODEL_REDACTION = """
    _sensitive_fields: ClassVar[FrozenSet[str]] = frozenset()

    def __repr_args__(self) -> Iterator[Tuple[Optional[str], Any]]:
        sensitive = type(self)._sensitive_fields
        for key, value in super().__repr_args__():
            if key in sensitive and value is not None and not isinstance(value, Unset):
                yield key, "[REDACTED]"
            else:
                yield key, value
"""


def load_sensitive_fields(
    spec_path: pathlib.Path,
) -> dict[tuple[str, str], tuple[str, ...]]:
  """Extracts `x-speakeasy-param-sensitive` schema properties from an OpenAPI spec."""
  if not spec_path.is_file():
    raise FileNotFoundError(f"OpenAPI spec not found: {spec_path}")

  spec = json.loads(spec_path.read_text(encoding="utf-8"))
  schemas = spec.get("components", {}).get("schemas", {})
  by_model: dict[tuple[str, str], set[str]] = {}
  unsupported: list[str] = []

  def walk(node: Any, path: tuple[str, ...]) -> None:
    if isinstance(node, dict):
      if node.get("x-speakeasy-param-sensitive"):
        if (
            len(path) == 5
            and path[:2] == ("components", "schemas")
            and path[3] == "properties"
        ):
          schema_name = path[2]
          prop_name = path[4]
          schema = schemas[schema_name]
          namespace = schema.get(
              "x-speakeasy-model-namespace", "interactions"
          ).lower()
          model_name = (
              schema.get("x-speakeasy-name-override") or schema_name
          ).lower()
          by_model.setdefault((namespace, model_name), set()).add(prop_name)
        else:
          unsupported.append("$." + ".".join(path))
      for key, value in node.items():
        walk(value, path + (str(key),))
    elif isinstance(node, list):
      for idx, value in enumerate(node):
        walk(value, path + (str(idx),))

  walk(spec, ())
  if unsupported:
    raise RuntimeError(
        "Found x-speakeasy-param-sensitive outside component schema"
        " properties; extend sync_gaos_output.py to redact them:"
        f" {unsupported}"
    )

  return {k: tuple(sorted(v)) for k, v in sorted(by_model.items())}


def _add_typing_imports(source: str, symbols: tuple[str, ...]) -> str:
  """Ensures all `symbols` are imported from `typing` in a Python file."""
  match = _PY_TYPING_IMPORT_RE.search(source)
  if match is not None:
    existing = [s.strip() for s in match.group(1).split(",") if s.strip()]
    merged = list(existing)
    for sym in symbols:
      if sym not in merged:
        merged.append(sym)
    prefix = ["TYPE_CHECKING"] if "TYPE_CHECKING" in merged else []
    rest = sorted(s for s in merged if s != "TYPE_CHECKING")
    replacement = f"from typing import {', '.join(prefix + rest)}"
    return source[: match.start()] + replacement + source[match.end() :]

  import_line = f"from typing import {', '.join(sorted(symbols))}\n"
  future_match = re.search(
      r"^from __future__ import annotations\n", source, re.MULTILINE
  )
  if future_match is not None:
    pos = future_match.end()
    return source[:pos] + import_line + source[pos:]
  return import_line + source


def redact_python_sensitive_fields(
    target: pathlib.Path,
    sensitive_map: dict[tuple[str, str], tuple[str, ...]],
) -> None:
  """Injects `_sensitive_fields` and `__repr_args__` redaction into Python SDK."""
  if not sensitive_map:
    return

  basemodel_path = target / "types" / "basemodel.py"
  if not basemodel_path.is_file():
    raise FileNotFoundError(f"Expected Python basemodel.py at {basemodel_path}")

  bm_source = basemodel_path.read_text(encoding="utf-8")
  if "_sensitive_fields" not in bm_source:
    bm_source = _add_typing_imports(
        bm_source, ("ClassVar", "FrozenSet", "Iterator", "Tuple")
    )
    bm_source, count = _PY_BASEMODEL_ANCHOR_RE.subn(
        r"\1" + _PY_BASEMODEL_REDACTION, bm_source, count=1
    )
    if count != 1:
      raise RuntimeError(
          f"Failed to inject sensitive-field redaction into {basemodel_path}"
          f" (expected 1 BaseModel anchor, matched {count})"
      )
    ast.parse(bm_source)
    basemodel_path.write_text(bm_source, encoding="utf-8")

  redacted_fields = 0
  for (namespace, model_lower), props in sorted(sensitive_map.items()):
    ns_dir = target / "types" / namespace
    if not ns_dir.is_dir():
      raise FileNotFoundError(
          "Python model namespace directory not found for sensitive model"
          f" {namespace}.{model_lower}: {ns_dir}"
      )
    matches = [p for p in ns_dir.glob("*.py") if p.stem.lower() == model_lower]
    if len(matches) != 1:
      raise RuntimeError(
          f"Expected exactly 1 Python model file for {namespace}.{model_lower}"
          f" in {ns_dir}, found {[p.name for p in matches]}"
      )
    model_path = matches[0]
    source = model_path.read_text(encoding="utf-8")
    source = _add_typing_imports(source, ("ClassVar", "FrozenSet"))

    tree = ast.parse(source)
    target_class: ast.ClassDef | None = None
    for node in tree.body:
      if (
          isinstance(node, ast.ClassDef)
          and node.name.lower() == model_lower
          and any(
              (isinstance(b, ast.Name) and b.id == "BaseModel")
              or (isinstance(b, ast.Attribute) and b.attr == "BaseModel")
              for b in node.bases
          )
      ):
        target_class = node
        break
    if target_class is None:
      raise RuntimeError(
          f"Could not find BaseModel subclass for {namespace}.{model_lower} in"
          f" {model_path}"
      )

    insert_after_line = target_class.lineno
    if (
        target_class.body
        and isinstance(target_class.body[0], ast.Expr)
        and isinstance(target_class.body[0].value, ast.Constant)
        and isinstance(target_class.body[0].value.value, str)
        and target_class.body[0].end_lineno is not None
    ):
      insert_after_line = target_class.body[0].end_lineno

    props_literal = ", ".join(f'"{p}"' for p in sorted(props))
    decl = (
        "    _sensitive_fields: ClassVar[FrozenSet[str]] ="
        f" frozenset({{{props_literal}}})\n"
    )
    if decl not in source:
      lines = source.splitlines(keepends=True)
      lines.insert(insert_after_line, "\n" + decl)
      rewritten = "".join(lines)
      ast.parse(rewritten)
      model_path.write_text(rewritten, encoding="utf-8")
    redacted_fields += len(props)

  print(
      f"Redacted {redacted_fields} sensitive field(s) across"
      f" {len(sensitive_map)} Python model(s)."
  )


def _validate_embedded_imports(output_dir: pathlib.Path) -> None:
  """Fails if any generated Python file contains a stale absolute google.genai import."""
  stale_imports: list[str] = []
  for py_file in sorted(output_dir.rglob("*.py")):
    rel = py_file.relative_to(output_dir)
    if rel.parts[0] in PRESERVED_PATHS:
      continue
    for line_number, line in enumerate(
        py_file.read_text(encoding="utf-8").splitlines(), start=1
    ):
      if _STALE_PY_EMBEDDED_IMPORT_RE.match(line):
        stale_imports.append(f"{rel.as_posix()}:{line_number}: {line.strip()}")

  if stale_imports:
    formatted = "\n".join(f"  - {item}" for item in stale_imports)
    raise RuntimeError(
        "Found non-embedded google.genai imports in the copied Python"
        f" output:\n{formatted}"
    )


def _apply_httpx2_fallback(output_dir: pathlib.Path) -> None:
  """Rewrites httpx imports to fall back to httpx2 (matching common.bara.sky)."""
  # LINT.IfChange(gaos_httpx2_fallback)
  for py_file in sorted(output_dir.rglob("*.py")):
    rel = py_file.relative_to(output_dir)
    if rel.parts[0] in PRESERVED_PATHS:
      continue
    text = py_file.read_text(encoding="utf-8")
    rewritten = text.replace(
        "\nimport httpx\n",
        "\ntry:\n    import httpx\nexcept ImportError:\n    import httpx2 as"
        " httpx\n",
    )
    rel_posix = rel.as_posix()
    if rel_posix == "utils/headers.py":
      rewritten = rewritten.replace(
          "\nfrom httpx import Headers\n",
          "\ntry:\n    from httpx import Headers\nexcept ImportError:\n    from"
          " httpx2 import Headers\n",
      )
    elif rel_posix == "utils/values.py":
      rewritten = rewritten.replace(
          "\nfrom httpx import Response\n",
          "\ntry:\n    from httpx import Response\nexcept ImportError:\n   "
          " from httpx2 import Response\n",
      )
    if rewritten != text:
      py_file.write_text(rewritten, encoding="utf-8")
  # LINT.ThenChange(//depot/google3/third_party/py/google/genai/common.bara.sky:gaos_httpx2_fallback)


def sync_output(
    input_dir: pathlib.Path,
    output_dir: pathlib.Path,
    spec_path: pathlib.Path | None = None,
    httpx2_fallback: bool = False,
) -> None:
  """Syncs generated Python SDK files from `input_dir` into `output_dir`."""
  if not input_dir.is_dir():
    raise FileNotFoundError(f"Input directory does not exist: {input_dir}")

  src_files = [
      p
      for p in input_dir.rglob("*")
      if p.is_file()
      and "__pycache__" not in p.relative_to(input_dir).parts
      and p.suffix != ".pyc"
  ]
  if not any(p.suffix == ".py" for p in src_files):
    raise RuntimeError(f"No Python files found in input directory: {input_dir}")

  output_dir.mkdir(parents=True, exist_ok=True)

  # Clear existing generated python and typed files, preserving hand-crafted files.
  for p in output_dir.glob("**/*"):
    if p.is_file() and p.suffix in {".py", ".typed"}:
      rel_parts = p.relative_to(output_dir).parts
      if rel_parts[0] in PRESERVED_PATHS:
        continue
      p.unlink()

  # Clean empty directories.
  for p in sorted(output_dir.glob("**/*"), reverse=True):
    if p.is_dir() and not any(p.iterdir()):
      p.rmdir()

  # Copy generated files from input_dir to output_dir.
  for src_file in sorted(src_files):
    rel_path = src_file.relative_to(input_dir)
    dest_file = output_dir / rel_path
    dest_file.parent.mkdir(parents=True, exist_ok=True)

    if src_file.suffix == ".py":
      content = src_file.read_text(encoding="utf-8")
      if not content.startswith("# Copyright"):
        separator = "\n" if content else ""
        content = PYTHON_LICENSE_HEADER + separator + content
      dest_file.write_text(content, encoding="utf-8")
    else:
      shutil.copy2(src_file, dest_file)

  _validate_embedded_imports(output_dir)

  if spec_path is not None:
    redact_python_sensitive_fields(output_dir, load_sensitive_fields(spec_path))

  if httpx2_fallback:
    _apply_httpx2_fallback(output_dir)

  print(f"Synced {len(list(output_dir.rglob('*.py')))} Python files.")


def main() -> None:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument(
      "--input-dir",
      type=pathlib.Path,
      required=True,
      help="Input directory from generator",
  )
  parser.add_argument(
      "--output-dir",
      type=pathlib.Path,
      required=True,
      help="Target _gaos directory",
  )
  parser.add_argument(
      "--spec",
      type=pathlib.Path,
      default=None,
      help="OpenAPI spec path used to redact x-speakeasy-param-sensitive fields.",
  )
  parser.add_argument(
      "--httpx2-fallback",
      action="store_true",
      help="Rewrite httpx imports to fall back to httpx2 (for GitHub repos).",
  )
  args = parser.parse_args()

  sync_output(
      args.input_dir,
      args.output_dir,
      spec_path=args.spec,
      httpx2_fallback=args.httpx2_fallback,
  )


if __name__ == "__main__":
  main()
