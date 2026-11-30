"""Deterministic generator and static validator for RISC-V CSR JSON descriptors.

Pipeline Role (Stage 1 of 2):
  YAML (RISC-V Unified DB) + JSON Schema Template -> Canonical CSR JSON

Why this script exists:
  Raw RISC-V Unified DB (UDB) YAML files contain heterogeneous representations
  (e.g., scalar vs. dictionary `definedBy` clauses, static `type` vs. dynamic
  `type()` IDL blocks, integer vs. Verilog bit-literal `reset_value` fields,
  and arbitrary field ordering). Downstream C header generators (`csrs_gen_header.py`)
  must not deal with YAML parsing ambiguities or unvalidated hardware geometry.

  This script enforces a strict boundary:
    1. Parses the JSON template into an explicit schema AST and validates the
       template itself before reading any architectural input.
    2. Extracts and normalizes the YAML source into a canonical object tree
       whose keys, types, and field ordering are deterministic.
    3. Executes schema validation and architectural static checks (12-bit CSR
       addressing, RISC-V read-only address encoding `bits[11:10] == 0b11`,
       XLEN bitfield bounds, non-overlapping bit ranges, identifier validity,
       and reset-value bit-width capacity).
    4. Emits the validated JSON descriptor only if all checks pass (fail-fast
       behavior: zero partial/invalid files are written on error).
"""

from datetime import datetime
import json
import re
import sys
from pathlib import Path
from typing import Any, TypedDict

import yaml


class TemplateInfo(TypedDict):
  """Metadata header extracted from the `info` block of a CSR JSON template."""

  name: str
  author: str
  version: str
  last_edit: str
  first_edit: str
  description: str


# Primitive scalar type tokens supported in the JSON template DSL.
PRIMITIVE_TYPES: set[str] = {"str", "str[]", "code", "int", "bool"}

# Ensures CSR and bitfield names can be emitted directly as valid C/Rust symbols.
VALID_IDENTIFIER_RE: re.Pattern[str] = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")

# Enforces canonical hexadecimal address representation (`0x` prefix + hex digits).
HEX_ADDR_RE: re.Pattern[str] = re.compile(r"^0x[0-9A-Fa-f]+$")

# Matches single bit indices (e.g., `31`) or inclusive MSB-LSB ranges (e.g., `30-0`).
BIT_RANGE_RE: re.Pattern[str] = re.compile(r"^(\d+)(?:-(\d+))?$")

# Matches Verilog-style sized literals used in UDB (e.g., `2'b11`, `32'h0000_0000`).
BIT_LITERAL_RE: re.Pattern[str] = re.compile(r"^(\d+)'([bhd])([0-9a-fA-F_]+)$")

# Matches embedded Ruby (ERB) template directives in UDB AsciiDoc prose.
ERB_TAG_RE: re.Pattern[str] = re.compile(r"<%[-=]?\s*.*?\s*-?%>", re.DOTALL)

# Bitfield access kinds that allow software mutation of register state.
WRITABLE_FIELD_KINDS: set[str] = {"RW", "RW-R", "RW-H", "RW-RH", "WLRL", "WARL"}

# Normalizes shorthand UDB access-type spellings into the hyphenated template enum.
TYPE_KIND_ALIASES: dict[str, str] = {
    "RWR": "RW-R",
    "RWH": "RW-H",
    "RWRH": "RW-RH",
    "ROH": "RO-H",
}


class TemplateValidationError(Exception):
  """Raised when template structure, schema validation, or static CSR checks fail."""


def normalize_text_block(text: str) -> str:
  """Normalizes line endings and trims trailing whitespace per line deterministically.

  Why:
    YAML descriptions and UDB IDL code snippets may come from different OS line
    endings (CRLF vs. LF) or contain trailing spaces. Normalizing them ensures
    identical string payloads across host environments.

  Args:
    text: Raw string extracted from YAML or code hooks.

  Returns:
    Deterministic string using LF (`\\n`) line endings without trailing spaces on
    individual lines.
  """
  normalized = text.replace("\r\n", "\n").replace("\r", "\n")
  lines = [line.rstrip() for line in normalized.split("\n")]
  return "\n".join(lines).strip()


def clean_asciidoc_prose(text: str) -> str:
  """Removes raw ERB template directives and normalizes whitespace.

  Args:
    text: Raw AsciiDoc prose extracted from YAML.

  Returns:
    Normalized prose with ERB template directives stripped.
  """
  without_erb = ERB_TAG_RE.sub("", text)
  return normalize_text_block(without_erb)


def verify_file(file_path: Path) -> bool:
  """Verifies that a path exists and points to a regular file.

  Args:
    file_path: Candidate filesystem path.

  Returns:
    True if `file_path` is an existing regular file, False otherwise.
  """
  return file_path.is_file()


def read_csr_template_header(template_path: Path) -> TemplateInfo:
  """Reads metadata from the `info` section of a CSR JSON template.

  Why:
    Template provenance (author, version, edit dates) is logged during CLI
    execution for traceability without polluting the generated CSR output.

  Args:
    template_path: Path to the JSON template file.

  Returns:
    Normalized `TemplateInfo` dictionary.

  Raises:
    TemplateValidationError: If the root JSON is not an object.
  """
  data = json.loads(template_path.read_text(encoding="utf-8"))
  if not isinstance(data, dict):
    raise TemplateValidationError(
        f"Invalid template root in '{template_path}': expected JSON object."
    )
  raw_info = data.get("info", {})
  if not isinstance(raw_info, dict):
    raw_info = {}

  return {
      "name": str(raw_info.get("name", "")),
      "author": str(raw_info.get("author", "")),
      "version": str(raw_info.get("version", "")),
      "last_edit": str(raw_info.get("last-edit", "")),
      "first_edit": str(raw_info.get("first-edit", "")),
      "description": str(raw_info.get("description", "")),
  }


