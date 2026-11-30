#!/usr/bin/env python3
"""Deterministic RISC-V CSR JSON aggregator and schema validator.

Pipeline Role (Stage 1 of 2):
  Individual CSR JSON descriptors (`*.json`) -> Aggregated `csr.json` bundle

Responsibilities:
  1. Discovers individual canonical CSR JSON files (`{info, csr}`) from a
     directory and/or explicit file list while safely skipping `csr.json`.
  2. Validates schema structure, C identifier safety, 12-bit CSR address bounds,
     architectural read-only encoding (`bits[11:10] == 0b11`), duplicate CSR
     names/addresses, and non-overlapping bitfields across XLEN=32 and XLEN=64.
  3. Sorts CSRs deterministically by architectural address, indirect slot, and
     canonical CSR name.
  4. Writes the aggregated `{info, csrs}` JSON bundle atomically and verifies
     post-write round-trip integrity.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Any

VALID_IDENTIFIER_RE: re.Pattern[str] = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
HEX_ADDR_RE: re.Pattern[str] = re.compile(r"^0x[0-9A-Fa-f]+$")
BIT_RANGE_RE: re.Pattern[str] = re.compile(r"^(\d+)(?:-(\d+))?$")
BIT_LITERAL_RE: re.Pattern[str] = re.compile(r"^(\d+)'([bhd])([0-9a-fA-F_]+)$")

ALLOWED_PRIV_MODES: set[str] = {"M", "S", "VS", "U", "D"}
ALLOWED_LENGTHS: set[str] = {"MXLEN", "SXLEN", "VSXLEN", "UXLEN", "DXLEN", "32", "64", "128"}


class MergeValidationError(Exception):
    """Raised when an input CSR JSON or aggregated bundle fails validation."""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for merging individual CSR JSON files."""
    script_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Merge individual RISC-V CSR JSON files into an aggregated csr.json bundle."
    )
    parser.add_argument(
        "--in-dir",
        dest="in_dir",
        default=str(script_dir),
        help="Directory containing individual CSR .json files (default: script directory)",
    )
    parser.add_argument(
        "--files",
        nargs="*",
        default=None,
        help="Optional explicit list of individual CSR .json files to merge",
    )
    parser.add_argument(
        "--out",
        dest="out_file",
        default=str(script_dir / "csr.json"),
        help="Output aggregated JSON path (default: codegen/csrs/csr.json)",
    )
    parser.add_argument(
        "--csrs",
        dest="csr_filter",
        default=None,
        help="Optional comma-separated list of CSR names to include (e.g. mstatus,mtvec,mepc,mcause)",
    )
    parser.add_argument(
        "--priv",
        dest="priv_filter",
        default=None,
        choices=sorted(ALLOWED_PRIV_MODES),
        help="Optional privilege mode filter (M, S, VS, U, D)",
    )
    parser.add_argument(
        "--exclude",
        nargs="*",
        default=[],
        help="Additional filenames to ignore when scanning --in-dir",
    )
    parser.add_argument(
        "--deterministic",
        action="store_true",
        help="Use deterministic placeholder date/time ('01/01/1970' '00:00:00') for reproducible builds",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Validate input CSR JSONs without writing the output file",
    )
    return parser.parse_args(argv)


def parse_optional_hex(raw: Any, ctx: str) -> int | None:
    """Parse and range-check a 12-bit hexadecimal CSR address."""
    if raw is None:
        return None
    if not isinstance(raw, str) or not HEX_ADDR_RE.match(raw.strip()):
        raise MergeValidationError(f"Invalid hexadecimal address '{raw}' in {ctx}")
    addr = int(raw.strip(), 16)
    if not (0x000 <= addr <= 0xFFF):
        raise MergeValidationError(
            f"CSR address 0x{addr:03X} exceeds 12-bit range (0x000..0xFFF) in {ctx}"
        )
    return addr


def defined_by_allows_xlen(node: dict[str, Any] | None, xlen: int) -> bool:
    """Evaluate whether a `defined-by` AST allows the given `xlen`."""
    if not isinstance(node, dict):
        return True
    op = node.get("op", "none")
    node_xlen = node.get("xlen")
    conds = node.get("conditions") or []

    if node_xlen is not None and int(node_xlen) != xlen:
        return False
    if op in ("none", "leaf"):
        return True
    if op == "allOf":
        return all(defined_by_allows_xlen(c, xlen) for c in conds)
    if op in ("anyOf", "oneOf"):
        return any(defined_by_allows_xlen(c, xlen) for c in conds) if conds else True
    if op == "not" and conds:
        child = conds[0]
        if (
            isinstance(child, dict)
            and child.get("xlen") is not None
            and not child.get("extensions")
            and not child.get("conditions")
        ):
            return int(child["xlen"]) != xlen
    return True


