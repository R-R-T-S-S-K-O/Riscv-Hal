#!/usr/bin/env python3
"""Core-specific CSR profile resolver.

Pipeline Role (Intermediate Stage):
  Default `csrs.json` + `<core>_core.json` (+ optional core custom CSR JSONs)
    -> `csrs_<core>.json`

Enforces:
  1. Drops all CSRs unsupported by the target core (`unsupported` list & unsupported priv modes).
  2. Tracks the exact list of effectively supported CSRs and modified CSRs.
  3. Checks `differences` against the default library bundle:
       - If implemented in default bundle -> merges core overrides (core always wins).
       - If NOT implemented in default bundle -> omits CSR and emits a comment placeholder.
  4. Resolves collisions between default CSRs and core-specific CSRs in favor of the core.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

RANGE_KEY_RE = re.compile(r"^([a-zA-Z_]+)(\d+)_(\d+)$")


class CoreResolutionError(Exception):
    """Raised when core profile validation or CSR resolution fails."""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Resolve core-specific CSR bundle (csrs_<core>.json) from default csrs.json and <core>_core.json"
    )
    parser.add_argument(
        "--base-json",
        required=True,
        type=Path,
        help="Path to default library aggregated csrs.json",
    )
    parser.add_argument(
        "--core-json",
        required=True,
        type=Path,
        help="Path to core specification JSON (e.g. cores/hazard3/hazard3_core.json)",
    )
    parser.add_argument(
        "--core-csrs-dir",
        default=None,
        type=Path,
        help="Optional directory containing core-specific standalone CSR .json files",
    )
    parser.add_argument(
        "--xlen",
        default=None,
        type=int,
        choices=[32, 64, 128],
        help="Optional target XLEN check against core JSON",
    )
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="Output path for resolved csrs_<core>.json",
    )
    parser.add_argument(
        "--deterministic",
        action="store_true",
        help="Use deterministic timestamp metadata",
    )
    return parser.parse_args(argv)


def normalize_name(name: str) -> str:
    """Normalize CSR names (e.g. 'h3.meiea' -> 'h3_meiea') for lookup."""
    return name.strip().lower().replace(".", "_")


def expand_diff_key(key: str) -> list[str]:
    """Expand range keys like 'pmpcfg0_3' -> ['pmpcfg0', 'pmpcfg1', 'pmpcfg2', 'pmpcfg3']."""
    match = RANGE_KEY_RE.match(key.strip())
    if not match:
        return [key.strip()]
    prefix, start_s, end_s = match.group(1), match.group(2), match.group(3)
    start_i, end_i = int(start_s, 10), int(end_s, 10)
    if end_i < start_i or (end_i - start_i) > 64:
        return [key.strip()]
    return [f"{prefix}{idx}" for idx in range(start_i, end_i + 1)]


def parse_bit_span(spec: str) -> tuple[int, int]:
    """Parse '30:5' or '30-5' or '7' into (msb, lsb)."""
    cleaned = spec.strip().replace("-", ":")
    if ":" in cleaned:
        msb_s, lsb_s = cleaned.split(":", 1)
        return int(msb_s, 10), int(lsb_s, 10)
    bit = int(cleaned, 10)
    return bit, bit


def clip_location_against_ro_zero(loc_str: str, ro_zero_bits: set[int]) -> str | None:
    """Remove hardwired-zero bits from a field location string ('30-0' -> '4-0')."""
    kept_bits: list[int] = []
    for seg in loc_str.split(","):
        seg = seg.strip()
        if not seg:
            continue
        msb, lsb = parse_bit_span(seg)
        for b in range(lsb, msb + 1):
            if b not in ro_zero_bits:
                kept_bits.append(b)

    if not kept_bits:
        return None

    kept_bits.sort()
    ranges: list[str] = []
    run_start = kept_bits[0]
    prev = kept_bits[0]
    for b in kept_bits[1:]:
        if b == prev + 1:
            prev = b
        else:
            ranges.append(f"{prev}-{run_start}" if prev != run_start else f"{run_start}")
            run_start = prev = b
    ranges.append(f"{prev}-{run_start}" if prev != run_start else f"{run_start}")
    ranges.reverse()
    return ",".join(ranges)


def build_custom_csr_entry(
    raw_custom: dict[str, Any],
    core_name: str,
    xlen: int,
    core_json_name: str,
    gen_date: str,
    gen_time: str,
) -> tuple[str, dict[str, Any]]:
    """Convert a `custom_csrs` object from `<core>_core.json` into canonical `{info, csr}` format."""
    c_symbol = str(raw_custom.get("symbol") or normalize_name(raw_custom["name"])).strip()
    display_name = str(raw_custom.get("name", c_symbol)).strip()
    priv_mode = str(raw_custom.get("priv-mode", "M")).strip()
    writable = bool(raw_custom.get("writable", False))
    extension = str(raw_custom.get("extension", f"X{core_name}")).strip()
    desc = str(raw_custom.get("description", "")).strip()

    fields_out: dict[str, Any] = {}
    raw_fields = raw_custom.get("fields") or {}
    if isinstance(raw_fields, dict):
        for fname, fspec in raw_fields.items():
            if not isinstance(fspec, dict) or "bits" not in fspec:
                continue
            msb, lsb = parse_bit_span(str(fspec["bits"]))
            loc = f"{msb}-{lsb}" if msb != lsb else f"{lsb}"
            access = str(fspec.get("access", "RW" if writable else "RO")).strip().upper()
            fields_out[fname] = {
                "location": loc,
                "type": {"kind": access},
                "description": fspec.get("notes") or f"{display_name}.{fname} ({access})",
            }

    csr_body: dict[str, Any] = {
        "name": c_symbol,
        "full-name": display_name,
        "address": raw_custom.get("address"),
        "writable": writable,
        "priv-mode": priv_mode,
        "length": str(xlen),
        "defined-by": {
            "op": "leaf",
            "xlen": xlen,
            "extensions": [{"name": extension}],
        },
        "description": desc,
        "fields": fields_out,
    }
    if display_name != c_symbol:
        csr_body["alias"] = display_name

    entry = {
        "info": {
            "file-name": core_json_name,
            "generated-date": gen_date,
            "generated-time": gen_time,
        },
        "csr": csr_body,
    }
    return c_symbol, entry


def apply_differences_to_csr(
    csr_entry: dict[str, Any],
    diff_spec: dict[str, Any],
    core_name: str,
    xlen: int,
) -> None:
    """Apply core-specific overrides onto a standard CSR entry (core always takes precedence)."""
    csr = csr_entry["csr"]

    if "writable" in diff_spec:
        csr["writable"] = bool(diff_spec["writable"])

    if "notes" in diff_spec and isinstance(diff_spec["notes"], str):
        prev_desc = str(csr.get("description") or "").strip()
        csr["description"] = f"{prev_desc}\n[{core_name}]: {diff_spec['notes']}".strip()

    ro_zero_bits: set[int] = set()
    if isinstance(diff_spec.get("read-only-zero-bits"), str):
        msb, lsb = parse_bit_span(diff_spec["read-only-zero-bits"])
        ro_zero_bits.update(range(lsb, msb + 1))

    ro_zero_fields = {f.upper() for f in diff_spec.get("read-only-zero-fields", [])}
    ro_fields = {f.upper() for f in diff_spec.get("read-only-fields", [])}
    warl_map = {
        k.upper(): v
        for k, v in (diff_spec.get("warl-constraints") or {}).items()
        if isinstance(v, dict)
    }

    fields = csr.get("fields")
    if not isinstance(fields, dict):
        return

    xlen_loc_key = f"rv{xlen}-location"
    to_delete: list[str] = []

    for fname, fobj in fields.items():
        if not isinstance(fobj, dict):
            continue
        upper_f = fname.upper()

        # Clip field bit range if core hardwires some bits to 0 (e.g. mcause[30:5] on Hazard3)
        if ro_zero_bits:
            for loc_key in ("location", xlen_loc_key):
                if isinstance(fobj.get(loc_key), str):
                    clipped = clip_location_against_ro_zero(fobj[loc_key], ro_zero_bits)
                    if clipped is None:
                        to_delete.append(fname)
                    else:
                        fobj[loc_key] = clipped

        # Core read-only or hardwired-zero overrides take precedence
        if csr.get("writable") is False or upper_f in ro_zero_fields or upper_f in ro_fields:
            if isinstance(fobj.get("type"), dict):
                fobj["type"]["kind"] = "RO"
            else:
                fobj["type"] = {"kind": "RO"}

            if upper_f in ro_zero_fields or "reset-value" in diff_spec:
                fobj["reset-value"] = {"kind": "int", "value": 0}

        if upper_f in warl_map:
            fobj["core-warl"] = warl_map[upper_f]

    for fname in to_delete:
        fields.pop(fname, None)


def resolve_core_bundle(
    base_bundle: dict[str, Any],
    core_profile: dict[str, Any],
    core_json_path: Path,
    core_csrs_dir: Path | None,
    xlen_override: int | None,
    deterministic: bool,
) -> dict[str, Any]:
    core_name = str(core_profile.get("core", "")).strip()
    if not core_name:
        raise CoreResolutionError(f"Missing 'core' field in {core_json_path}")

    profile_xlen = core_profile.get("xlen")
    if xlen_override is not None and profile_xlen is not None and int(profile_xlen) != xlen_override:
        raise CoreResolutionError(
            f"Core JSON xlen={profile_xlen} mismatches requested --xlen={xlen_override}"
        )
    target_xlen = int(xlen_override or profile_xlen or 32)

    base_csrs = base_bundle.get("csrs")
    if not isinstance(base_csrs, dict):
        raise CoreResolutionError("Invalid base bundle: missing 'csrs' map")

    if deterministic:
        gen_date, gen_time = "1970-01-01", "00:00:00Z"
    else:
        now = datetime.now(timezone.utc)
        gen_date, gen_time = now.strftime("%Y-%m-%d"), now.strftime("%H:%M:%SZ")

    # 1. Build unsupported set & allowed privilege modes
    unsupported_norm = {
        normalize_name(name) for name in core_profile.get("unsupported", []) if isinstance(name, str)
    }
    allowed_privs = {str(p).strip().upper() for p in core_profile.get("priv", ["M"])}
    # Allow Debug mode ('D') if core explicitly defines debug CSRs/overrides
    allowed_privs.add("D")

    base_by_norm: dict[str, tuple[str, dict[str, Any]]] = {
        normalize_name(k): (k, v) for k, v in base_csrs.items()
    }

    resolved_csrs: dict[str, dict[str, Any]] = {}
    excluded_csrs: list[str] = []

    # Filter default library CSRs against core support
    for norm_name, (orig_key, entry) in base_by_norm.items():
        csr_obj = entry.get("csr", {})
        priv_mode = str(csr_obj.get("priv-mode", "M")).strip().upper()

        if norm_name in unsupported_norm or priv_mode not in allowed_privs:
            excluded_csrs.append(orig_key)
            continue

        resolved_csrs[orig_key] = copy.deepcopy(entry)

    # 2. Check `differences`: apply overrides if implemented in default library,
    #    otherwise leave a commented placeholder (`unimplemented-differences`).
    differences = core_profile.get("differences") or {}
    if not isinstance(differences, dict):
        raise CoreResolutionError(f"'differences' must be a JSON object in {core_json_path}")

    modified_csrs: list[str] = []
    unimplemented_differences: list[dict[str, Any]] = []

    resolved_by_norm: dict[str, str] = {normalize_name(k): k for k in resolved_csrs}

    for diff_key, diff_spec in differences.items():
        if not isinstance(diff_spec, dict):
            continue

        expanded_names = expand_diff_key(diff_key)
        matched_any = False

        for candidate in expanded_names:
            norm_cand = normalize_name(candidate)
            if norm_cand in unsupported_norm:
                matched_any = True
                continue
            if norm_cand in resolved_by_norm:
                actual_key = resolved_by_norm[norm_cand]
                apply_differences_to_csr(resolved_csrs[actual_key], diff_spec, core_name, target_xlen)
                if actual_key not in modified_csrs:
                    modified_csrs.append(actual_key)
                matched_any = True

        if not matched_any:
            addr_info = diff_spec.get("address") or diff_spec.get("addresses") or "unknown"
            notes = str(diff_spec.get("notes") or "").strip()
            comment_msg = (
                f"TODO({core_name}): CSR '{diff_key}' (addr: {addr_info}) defines core-specific "
                f"differences in {core_json_path.name}, but is not implemented in default csrs.json."
            )
            if notes:
                comment_msg += f" Notes: {notes}"
            unimplemented_differences.append(
                {
                    "csr": diff_key,
                    "address": addr_info,
                    "notes": notes,
                    "comment": comment_msg,
                }
            )

    # 3. Core-specific CSR precedence: merge standalone core CSR JSONs & `custom_csrs`
    #    If a CSR with the same name or address exists in default bundle, core CSR wins.
    custom_csr_names: list[str] = []

    def upsert_core_csr(csr_key: str, csr_entry: dict[str, Any]) -> None:
        norm_new = normalize_name(csr_key)
        if norm_new in unsupported_norm:
            return

        new_addr = csr_entry.get("csr", {}).get("address")
        # Remove any generic CSR colliding by name or direct address (core always wins)
        keys_to_replace = [
            existing_k
            for existing_k, existing_v in resolved_csrs.items()
            if normalize_name(existing_k) == norm_new
            or (
                new_addr is not None
                and existing_v.get("csr", {}).get("address") == new_addr
            )
        ]
        for k in keys_to_replace:
            resolved_csrs.pop(k, None)

        resolved_csrs[csr_key] = csr_entry
        if csr_key not in custom_csr_names:
            custom_csr_names.append(csr_key)

    if core_csrs_dir is not None and core_csrs_dir.is_dir():
        for extra_file in sorted(core_csrs_dir.glob("*.json")):
            with extra_file.open("r", encoding="utf-8") as fh:
                extra_data = json.load(fh)
            if isinstance(extra_data, dict) and "csr" in extra_data:
                cname = str(extra_data["csr"]["name"]).strip()
                upsert_core_csr(cname, extra_data)

    for raw_custom in core_profile.get("custom_csrs", []):
        if not isinstance(raw_custom, dict):
            continue
        c_symbol, c_entry = build_custom_csr_entry(
            raw_custom,
            core_name=core_name,
            xlen=target_xlen,
            core_json_name=core_json_path.name,
            gen_date=gen_date,
            gen_time=gen_time,
        )
        upsert_core_csr(c_symbol, c_entry)

    supported_csrs_list = sorted(resolved_csrs.keys())

    return {
        "info": {
            "name": f"csrs_{core_name}.json",
            "core": core_name,
            "core-version": str(core_profile.get("version", "unknown")),
            "xlen": target_xlen,
            "source-bundle": base_bundle.get("info", {}).get("name", "csrs.json"),
            "source-core-profile": core_json_path.name,
            "generated-date": gen_date,
            "generated-time": gen_time,
            "core-resolution": {
                "supported-csrs": supported_csrs_list,
                "modified-csrs": sorted(modified_csrs),
                "custom-csrs": sorted(custom_csr_names),
                "excluded-csrs": sorted(excluded_csrs),
                "unimplemented-diff-csrs": [u["csr"] for u in unimplemented_differences],
            },
        },
        "unimplemented-differences": unimplemented_differences,
        "csrs": resolved_csrs,
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if not args.base_json.is_file():
            raise FileNotFoundError(f"Base CSR bundle not found: {args.base_json}")
        if not args.core_json.is_file():
            raise FileNotFoundError(f"Core profile JSON not found: {args.core_json}")

        with args.base_json.open("r", encoding="utf-8") as f:
            base_bundle = json.load(f)
        with args.core_json.open("r", encoding="utf-8") as f:
            core_profile = json.load(f)

        resolved_bundle = resolve_core_bundle(
            base_bundle=base_bundle,
            core_profile=core_profile,
            core_json_path=args.core_json,
            core_csrs_dir=args.core_csrs_dir,
            xlen_override=args.xlen,
            deterministic=args.deterministic,
        )
    except (FileNotFoundError, json.JSONDecodeError, CoreResolutionError, KeyError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(resolved_bundle, indent=2) + "\n", encoding="utf-8")

    summary = resolved_bundle["info"]["core-resolution"]
    print(
        f"Resolved core CSRs for [{resolved_bundle['info']['core']}] -> {args.out} "
        f"(supported={len(summary['supported-csrs'])}, "
        f"modified={len(summary['modified-csrs'])}, "
        f"custom={len(summary['custom-csrs'])}, "
        f"unimplemented_diffs={len(summary['unimplemented-diff-csrs'])})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())