def parse_template_node(node: Any, path: str = "template") -> dict[str, Any]:
  """Recursively parses a template node into an explicit AST dictionary.

  Why:
    Instead of hardcoding expected JSON keys inside the validator, parsing the
    template file dynamically makes `csr_template.json` the single source of
    truth for structure, nullability, enum values, and recursive subtrees.

  Args:
    node: Raw JSON value from the `template` section.
    path: Dot/bracket path identifying the current node in the template tree.

  Returns:
    Parsed schema node with `kind` (`object`, `list`, `scalar`, `reference`, or
    `literal`) and `path`.
  """
  if isinstance(node, dict):
    properties: dict[str, Any] = {}
    dynamic_properties: dict[str, Any] = {}

    for key, value in node.items():
      key_str = str(key)
      child_path = f"{path}.{key_str}"
      parsed_child = parse_template_node(value, child_path)

      # Keys enclosed in `<...>` represent dynamic maps (e.g., `<field_name>`),
      # where keys are user/YAML identifiers rather than fixed schema names.
      if key_str.startswith("<") and key_str.endswith(">"):
        dynamic_properties[key_str] = parsed_child
      else:
        properties[key_str] = parsed_child

    return {
        "kind": "object",
        "path": path,
        "properties": properties,
        "dynamic_properties": dynamic_properties,
    }

  if isinstance(node, list):
    # Lists in the template define homogeneous element schemas (e.g., `[ { ... } ]`).
    return {
        "kind": "list",
        "path": path,
        "items": [
            parse_template_node(item, f"{path}[{idx}]")
            for idx, item in enumerate(node)
        ],
    }

  if isinstance(node, str):
    raw = node.strip()
    # String values wrapped in `<...>` denote back-references to an enclosing
    # schema object (used for recursive `defined-by` condition trees).
    if raw.startswith("<") and raw.endswith(">"):
      return {
          "kind": "reference",
          "path": path,
          "target": raw.strip("<>"),
          "raw": raw,
      }

    # Pipe-delimited strings encode union types and literal enums
    # (e.g., `"0x... | null"`, `"M | S | U | VS"`, `"int | null"`).
    options = [part.strip() for part in raw.split("|")]
    return {
        "kind": "scalar",
        "path": path,
        "options": options,
        "nullable": "null" in options,
        "raw": raw,
    }

  return {
      "kind": "literal",
      "path": path,
      "value": node,
  }


def read_csr_template_body(template_path: Path) -> dict[str, Any]:
  """Reads and parses the `template` section of a CSR JSON template file.

  Args:
    template_path: Path to the JSON template file.

  Returns:
    Root parsed node for `template`.

  Raises:
    TemplateValidationError: If `template` is missing, not a dict, or empty.
  """
  data = json.loads(template_path.read_text(encoding="utf-8"))
  if not isinstance(data, dict):
    raise TemplateValidationError(
        f"Invalid template root in '{template_path}': expected JSON object."
    )
  raw_template = data.get("template")
  if not isinstance(raw_template, dict) or not raw_template:
    raise TemplateValidationError(
        "Invalid 'template' section: expected a non-empty JSON object."
    )
  return parse_template_node(raw_template, "template")


def flatten_template_nodes(node: dict[str, Any]) -> list[dict[str, Any]]:
  """Flattens a parsed template tree in deterministic pre-order traversal.

  Why:
    Produces a linear audit trail of every schema node and constraint rule for
    diagnostic inspection before processing YAML inputs.

  Args:
    node: Root or intermediate parsed template node.

  Returns:
    Ordered list of all template nodes including nested sub-objects and lists.
  """
  nodes = [node]
  kind = node.get("kind")

  if kind == "object":
    for child in node.get("properties", {}).values():
      nodes.extend(flatten_template_nodes(child))
    for child in node.get("dynamic_properties", {}).values():
      nodes.extend(flatten_template_nodes(child))
  elif kind == "list":
    for item in node.get("items", []):
      nodes.extend(flatten_template_nodes(item))

  return nodes


def validate_template_definition(
    node: dict[str, Any],
    schema_stack: list[dict[str, Any]] | None = None,
) -> None:
  """Statically validates the structural integrity of the parsed template schema.

  Why:
    A malformed template could silently accept invalid YAML data or loop
    infinitely on unresolvable references. Validating the schema AST upfront
    guarantees sound validation semantics.

  Checks performed:
    - Rejects empty object schemas.
    - Rejects mixing fixed keys and `<dynamic>` keys in the same object.
    - Rejects multiple `<dynamic>` keys in the same object (ambiguous mapping).
    - Rejects empty list schemas.
    - Rejects empty or duplicate union options in scalar rules.
    - Verifies that every `<reference>` resolves to an ancestor object node.

  Args:
    node: Parsed template node to validate.
    schema_stack: Ancestor object nodes used to resolve `<...>` references.

  Raises:
    TemplateValidationError: If any template structural rule is violated.
  """
  stack = schema_stack or []
  kind = node.get("kind")
  path = node.get("path", "<unknown>")

  if kind == "object":
    props = node.get("properties", {})
    dyn_props = node.get("dynamic_properties", {})
    if not props and not dyn_props:
      raise TemplateValidationError(
          f"Template static error at '{path}': empty object schema is not allowed."
      )
    if props and dyn_props:
      raise TemplateValidationError(
          f"Template static error at '{path}': object cannot mix static and dynamic placeholder keys."
      )
    if len(dyn_props) > 1:
      raise TemplateValidationError(
          f"Template static error at '{path}': multiple dynamic placeholder keys are ambiguous."
      )
    next_stack = [*stack, node]
    for child in props.values():
      validate_template_definition(child, next_stack)
    for child in dyn_props.values():
      validate_template_definition(child, next_stack)

  elif kind == "list":
    items = node.get("items", [])
    if not items:
      raise TemplateValidationError(
          f"Template static error at '{path}': list schema must declare an item schema."
      )
    next_stack = [*stack, node]
    for item in items:
      validate_template_definition(item, next_stack)

  elif kind == "scalar":
    options = node.get("options", [])
    if not options or any(opt == "" for opt in options):
      raise TemplateValidationError(
          f"Template static error at '{path}': empty option in scalar definition '{node.get('raw')}'."
      )
    if len(set(options)) != len(options):
      raise TemplateValidationError(
          f"Template static error at '{path}': duplicate options in '{node.get('raw')}'."
      )

  elif kind == "reference":
    resolve_reference(node["target"], stack)


def load_yaml_file(yaml_path: Path) -> dict[str, Any]:
  """Loads a UDB CSR YAML file, extracting raw YAML if saved as a GitHub HTML page.

  Why:
    Files downloaded directly from GitHub blob URLs in a browser may contain the
    HTML wrapper with embedded `rawLines` JSON rather than plain YAML text.
    Supporting both prevents manual copy-paste errors.

  Args:
    yaml_path: Path to the input `.yaml` (or GitHub-saved `.html`/`.yaml`) file.

  Returns:
    Parsed YAML root mapping.

  Raises:
    ValueError: If GitHub embedded JSON is missing or the YAML root is not a mapping.
  """
  text = yaml_path.read_text(encoding="utf-8")
  if text.lstrip().startswith("<!DOCTYPE html>"):
    match = re.search(
        r'<script type="application/json" data-target="react-app\.embeddedData">(.*?)</script>',
        text,
        re.DOTALL,
    )
    if not match:
      raise ValueError(f"Embedded YAML payload not found in '{yaml_path}'.")
    blob = json.loads(match.group(1))
    raw_lines = blob["payload"]["codeViewBlobLayoutRoute.StyledBlob"]["rawLines"]
    text = "\n".join(raw_lines)

  data = yaml.safe_load(text)
  if not isinstance(data, dict):
    raise ValueError(f"Invalid YAML root in '{yaml_path}': expected a mapping.")
  return data