def validate_bit_segments(loc_str: str, xlen: int, ctx: str) -> list[tuple[int, int]]:
    """Validate bit-range syntax and bounds for a given XLEN."""
    raw_segments = [seg.strip() for seg in loc_str.split(",") if seg.strip()]
    if not raw_segments:
        raise MergeValidationError(f"Empty bit location '{loc_str}' in {ctx}")

    segments: list[tuple[int, int]] = []
    seen_bits: set[int] = set()
    for seg in raw_segments:
        match = BIT_RANGE_RE.match(seg)
        if not match:
            raise MergeValidationError(f"Malformed bit range '{seg}' in {ctx}")
        msb = int(match.group(1), 10)
        lsb = int(match.group(2), 10) if match.group(2) is not None else msb
        if lsb < 0 or msb < lsb or msb >= xlen:
            raise MergeValidationError(
                f"Bit range [{msb}:{lsb}] out of bounds for XLEN={xlen} in {ctx}"
            )
        for bit in range(lsb, msb + 1):
            if bit in seen_bits:
                raise MergeValidationError(f"Duplicate bit {bit} in '{loc_str}' ({ctx})")
            seen_bits.add(bit)
        segments.append((msb, lsb))
    return segments


def validate_reset_block(reset_obj: Any, width: int, ctx: str) -> None:
    """Validate field reset-value schema and bit-width constraints."""
    if reset_obj is None:
        return
    if not isinstance(reset_obj, dict):
        raise MergeValidationError(f"Expected object for 'reset-value' in {ctx}")
    kind = reset_obj.get("kind")
    val = reset_obj.get("value")
    if kind == "int":
        if not isinstance(val, int) or isinstance(val, bool):
            raise MergeValidationError(f"Expected integer 'reset-value.value' in {ctx}")
        if val < 0 or val >= (1 << width):
            raise MergeValidationError(
                f"Reset value {val} overflows {width}-bit width in {ctx}"
            )
    elif kind == "bit-literal":
        if not isinstance(val, str) or not BIT_LITERAL_RE.match(val.strip()):
            raise MergeValidationError(f"Invalid bit-literal '{val}' in {ctx}")
        match = BIT_LITERAL_RE.match(val.strip())
        assert match is not None
        lit_width = int(match.group(1), 10)
        if lit_width != width:
            raise MergeValidationError(
                f"Bit-literal width {lit_width} != field width {width} in {ctx}"
            )