def format_hex_str(value: Any) -> str | None:
  """Formats integer or string CSR addresses into canonical uppercase hex (`0xNNN`).

  Why:
    YAML parsers decode unquoted `0x342` as Python `int` (`834`). Converting back
    to zero-padded 3-digit uppercase hex (`0x342`) ensures uniform formatting.

  Args:
    value: Address value from YAML (`int`, `str`, or `None`).

  Returns:
    Canonical hex string or `None` if `value` is `None`.
  """
  if value is None:
    return None
  if isinstance(value, int) and not isinstance(value, bool):
    return f"0x{value:03X}"
  return str(value).strip()


def normalize_defined_by(node: Any) -> dict[str, Any]:
  """Normalizes UDB `definedBy` expressions into a canonical boolean/XLEN tree.

  Why:
    In `riscv-unified-db`, `definedBy` appears in many syntactic forms:
      - omitted (`None`)
      - bare extension string (`"Sm"`)
      - single extension mapping (`{extension: {name: "S", version: ">=1.12"}}`)
      - XLEN-gated mapping (`{xlen: 64, extension: {name: "H"}}`)
      - boolean combinators (`allOf`, `anyOf`, `oneOf`, `not`)
    Normalizing all variants into a single recursive AST node
    (`{op, xlen, extensions, conditions}`) simplifies both static XLEN
    reachability checks and C `#if` preprocessor generation downstream.

  Args:
    node: Raw `definedBy` structure from YAML (`None`, `str`, or `dict`).

  Returns:
    Canonical dictionary with keys `op`, `xlen`, `extensions`, and `conditions`.

  Raises:
    TemplateValidationError: If `definedBy` has an unsupported structure.
  """
  if node is None:
    return {
        "op": "none",
        "xlen": None,
        "extensions": [],
        "conditions": [],
    }

  if isinstance(node, str):
    return {
        "op": "leaf",
        "xlen": None,
        "extensions": [{"name": node.strip(), "version": None}],
        "conditions": [],
    }

  if not isinstance(node, dict):
    raise TemplateValidationError(
        f"Invalid 'definedBy' YAML structure: expected dict or str, got {type(node).__name__}."
    )

  # Handle N-ary boolean combinators (`allOf`, `anyOf`, `oneOf`).
  for op in ("allOf", "anyOf", "oneOf"):
    if op in node:
      items = node[op] or []
      return {
          "op": op,
          "xlen": int(node["xlen"]) if node.get("xlen") is not None else None,
          "extensions": [],
          "conditions": [normalize_defined_by(item) for item in items],
      }

  # Handle unary negation (`not`).
  if "not" in node:
    return {
        "op": "not",
        "xlen": int(node["xlen"]) if node.get("xlen") is not None else None,
        "extensions": [],
        "conditions": [normalize_defined_by(node["not"])],
    }

  xlen = int(node["xlen"]) if node.get("xlen") is not None else None
  extensions: list[dict[str, Any]] = []
  conditions: list[dict[str, Any]] = []
  op_kind = "leaf"

  if "extension" in node:
    ext = node["extension"]
    if isinstance(ext, str):
      extensions.append({"name": ext.strip(), "version": None})
    elif isinstance(ext, list):
      # A list under `extension:` implies conjunction (`allOf`) of all listed items.
      op_kind = "allOf"
      conditions = [normalize_defined_by(item) for item in ext]
    elif isinstance(ext, dict):
      if "name" in ext:
        ver = str(ext["version"]).strip() if ext.get("version") is not None else None
        extensions.append({"name": str(ext["name"]).strip(), "version": ver})
      else:
        # Nested boolean expression inside `extension:` (e.g., `extension: {anyOf: [...]}`).
        nested = normalize_defined_by(ext)
        if xlen is None:
          return nested
        # Preserve outer `xlen` constraint alongside nested expression via `allOf`.
        op_kind = "allOf"
        conditions = [
            {"op": "leaf", "xlen": xlen, "extensions": [], "conditions": []},
            nested,
        ]
        xlen = None
  elif "name" in node:
    ver = str(node["version"]).strip() if node.get("version") is not None else None
    extensions.append({"name": str(node["name"]).strip(), "version": ver})

  return {
      "op": op_kind,
      "xlen": xlen,
      "extensions": extensions,
      "conditions": conditions,
  }


def normalize_field_type(yaml_field: dict[str, Any]) -> dict[str, Any] | None:
  """Normalizes static `type` or dynamic `type()` IDL blocks for a CSR field.

  Why:
    UDB encodes architectural access behavior either as a static string (`type: RW-RH`)
    or as a runtime/configuration-dependent IDL function (`type(): ...`). Wrapping
    both into `{kind, value}` lets downstream generators distinguish static
    bitmask rules from dynamic behavior.

  Args:
    yaml_field: Mapping representing a single CSR bitfield in YAML.

  Returns:
    Dictionary with `kind` and `value`, or `None` if neither is present.
  """
  if "type()" in yaml_field and yaml_field["type()"] is not None:
    return {
        "kind": "DYNAMIC",
        "value": normalize_text_block(str(yaml_field["type()"])),
    }

  if "type" in yaml_field and yaml_field["type"] is not None:
    raw_type = str(yaml_field["type"]).strip()
    upper_type = raw_type.upper()
    canonical_kind = TYPE_KIND_ALIASES.get(upper_type, upper_type)
    return {
        "kind": canonical_kind,
        "value": raw_type,
    }

  return None


def normalize_reset_value(yaml_field: dict[str, Any]) -> dict[str, Any]:
  """Normalizes integer, bit-literal, symbolic, or dynamic reset values.

  Why:
    UDB expresses field reset states in four distinct ways: absent (`none`),
    integer (`0`), Verilog sized literal (`2'b11`), symbolic architectural constant
    (`UNDEFINED_LEGAL`), or IDL function (`reset_value()`). Explicitly tagging
    `kind` prevents misinterpreting symbolic strings or sized literals as plain integers.

  Args:
    yaml_field: Mapping representing a single CSR bitfield in YAML.

  Returns:
    Canonical reset-value descriptor (`kind` and `value`).
  """
  if "reset_value()" in yaml_field and yaml_field["reset_value()"] is not None:
    return {
        "kind": "dynamic",
        "value": normalize_text_block(str(yaml_field["reset_value()"])),
    }

  if "reset_value" not in yaml_field or yaml_field["reset_value"] is None:
    return {
        "kind": "none",
        "value": None,
    }

  val = yaml_field["reset_value"]
  if isinstance(val, int) and not isinstance(val, bool):
    return {
        "kind": "int",
        "value": val,
    }

  val_str = str(val).strip()
  if val_str.isdigit():
    return {
        "kind": "int",
        "value": int(val_str),
    }

  if BIT_LITERAL_RE.match(val_str):
    return {
        "kind": "bit-literal",
        "value": val_str,
    }

  return {
      "kind": "symbolic",
      "value": val_str,
  }


def format_location_value(raw: Any) -> str | None:
  """Normalizes a bit location or list of bit ranges into a canonical string.

  Why:
    In UDB YAML, single-bit locations may be parsed as `int` (`31`), ranges as
    `str` (`"30-0"`), and discontiguous fields as `list` (`["31-28", "20-0"]`).
    Converting all forms into a single comma-delimited string satisfies the
    template scalar type while preserving multi-segment bit ranges.

  Args:
    raw: Raw location value from YAML (`int`, `str`, `list`, or `None`).

  Returns:
    Comma-separated range string or `None` if `raw` is `None`.
  """
  if raw is None:
    return None
  if isinstance(raw, list):
    return ", ".join(str(item).strip() for item in raw)
  return str(raw).strip()


def _field_sort_key(field_entry: tuple[str, dict[str, Any]]) -> tuple[int, int, str]:
  """Computes a deterministic sort key `(lsb, msb, name)` for CSR bitfields.

  Why:
    Ordering bitfields consistently from LSB to MSB ensures deterministic JSON
    output and predictable C struct / bitmask emission regardless of YAML key order.
  """
  fname, fdata = field_entry
  loc_candidate = (
      fdata.get("location")
      or fdata.get("rv32-location")
      or fdata.get("rv64-location")
      or fdata.get("rv128-location")
  )
  if loc_candidate:
    first_seg = str(loc_candidate).split(",")[0].strip()
    match = BIT_RANGE_RE.match(first_seg)
    if match:
      msb = int(match.group(1))
      lsb = int(match.group(2)) if match.group(2) is not None else msb
      return (lsb, msb, fname)
  # Alias or location-less fields without a numeric bit range sort deterministically at the end.
  return (1 << 30, 1 << 30, fname)


def sort_fields_deterministically(fields: dict[str, Any]) -> dict[str, Any]:
  """Returns a new dictionary of bitfields ordered deterministically by bit position.

  Args:
    fields: Mapping of field names to reconstructed field objects.

  Returns:
    Ordered dictionary sorted by ascending LSB, ascending MSB, then field name.
  """
  sorted_items = sorted(fields.items(), key=_field_sort_key)
  return {fname: fdata for fname, fdata in sorted_items}


def extract_yaml_value(
    template_key: str,
    yaml_obj: dict[str, Any],
    field_schema: dict[str, Any],
) -> Any:
  """Extracts and normalizes a single template property from a YAML mapping.

  Why:
    Bridges naming and structural differences between UDB YAML (`snake_case`,
    `long_name`, `location_rv32`, `sw_write(csr_value)`) and the canonical JSON
    template (`kebab-case`, `full-name`, `rv32-location`, `sw-write(csr-value)`).

  Args:
    template_key: Property name defined in the template schema.
    yaml_obj: Source YAML dictionary (either CSR root or field mapping).
    field_schema: Parsed schema node corresponding to `template_key`.

  Returns:
    Normalized value ready for schema validation, or `None` when absent.
  """
  snake_key = template_key.replace("-", "_")

  if template_key == "full-name":
    raw = yaml_obj.get("long_name", yaml_obj.get("full-name"))
    return clean_asciidoc_prose(str(raw)) if raw is not None else None

  if template_key in ("address", "indirect-address", "virtual-address"):
    raw = yaml_obj.get(snake_key, yaml_obj.get(template_key))
    return format_hex_str(raw)

  if template_key == "indirect-slot":
    return yaml_obj.get("indirect_slot", yaml_obj.get("indirect-slot"))

  if template_key == "priv-mode":
    raw = yaml_obj.get("priv_mode", yaml_obj.get("priv-mode"))
    return str(raw).strip() if raw is not None else None

  if template_key == "length":
    raw = yaml_obj.get("length")
    return str(raw).strip() if raw is not None else None

  if template_key == "defined-by":
    return normalize_defined_by(yaml_obj.get("definedBy", yaml_obj.get("defined-by")))

  if template_key == "sw-read":
    for candidate in ("sw_read()", "sw_read", "sw-read"):
      if candidate in yaml_obj and yaml_obj[candidate] is not None:
        return normalize_text_block(str(yaml_obj[candidate]))
    return None

  if template_key in ("sw-write", "sw-write(csr-value)"):
    for candidate in ("sw_write(csr_value)", "sw_write()", "sw_write", template_key):
      if candidate in yaml_obj and yaml_obj[candidate] is not None:
        return normalize_text_block(str(yaml_obj[candidate]))
    return None

  if template_key in ("location", "rv32-location", "rv64-location", "rv128-location"):
    yaml_loc_key = (
        "location"
        if template_key == "location"
        else f"location_{template_key.split('-')[0]}"
    )
    raw = yaml_obj.get(yaml_loc_key, yaml_obj.get(template_key))
    return format_location_value(raw)

  if template_key == "type" and field_schema.get("kind") == "object":
    return normalize_field_type(yaml_obj)

  if template_key == "reset-value" and field_schema.get("kind") == "object":
    return normalize_reset_value(yaml_obj)

  if template_key == "fields" and field_schema.get("kind") == "object":
    raw_fields = yaml_obj.get("fields")
    if raw_fields is None:
      return {}
    if not isinstance(raw_fields, dict):
      raise TemplateValidationError(
          f"Invalid 'fields' in YAML: expected mapping, got {type(raw_fields).__name__}."
      )

    dyn_props = field_schema.get("dynamic_properties", {})
    if not dyn_props:
      raise TemplateValidationError(
          "Template 'fields' object does not define a '<field_name>' placeholder."
      )
    field_item_schema = next(iter(dyn_props.values()))

    built_fields: dict[str, Any] = {}
    for fname, fdata in raw_fields.items():
      if not isinstance(fdata, dict):
        raise TemplateValidationError(
            f"Invalid field '{fname}' in YAML: expected mapping, got {type(fdata).__name__}."
        )
      built_fields[str(fname)] = build_object_from_schema(fdata, field_item_schema)
    return sort_fields_deterministically(built_fields)

  raw = yaml_obj.get(template_key, yaml_obj.get(snake_key))
  if raw is None:
    return None
  if isinstance(raw, str):
    if template_key == "description":
      return clean_asciidoc_prose(raw)
    return normalize_text_block(raw)
  return raw