def normalize_and_validate_entry(path: Path) -> tuple[str, dict[str, Any], tuple[int, int, str]]:
    """Load, normalize, and validate a single CSR JSON file."""
    with path.open("r", encoding="utf-8") as handle:
        raw_doc = json.load(handle)

    if not isinstance(raw_doc, dict):
        raise MergeValidationError(f"Top-level JSON object expected in '{path}'")

    if "csr" not in raw_doc or not isinstance(raw_doc["csr"], dict):
        raise MergeValidationError(
            f"File '{path}' is not an individual CSR descriptor (missing 'csr' object)"
        )

    csr = raw_doc["csr"]
    raw_info = raw_doc.get("info") if isinstance(raw_doc.get("info"), dict) else {}

    name = csr.get("name")
    if not isinstance(name, str) or not VALID_IDENTIFIER_RE.match(name.strip()):
        raise MergeValidationError(f"Missing or invalid 'csr.name' in '{path}'")
    name = name.strip()

    priv_mode = str(csr.get("priv-mode", "")).strip()
    if priv_mode not in ALLOWED_PRIV_MODES:
        raise MergeValidationError(
            f"Invalid 'csr.priv-mode' '{priv_mode}' in '{path}' ({name})"
        )

    length_str = str(csr.get("length", "")).strip()
    if length_str not in ALLOWED_LENGTHS:
        raise MergeValidationError(
            f"Invalid 'csr.length' '{length_str}' in '{path}' ({name})"
        )

    writable = csr.get("writable")
    if not isinstance(writable, bool):
        raise MergeValidationError(f"Expected boolean 'csr.writable' in '{path}' ({name})")

    addr = parse_optional_hex(csr.get("address"), f"{path}:{name}.address")
    ind_addr = parse_optional_hex(csr.get("indirect-address"), f"{path}:{name}.indirect-address")
    virt_addr = parse_optional_hex(csr.get("virtual-address"), f"{path}:{name}.virtual-address")
    raw_slot = csr.get("indirect-slot")
    ind_slot = int(raw_slot) if isinstance(raw_slot, int) and not isinstance(raw_slot, bool) else None

    if (ind_addr is None) != (ind_slot is None):
        raise MergeValidationError(
            f"Inconsistent indirect CSR metadata in '{path}' ({name}): "
            "'indirect-address' and 'indirect-slot' must both be set or both null."
        )
    if addr is not None and ind_addr is not None:
        raise MergeValidationError(
            f"CSR '{name}' in '{path}' cannot define both direct and indirect addresses."
        )
    if addr is None and ind_addr is None and virt_addr is None and not csr.get("alias"):
        raise MergeValidationError(
            f"Non-alias CSR '{name}' in '{path}' has no architectural address."
        )

    for label, val in (("address", addr), ("indirect-address", ind_addr), ("virtual-address", virt_addr)):
        if val is not None and ((val >> 10) & 0x3) == 0x3 and writable:
            raise MergeValidationError(
                f"CSR '{name}' ({path}) {label} 0x{val:03X} has read-only encoding "
                "bits[11:10]==0b11, but 'writable' is true."
            )

    fields = csr.get("fields")
    if not isinstance(fields, dict):
        raise MergeValidationError(f"Expected 'csr.fields' object in '{path}' ({name})")

    for xlen in (32, 64):
        if not defined_by_allows_xlen(csr.get("defined-by"), xlen):
            continue
        if length_str in ("32", "64", "128") and int(length_str, 10) != xlen:
            continue

        occupied: dict[int, str] = {}
        loc_key = f"rv{xlen}-location"
        for fname, fobj in fields.items():
            if not VALID_IDENTIFIER_RE.match(str(fname).strip()):
                raise MergeValidationError(
                    f"Invalid C identifier '{fname}' in '{name}.fields' ({path})"
                )
            if not isinstance(fobj, dict):
                raise MergeValidationError(
                    f"Field '{name}.{fname}' must be a JSON object ({path})"
                )
            if not defined_by_allows_xlen(fobj.get("defined-by"), xlen):
                continue
            loc = fobj.get("location") if fobj.get("location") is not None else fobj.get(loc_key)
            if loc is None:
                continue
            if not isinstance(loc, str):
                raise MergeValidationError(
                    f"Non-string location for '{name}.{fname}' on RV{xlen} ({path})"
                )
            segs = validate_bit_segments(loc, xlen=xlen, ctx=f"{path}:{name}.{fname}(RV{xlen})")
            width = sum(msb - lsb + 1 for msb, lsb in segs)
            validate_reset_block(fobj.get("reset-value"), width=width, ctx=f"{path}:{name}.{fname}")
            for msb, lsb in segs:
                for bit in range(lsb, msb + 1):
                    if bit in occupied:
                        raise MergeValidationError(
                            f"Bit {bit} overlap in '{name}' on RV{xlen} ({path}): "
                            f"'{occupied[bit]}' vs '{fname}'"
                        )
                    occupied[bit] = fname

    normalized_info = {
        "file-name": raw_info.get("file-name") or path.name,
        "csr-name": name,
        "generated-date": raw_info.get("generated-date") or "unknown",
        "generated-time": raw_info.get("generated-time") or "unknown",
    }

    primary_addr = (
        addr
        if addr is not None
        else (ind_addr if ind_addr is not None else (virt_addr if virt_addr is not None else (1 << 30)))
    )
    sort_key = (primary_addr, ind_slot if ind_slot is not None else -1, name)
    return name, {"info": normalized_info, "csr": csr}, sort_key


def discover_input_files(args: argparse.Namespace, out_path: Path) -> list[Path]:
    """Collect candidate individual CSR JSON files while excluding the output bundle."""
    excluded_names = {out_path.name, "csr.json", *(args.exclude or [])}
    excluded_resolved = {out_path.resolve()}

    if args.files:
        candidates = [Path(p) for p in args.files]
    else:
        in_dir = Path(args.in_dir)
        if not in_dir.is_dir():
            raise FileNotFoundError(f"Input CSR directory does not exist: {in_dir}")
        candidates = sorted(in_dir.glob("*.json"))

    selected: list[Path] = []
    for p in candidates:
        if not p.exists():
            raise FileNotFoundError(f"CSR JSON file not found: {p}")
        if p.name in excluded_names or p.resolve() in excluded_resolved:
            continue
        selected.append(p)

    if not selected:
        raise MergeValidationError("No individual CSR .json files found to merge.")
    return selected