def build_object_from_schema(
    yaml_obj: dict[str, Any],
    object_schema: dict[str, Any],
) -> dict[str, Any]:
  """Builds a JSON object strictly following the keys declared in `object_schema`.

  Why:
    Iterating over `object_schema["properties"]` guarantees that every generated
    JSON object contains all required keys in the exact order defined by the
    template, setting absent optional properties explicitly to `None` (`null`).

  Args:
    yaml_obj: Source YAML dictionary.
    object_schema: Parsed template `object` node.

  Returns:
    Dictionary containing every key in `object_schema["properties"]`.
  """
  result: dict[str, Any] = {}
  for prop_key, prop_schema in object_schema.get("properties", {}).items():
    result[prop_key] = extract_yaml_value(prop_key, yaml_obj, prop_schema)
  return result


def resolve_reference(
    target: str,
    schema_stack: list[dict[str, Any]],
) -> dict[str, Any]:
  """Resolves a `<...>` reference node against ancestor object schemas.

  Args:
    target: Reference target label inside `<...>`.
    schema_stack: Stack of enclosing schema nodes from root to current node.

  Returns:
    Matching ancestor `object` schema node.

  Raises:
    TemplateValidationError: If no matching object schema is found in `schema_stack`.
  """
  tokens = [tok for tok in target.lower().split() if tok not in ("recursive", "node")]
  for ancestor in reversed(schema_stack):
    if ancestor.get("kind") == "object":
      last_segment = ancestor.get("path", "").rsplit(".", 1)[-1].lower()
      if last_segment in tokens or any(tok in last_segment for tok in tokens):
        return ancestor
  raise TemplateValidationError(
      f"Unresolved template reference '<{target}>' in schema stack."
  )


def validate_against_schema(
    value: Any,
    schema_node: dict[str, Any],
    schema_stack: list[dict[str, Any]],
    instance_path: str,
) -> None:
  """Recursively validates a generated value against its parsed template schema.

  Why:
    Guarantees structural and type conformance between the reconstructed CSR
    dictionary and `csr_template.json` before architectural invariant checks run.

  Args:
    value: Generated value to validate.
    schema_node: Parsed template node defining allowed types/enums/structure.
    schema_stack: Enclosing schema nodes for recursive reference resolution.
    instance_path: Human-readable path for error reporting.

  Raises:
    TemplateValidationError: If `value` violates types, nullability, enums, or keys.
  """
  kind = schema_node.get("kind")

  if kind == "reference":
    resolved = resolve_reference(schema_node["target"], schema_stack)
    validate_against_schema(value, resolved, schema_stack, instance_path)
    return

  if kind == "object":
    if not isinstance(value, dict):
      raise TemplateValidationError(
          f"Validation error at '{instance_path}': expected JSON object, got "
          f"{'null' if value is None else type(value).__name__}."
      )

    props = schema_node.get("properties", {})
    dyn_props = schema_node.get("dynamic_properties", {})
    next_stack = [*schema_stack, schema_node]

    if props and not dyn_props:
      missing = set(props.keys()) - set(value.keys())
      if missing:
        raise TemplateValidationError(
            f"Validation error at '{instance_path}': missing required keys {sorted(missing)}."
        )
      extra = set(value.keys()) - set(props.keys())
      if extra:
        raise TemplateValidationError(
            f"Validation error at '{instance_path}': unexpected keys {sorted(extra)}."
        )
      for key, sub_schema in props.items():
        validate_against_schema(
            value[key], sub_schema, next_stack, f"{instance_path}.{key}"
        )
    elif dyn_props:
      dyn_schema = next(iter(dyn_props.values()))
      for dyn_key, dyn_val in value.items():
        validate_against_schema(
            dyn_val, dyn_schema, next_stack, f"{instance_path}.{dyn_key}"
        )
    return

  if kind == "list":
    if not isinstance(value, list):
      raise TemplateValidationError(
          f"Validation error at '{instance_path}': expected list, got "
          f"{'null' if value is None else type(value).__name__}."
      )
    items = schema_node.get("items", [])
    if items:
      item_schema = items[0]
      next_stack = [*schema_stack, schema_node]
      for idx, elem in enumerate(value):
        validate_against_schema(
            elem, item_schema, next_stack, f"{instance_path}[{idx}]"
        )
    return

  if kind == "scalar":
    options: list[str] = schema_node["options"]
    nullable: bool = schema_node["nullable"]

    if value is None:
      if not nullable:
        raise TemplateValidationError(
            f"Validation error at '{instance_path}': value cannot be null "
            f"(allowed: '{schema_node['raw']}')."
        )
      return

    non_null_opts = [opt for opt in options if opt != "null"]
    has_literal_enums = any(opt not in PRIMITIVE_TYPES for opt in non_null_opts)

    for opt in non_null_opts:
      if opt in PRIMITIVE_TYPES:
        if opt in ("str", "code") and isinstance(value, str):
          return
        if opt == "str[]" and isinstance(value, list) and all(isinstance(item, str) for item in value):
          return
        # Note: in Python `isinstance(True, int)` is True; explicitly exclude `bool`.
        if opt == "int" and isinstance(value, int) and not isinstance(value, bool):
          return
        if opt == "bool" and isinstance(value, bool):
          return
        # When primitive keywords appear alongside literal options (e.g., "int | symbolic"),
        # also allow exact string match for the literal option name itself.
        if has_literal_enums and not isinstance(value, bool) and str(value) == opt:
          return
      else:
        if not isinstance(value, bool) and str(value) == opt:
          return

    raise TemplateValidationError(
        f"Validation error at '{instance_path}': invalid value {value!r} "
        f"(allowed: '{schema_node['raw']}')."
    )

  if kind == "literal":
    if value != schema_node.get("value"):
      raise TemplateValidationError(
          f"Validation error at '{instance_path}': expected literal "
          f"{schema_node.get('value')!r}, got {value!r}."
      )


def validate_defined_by_semantics(node: dict[str, Any], path: str) -> None:
  """Statically checks logical invariants of a normalized `defined-by` tree.

  Why:
    Schema validation checks field types, whereas this pass verifies boolean
    operator arity (`not` has 1 operand; `allOf`/`anyOf`/`oneOf` have >= 1;
    `leaf` has an extension or XLEN; `none` is empty) and valid XLEN values.

  Args:
    node: Normalized `defined-by` dictionary.
    path: Path string used in diagnostic messages.

  Raises:
    TemplateValidationError: If XLEN or operator/condition arity is invalid.
  """
  op = node.get("op")
  xlen = node.get("xlen")
  exts = node.get("extensions", [])
  conds = node.get("conditions", [])

  if xlen is not None and xlen not in (32, 64, 128):
    raise TemplateValidationError(
        f"Static error at '{path}.xlen': unsupported XLEN {xlen} (expected 32, 64, or 128)."
    )

  if op == "none":
    if xlen is not None or exts or conds:
      raise TemplateValidationError(
          f"Static error at '{path}': 'none' defined-by node cannot contain xlen, extensions, or conditions."
      )
  elif op == "leaf":
    if xlen is None and not exts:
      raise TemplateValidationError(
          f"Static error at '{path}': 'leaf' defined-by node must specify an extension or xlen."
      )
    if conds:
      raise TemplateValidationError(
          f"Static error at '{path}': 'leaf' defined-by node cannot contain nested conditions."
      )
  elif op in ("allOf", "anyOf", "oneOf"):
    if not conds:
      raise TemplateValidationError(
          f"Static error at '{path}': '{op}' defined-by node must have at least one condition."
      )
  elif op == "not":
    if len(conds) != 1:
      raise TemplateValidationError(
          f"Static error at '{path}': 'not' defined-by node must have exactly 1 condition, got {len(conds)}."
      )

  for idx, ext in enumerate(exts):
    if not ext.get("name", "").strip():
      raise TemplateValidationError(
          f"Static error at '{path}.extensions[{idx}].name': extension name cannot be empty."
      )

  for idx, child in enumerate(conds):
    validate_defined_by_semantics(child, f"{path}.conditions[{idx}]")


def defined_by_allows_xlen(node: dict[str, Any], xlen: int) -> bool:
  """Checks whether a `defined-by` tree is compatible with a target `xlen`.

  Why:
    Some CSRs or fields exist exclusively on RV32 or RV64 (e.g., `mstatush` on
    RV32, or `SXL`/`UXL` fields on RV64). Evaluating XLEN compatibility prevents
    false-positive bit-width errors when checking `rv64-location` or `rv32-location`.

  Args:
    node: Normalized `defined-by` node.
    xlen: Target bit width (`32`, `64`, or `128`).

  Returns:
    True if `xlen` is permitted by `node`, False if explicitly excluded.
  """
  op = node.get("op", "none")
  node_xlen = node.get("xlen")
  conds = node.get("conditions", [])

  if node_xlen is not None and node_xlen != xlen:
    return False

  if op in ("none", "leaf"):
    return True
  if op == "allOf":
    return all(defined_by_allows_xlen(c, xlen) for c in conds)
  if op in ("anyOf", "oneOf"):
    return any(defined_by_allows_xlen(c, xlen) for c in conds)
  if op == "not" and conds:
    child = conds[0]
    if child.get("xlen") is not None and not child.get("extensions") and not child.get("conditions"):
      return child["xlen"] != xlen
    return True
  return True


def parse_location_ranges(loc_str: str, path: str) -> list[tuple[int, int]]:
  """Parses a bit location string into validated `(msb, lsb)` bit tuples.

  Args:
    loc_str: Bit specification string such as `'31'`, `'30-0'`, or `'31-28,20-0'`.
    path: Path string used in error diagnostics.

  Returns:
    List of `(msb, lsb)` pairs with `msb >= lsb >= 0`.

  Raises:
    TemplateValidationError: If syntax is malformed or `msb < lsb`.
  """
  ranges: list[tuple[int, int]] = []
  segments = [seg.strip() for seg in loc_str.split(",")]
  if not segments or any(seg == "" for seg in segments):
    raise TemplateValidationError(
        f"Static error at '{path}': malformed empty segment in location '{loc_str}'."
    )

  for seg in segments:
    match = BIT_RANGE_RE.match(seg)
    if not match:
      raise TemplateValidationError(
          f"Static error at '{path}': invalid bit range syntax '{seg}' in '{loc_str}'."
      )
    msb = int(match.group(1))
    lsb = int(match.group(2)) if match.group(2) is not None else msb
    if msb < lsb:
      raise TemplateValidationError(
          f"Static error at '{path}': inverted bit range '{seg}' (MSB {msb} < LSB {lsb})."
      )
    ranges.append((msb, lsb))

  return ranges


def validate_hex_csr_address(addr_str: str, path: str) -> int:
  """Validates hexadecimal CSR address syntax and 12-bit architectural range.

  Why:
    RISC-V CSR instructions (`CSRRW`, `CSRRS`, `CSRRC`) encode the CSR address in
    a 12-bit immediate field (`inst[31:20]`), restricting valid addresses to
    `0x000..0xFFF`.

  Args:
    addr_str: Hexadecimal address string (`0x...`).
    path: Path string used in error diagnostics.

  Returns:
    Integer address in range `0x000..0xFFF`.

  Raises:
    TemplateValidationError: If syntax or range is invalid.
  """
  if not HEX_ADDR_RE.match(addr_str):
    raise TemplateValidationError(
        f"Static error at '{path}': invalid hexadecimal CSR address '{addr_str}'."
    )
  addr_val = int(addr_str, 16)
  if not (0x000 <= addr_val <= 0xFFF):
    raise TemplateValidationError(
        f"Static error at '{path}': CSR address {addr_str} exceeds 12-bit architectural range (0x000..0xFFF)."
    )
  return addr_val