def merge_csrs(args: argparse.Namespace) -> int:
    """Execute the CSR JSON merge and validation workflow."""
    out_path = Path(args.out_file)
    requested_csrs: set[str] | None = None
    if args.csr_filter:
        requested_csrs = {item.strip() for item in args.csr_filter.split(",") if item.strip()}

    try:
        input_files = discover_input_files(args, out_path)
        entries: list[tuple[str, dict[str, Any], tuple[int, int, str], Path]] = []
        seen_names: dict[str, Path] = {}
        seen_direct_addrs: dict[int, str] = {}
        seen_virtual_addrs: dict[int, str] = {}
        seen_indirect_pairs: dict[tuple[int, int], str] = {}

        for path in input_files:
            csr_name, entry_obj, sort_key = normalize_and_validate_entry(path)
            csr_block = entry_obj["csr"]

            if requested_csrs is not None and csr_name not in requested_csrs:
                continue
            if args.priv_filter is not None and csr_block.get("priv-mode") != args.priv_filter:
                continue

            if csr_name in seen_names:
                raise MergeValidationError(
                    f"Duplicate CSR '{csr_name}' in '{path}' (already loaded from '{seen_names[csr_name]}')"
                )
            seen_names[csr_name] = path

            direct_addr = parse_optional_hex(csr_block.get("address"), csr_name)
            if direct_addr is not None:
                if direct_addr in seen_direct_addrs:
                    raise MergeValidationError(
                        f"Duplicate direct CSR address 0x{direct_addr:03X}: "
                        f"'{seen_direct_addrs[direct_addr]}' and '{csr_name}'"
                    )
                seen_direct_addrs[direct_addr] = csr_name

            virt_addr = parse_optional_hex(csr_block.get("virtual-address"), csr_name)
            if virt_addr is not None:
                if virt_addr in seen_virtual_addrs:
                    raise MergeValidationError(
                        f"Duplicate virtual CSR address 0x{virt_addr:03X}: "
                        f"'{seen_virtual_addrs[virt_addr]}' and '{csr_name}'"
                    )
                seen_virtual_addrs[virt_addr] = csr_name

            ind_addr = parse_optional_hex(csr_block.get("indirect-address"), csr_name)
            ind_slot = csr_block.get("indirect-slot")
            if ind_addr is not None and isinstance(ind_slot, int):
                pair = (ind_addr, ind_slot)
                if pair in seen_indirect_pairs:
                    raise MergeValidationError(
                        f"Duplicate indirect CSR mapping (0x{ind_addr:03X}, slot {ind_slot}): "
                        f"'{seen_indirect_pairs[pair]}' and '{csr_name}'"
                    )
                seen_indirect_pairs[pair] = csr_name

            entries.append((csr_name, entry_obj, sort_key, path))

        if requested_csrs is not None:
            missing = sorted(requested_csrs - seen_names.keys())
            if missing:
                raise MergeValidationError(
                    f"Requested CSR(s) not found in input files: {', '.join(missing)}"
                )

        if not entries:
            raise MergeValidationError("No CSRs remained after applying filters.")

        entries.sort(key=lambda item: item[2])

        if args.deterministic:
            gen_date = "01/01/1970"
            gen_time = "00:00:00"
        else:
            now = dt.datetime.now()
            gen_date = now.strftime("%m/%d/%Y")
            gen_time = now.strftime("%H:%M:%S")

        ordered_csrs = {name: obj for name, obj, _, _ in entries}
        bundle = {
            "info": {
                "name": out_path.name,
                "generated-date": gen_date,
                "generated-time": gen_time,
                "total-csrs": len(ordered_csrs),
                "csr-list": list(ordered_csrs.keys()),
            },
            "csrs": ordered_csrs,
        }

        if args.check_only:
            print(
                f"Validated {len(ordered_csrs)} CSR descriptor(s) successfully "
                f"({', '.join(ordered_csrs.keys())})."
            )
            return 0

        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
        serialized = json.dumps(bundle, indent=2, ensure_ascii=False) + "\n"
        tmp_path.write_text(serialized, encoding="utf-8")
        tmp_path.replace(out_path)

        reloaded = json.loads(out_path.read_text(encoding="utf-8"))
        if reloaded.get("info", {}).get("total-csrs") != len(ordered_csrs):
            raise MergeValidationError("Post-write verification failed: total-csrs mismatch.")

        print(
            f"Merged {len(ordered_csrs)} CSR(s) [{', '.join(ordered_csrs.keys())}] -> {out_path}"
        )
        return 0

    except (FileNotFoundError, ValueError, json.JSONDecodeError, MergeValidationError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(merge_csrs(parse_args()))