def run_static_generation_checks(
    raw_yaml: dict[str, Any],
    csr: dict[str, Any],
) -> None:
  """Runs static consistency, addressing, bit-geometry, and reset checks.

  Why:
    Schema conformance alone cannot catch hardware modeling defects such as
    overlapping bitfields, bit indices exceeding XLEN, writable fields inside
    read-only CSRs (`0xC00..0xFFF`), or reset literals wider than their field.
    Catching these statically prevents invalid C header generation.

  Checks executed:
    1. Source YAML kind check (`kind == "csr"`).
    2. C/Rust identifier syntax and non-empty metadata checks.
    3. Addressing mode invariants (12-bit hex range, direct vs. indirect mutual
       exclusivity, `indirect-slot` pairing, and RISC-V Privileged Spec
       read-only address encoding `bits[11:10] == 0b11`).
    4. Logical consistency of `defined-by` trees at CSR and field levels.
    5. Case-insensitive field name uniqueness (prevents macro/enum collisions in C).
    6. Read-only CSR vs. writable bitfield access-kind consistency.
    7. Bitfield location exclusivity (`location` vs. `rv*-location`), XLEN
       width bounds (`0 <= lsb <= msb < XLEN`), intra-field duplicate bit check,
       and inter-field bit overlap detection per XLEN.
    8. Reset-value capacity checks for both integer values (`value < 2^width`)
       and Verilog sized bit-literals (`<width>'<base><digits>`).

  Args:
    raw_yaml: Original parsed YAML dictionary.
    csr: Reconstructed CSR object validated against the template schema.

  Raises:
    TemplateValidationError: If any architectural or geometric invariant fails.
  """
  yaml_kind = raw_yaml.get("kind")
  if yaml_kind is not None and str(yaml_kind).strip() != "csr":
    raise TemplateValidationError(
        f"Static error: YAML 'kind' must be 'csr', got '{yaml_kind}'."
    )

  csr_name = csr["name"]
  if not VALID_IDENTIFIER_RE.match(csr_name):
    raise TemplateValidationError(
        f"Static error at '{csr_name}.name': '{csr_name}' is not a valid C/Rust identifier."
    )
  if not csr["full-name"].strip():
    raise TemplateValidationError(
        f"Static error at '{csr_name}.full-name': full name cannot be empty."
    )
  if not csr["description"].strip():
    raise TemplateValidationError(
        f"Static error at '{csr_name}.description': description cannot be empty."
    )

  # 1. Addressing invariants and RISC-V Privileged Spec read-only encoding check.
  addr = csr["address"]
  ind_addr = csr["indirect-address"]
  ind_slot = csr["indirect-slot"]
  virt_addr = csr["virtual-address"]

  if ind_addr is not None and ind_slot is None:
    raise TemplateValidationError(
        f"Static error at '{csr_name}': 'indirect-address' requires a non-null 'indirect-slot'."
    )
  if ind_slot is not None and ind_addr is None:
    raise TemplateValidationError(
        f"Static error at '{csr_name}': 'indirect-slot' cannot be set without 'indirect-address'."
    )
  if ind_slot is not None and ind_slot < 0:
    raise TemplateValidationError(
        f"Static error at '{csr_name}.indirect-slot': slot index must be >= 0, got {ind_slot}."
    )
  if ind_addr is not None and addr is not None:
    raise TemplateValidationError(
        f"Static error at '{csr_name}': CSR cannot specify both direct 'address' and 'indirect-address'."
    )
  if addr is None and ind_addr is None and virt_addr is None and csr["alias"] is None:
    raise TemplateValidationError(
        f"Static error at '{csr_name}': non-alias CSR must declare at least one address."
    )

  for key_name, raw_addr in (
      ("address", addr),
      ("indirect-address", ind_addr),
      ("virtual-address", virt_addr),
  ):
    if raw_addr is not None:
      addr_int = validate_hex_csr_address(raw_addr, f"{csr_name}.{key_name}")
      # RISC-V Privileged Spec (Ch. 2): CSR address bits [11:10] == 0b11 denote
      # standard read-only CSRs (0xC00..0xFFF); any write triggers an illegal instruction.
      if ((addr_int >> 10) & 0x3) == 0x3 and csr["writable"]:
        raise TemplateValidationError(
            f"Static error at '{csr_name}': address {raw_addr} (bits[11:10]=11) is architecturally "
            "read-only, but 'writable' is true."
        )

  # 2. Validate CSR-level `defined-by` condition tree.
  validate_defined_by_semantics(csr["defined-by"], f"{csr_name}.defined-by")

  # 3. Determine active XLEN widths applicable to this CSR.
  length_str = csr["length"]
  if length_str in ("32", "64", "128"):
    fixed_width: int | None = int(length_str)
    active_xlens = [fixed_width]
  else:
    fixed_width = None
    active_xlens = [x for x in (32, 64) if defined_by_allows_xlen(csr["defined-by"], x)]
    if not active_xlens:
      active_xlens = [32, 64]

  # 4. Validate every bitfield's identifier, access compatibility, bit geometry, and reset capacity.
  fields: dict[str, Any] = csr["fields"]
  seen_upper_names: dict[str, str] = {}
  occupied_bits: dict[int, dict[int, tuple[str, dict[str, Any]]]] = {
      32: {},
      64: {},
      128: {},
  }

  for fname, field in fields.items():
    fpath = f"{csr_name}.fields.{fname}"

    if not VALID_IDENTIFIER_RE.match(fname):
      raise TemplateValidationError(
          f"Static error at '{fpath}': field name '{fname}' is not a valid C/Rust identifier."
      )
    upper_fname = fname.upper()
    if upper_fname in seen_upper_names:
      raise TemplateValidationError(
          f"Static error at '{fpath}': case-insensitive field name collision between "
          f"'{seen_upper_names[upper_fname]}' and '{fname}'."
      )
    seen_upper_names[upper_fname] = fname

    validate_defined_by_semantics(field["defined-by"], f"{fpath}.defined-by")

    ftype_kind = field["type"]["kind"]
    if not csr["writable"] and ftype_kind in WRITABLE_FIELD_KINDS:
      raise TemplateValidationError(
          f"Static error at '{fpath}.type.kind': writable field type '{ftype_kind}' "
          f"is incompatible with read-only CSR '{csr_name}'."
      )

    loc_inv = field["location"]
    loc_32 = field["rv32-location"]
    loc_64 = field["rv64-location"]
    loc_128 = field["rv128-location"]

    if loc_inv is not None and any(x is not None for x in (loc_32, loc_64, loc_128)):
      raise TemplateValidationError(
          f"Static error at '{fpath}': field cannot define both invariant 'location' and XLEN-specific locations."
      )
    if (
        loc_inv is None
        and loc_32 is None
        and loc_64 is None
        and loc_128 is None
        and field["alias"] is None
    ):
      raise TemplateValidationError(
          f"Static error at '{fpath}': non-alias field must specify at least one bit location."
      )

    if fixed_width == 32 and (loc_64 is not None or loc_128 is not None):
      raise TemplateValidationError(
          f"Static error at '{fpath}': 32-bit CSR cannot define rv64-location or rv128-location."
      )
    if fixed_width == 64 and loc_128 is not None:
      raise TemplateValidationError(
          f"Static error at '{fpath}': 64-bit CSR cannot define rv128-location."
      )

    if loc_128 is not None and 128 not in active_xlens and fixed_width is None:
      active_xlens.append(128)

    field_widths: list[int] = []
    for xlen in sorted(set(active_xlens)):
      if not defined_by_allows_xlen(csr["defined-by"], xlen):
        continue
      if not defined_by_allows_xlen(field["defined-by"], xlen):
        continue

      xlen_loc = loc_inv if loc_inv is not None else field.get(f"rv{xlen}-location")
      if xlen_loc is None:
        continue

      ranges = parse_location_ranges(xlen_loc, f"{fpath} (RV{xlen})")
      total_width = 0
      field_bits_in_xlen: set[int] = set()

      for msb, lsb in ranges:
        if msb >= xlen or lsb < 0:
          raise TemplateValidationError(
              f"Static error at '{fpath}': bit range [{msb}:{lsb}] exceeds RV{xlen} register width ({xlen} bits)."
          )
        total_width += msb - lsb + 1
        for bit in range(lsb, msb + 1):
          if bit in field_bits_in_xlen:
            raise TemplateValidationError(
                f"Static error at '{fpath}': duplicate bit {bit} within field's own location '{xlen_loc}'."
            )
          field_bits_in_xlen.add(bit)

          if bit in occupied_bits[xlen]:
            other_field, _ = occupied_bits[xlen][bit]
            raise TemplateValidationError(
                f"Static error at '{fpath}': bit {bit} on RV{xlen} overlaps with field '{other_field}'."
            )
          occupied_bits[xlen][bit] = (fname, field["defined-by"])

      field_widths.append(total_width)

    # 5. Validate that integer or sized bit-literal reset values fit within the field's bit width.
    reset_obj = field["reset-value"]
    reset_kind = reset_obj["kind"]
    reset_val = reset_obj["value"]

    if reset_kind == "int":
      if not isinstance(reset_val, int) or reset_val < 0:
        raise TemplateValidationError(
            f"Static error at '{fpath}.reset-value': integer reset value must be >= 0, got {reset_val!r}."
        )
      if field_widths:
        min_w = min(field_widths)
        if reset_val >= (1 << min_w):
          raise TemplateValidationError(
              f"Static error at '{fpath}.reset-value': integer value {reset_val} does not fit "
              f"in {min_w}-bit field '{fname}'."
          )
    elif reset_kind == "bit-literal":
      lit_match = BIT_LITERAL_RE.match(str(reset_val))
      if not lit_match:
        raise TemplateValidationError(
            f"Static error at '{fpath}.reset-value': malformed bit-literal '{reset_val}'."
        )
      lit_width = int(lit_match.group(1))
      lit_base = {"b": 2, "d": 10, "h": 16}[lit_match.group(2)]
      lit_digits = lit_match.group(3).replace("_", "")
      if lit_width <= 0:
        raise TemplateValidationError(
            f"Static error at '{fpath}.reset-value': bit-literal width must be > 0 in '{reset_val}'."
        )
      try:
        parsed_lit_val = int(lit_digits, lit_base)
      except ValueError as exc:
        raise TemplateValidationError(
            f"Static error at '{fpath}.reset-value': invalid digits for base '{lit_match.group(2)}' in '{reset_val}'."
        ) from exc
      if parsed_lit_val >= (1 << lit_width):
        raise TemplateValidationError(
            f"Static error at '{fpath}.reset-value': literal value '{reset_val}' overflows {lit_width} bits."
        )
      if field_widths and all(w != lit_width for w in field_widths):
        raise TemplateValidationError(
            f"Static error at '{fpath}.reset-value': bit-literal width ({lit_width}) does not match "
            f"field '{fname}' width ({field_widths})."
        )


def main() -> None:
  """CLI entry point for generating and validating a CSR JSON descriptor.

  Execution Stages:
    Stage A: CLI argument and filesystem path verification.
    Stage B: Template loading, recursive AST parsing, and template self-validation.
    Stage C: YAML ingestion, canonical object reconstruction, schema validation,
             and static architectural/geometric verification.
    Stage D: Wrapping canonical `csr` payload with generation `info` metadata
             and atomic UTF-8 JSON serialization to `<gen_dir>/<stem>.json`.
  """
  if len(sys.argv) < 4:
    print(
        "Error: please specify the YAML file path, the destination directory,"
        " and the CSR JSON template path.",
        file=sys.stderr,
    )
    sys.exit(1)

  yaml_file = Path(sys.argv[1])
  gen_dir = Path(sys.argv[2])
  csr_template = Path(sys.argv[3])

  # Stage A: Input file verification.
  print(f"Verifying YAML file <{yaml_file}>...")
  if not verify_file(yaml_file):
    print("Error: YAML file not found or invalid!", file=sys.stderr)
    sys.exit(1)

  print(f"Verifying CSR JSON template <{csr_template}>...")
  if not verify_file(csr_template):
    print("Error: CSR JSON template file not found or invalid!", file=sys.stderr)
    sys.exit(1)

  print("All files verified!\n")

  # Stage B: Template AST parsing and static self-validation.
  try:
    template_info = read_csr_template_header(csr_template)
    template_schema = read_csr_template_body(csr_template)
    validate_template_definition(template_schema)
    all_template_nodes = flatten_template_nodes(template_schema)
  except (OSError, ValueError, json.JSONDecodeError, TemplateValidationError) as exc:
    print(f"Error: {exc}", file=sys.stderr)
    sys.exit(1)

  print("--- Template Info ---")
  for key, value in template_info.items():
    print(f"{key}: {value}")
  print("---------------------\n")

  print(f"--- Full Template Structure ({len(all_template_nodes)} nodes) ---")
  for node in all_template_nodes:
    kind = node["kind"]
    path = node["path"]
    if kind == "scalar":
      print(f"[{kind}] {path} -> options={node['options']} (nullable={node['nullable']})")
    elif kind == "reference":
      print(f"[{kind}] {path} -> target='{node['target']}'")
    elif kind == "literal":
      print(f"[{kind}] {path} -> value={node['value']!r}")
    else:
      print(f"[{kind}] {path}")
  print("------------------------------------------------\n")

  gen_dir.mkdir(parents=True, exist_ok=True)
  json_out = gen_dir / f"{yaml_file.stem}.json"

  print(
      f"Generating <{json_out.name}> from <{yaml_file}> using template"
      f" <{csr_template.name}>..."
  )

  # Stage C: YAML extraction, schema conformance check, and architectural invariant checks.
  try:
    raw_yaml = load_yaml_file(yaml_file)
    reconstructed_csr = build_object_from_schema(raw_yaml, template_schema)
    validate_against_schema(
        reconstructed_csr,
        template_schema,
        [template_schema],
        reconstructed_csr.get("name") or yaml_file.stem,
    )
    run_static_generation_checks(raw_yaml, reconstructed_csr)
  except (OSError, ValueError, yaml.YAMLError, TemplateValidationError) as exc:
    print(f"Error: {exc}", file=sys.stderr)
    sys.exit(1)

  # Stage D: Wrap canonical `csr` payload with execution metadata and serialize.
  now = datetime.now()
  output_json = {
      "info": {
          "file-name": json_out.name,
          "csr-name": reconstructed_csr["name"],
          "generated-date": now.strftime("%m/%d/%Y"),
          "generated-time": now.strftime("%H:%M:%S"),
      },
      "csr": reconstructed_csr,
  }

  serialized_json = json.dumps(
      output_json,
      indent=2,
      ensure_ascii=False,
      allow_nan=False,
  )
  json_out.write_text(serialized_json + "\n", encoding="utf-8")
  print(f"Successfully generated and validated <{json_out}>!")


if __name__ == "__main__":
  main()
