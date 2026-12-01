#!/usr/bin/env python3
"""Template-driven C99 header generator from canonical RISC-V CSR JSON descriptors.

Pipeline Role (Stage 2 of 2):
  Aggregated `csr.json` (or individual CSR JSONs) -> C99 Header (`.h`)

Generates:
  - Global architectural constants (`RISCV_CSR_XLEN`, `RISCV_CSR_FULL_MASK`,
    `RISCV_CSR_ZERO_MASK`, `riscv_csr_reg_t`) and raw-address `Zicsr` macros.
  - Per-CSR architectural metadata & complete register bitmasks:
      * `_ADDR`, `_PRIV_LEVEL`, `_IS_READ_ONLY` (plus `_INDIRECT_*` / `_VIRTUAL_ADDR`)
      * `_FULL_MASK`, `_VALID_MASK`, `_RSVD_MASK`, `_WRITE_MASK`, `_RO_MASK`,
        `_DYNAMIC_MASK`, `_RESET_MASK`, and `_RESET_VAL`
      * `_MASK_VALID(reg)`, `_MASK_WRITABLE(reg)`, `_HAS_RESERVED(reg)`
      * `RISCV_CSR_SET_IMM_<CSR>(uimm5)` & `RISCV_CSR_CLEAR_IMM_<CSR>(uimm5)`
      * `static_riscv_csr_{read,write,write_masked,swap,set,read_set,clear,read_clear,update,reset}_<csr>()`
  - Per-field complete masks, manipulation macros, enum constants, and accessors:
      * `_LSB`, `_MSB`, `_SHIFT`, `_WIDTH`
      * `_RAW_MASK`, `_MASK`, `_INV_MASK`, `_BIT` / `_BIT_MASK(n)`, `_RESET`, `_RESET_MASKED`
      * `_GET(reg)`, `_EXTRACT(reg)`, `_SET(val)`, `_PREP(val)`, `_CLR(reg)`,
        `_CLEAR(reg)`, `_INS(reg, val)`, `_INSERT(reg, val)`, `_MASKED(reg)`,
        `_TEST(reg)`, plus 1-bit `_IS_SET(reg)`, `_IS_CLEAR(reg)`, `_TOGGLE(reg)`
      * Architectural enum constants (`_VAL_<ENUM>` and pre-shifted `_<ENUM>`)
      * `static_riscv_csr_{read,write,set,clear,enable,disable,is_*_set}_<csr>_<field>()`
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Any

# ==============================================================================
# C99 Header Template Sections
# ==============================================================================

FILE_PROLOGUE_TEMPLATE = Template("""\
/*
 * This project is licensed under the Mozilla Public License, v. 2.0 (MPL-2.0).
 *
 * For the full license text and third-party licenses, please check the
 * `Licenses/` directory in this repository.
 *
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

/**
 * @file ${header_filename}
 * @brief Auto-generated RISC-V CSR definitions, register/field bitmasks,
 *        bitfield manipulation macros, and Zicsr inline primitives.
 * @details
 *   - Target Core : `${core}`
 *   - Target XLEN : `${xlen}`
 *   - Active CSRs : `${csr_count}` (${csr_names_csv})
 *   - Bundle Info : `${bundle_name}` (${bundle_date} ${bundle_time})
 */

#ifndef ${guard}
#define ${guard}

#include <stdbool.h>
#include <stdint.h>

#if defined(__riscv_xlen) && (__riscv_xlen != ${xlen})
#error "Header ${header_filename} was generated for XLEN=${xlen}, which mismatches __riscv_xlen."
#endif

#if defined(__riscv) && !defined(__riscv_zicsr) && defined(__GNUC__) && (__GNUC__ >= 12)
#error "RISC-V Zicsr extension is required: enable _zicsr in -march."
#endif

#ifdef __cplusplus
extern "C" {
#endif

/* ============================================================================
 * Global Architectural CSR Constants & Raw Zicsr Primitives (XLEN=${xlen})
 * ============================================================================ */

#define RISCV_CSR_XLEN          ${xlen}U
#define RISCV_CSR_FULL_MASK     ${full_mask_lit}
#define RISCV_CSR_ZERO_MASK     ${zero_lit}

typedef ${uint_t} riscv_csr_reg_t;

/** @brief Raw CSR read by compile-time 12-bit address (`csrr`). */
#define RISCV_CSR_RAW_READ(csr_addr) \\
    __extension__ ({ \\
        ${uint_t} csr_val_ = ${zero_lit}; \\
        __asm__ __volatile__("csrr %0, %1" : "=r"(csr_val_) : "i"(csr_addr) : "memory"); \\
        csr_val_; \\
    })

/** @brief Raw CSR write by compile-time 12-bit address (`csrw`). */
#define RISCV_CSR_RAW_WRITE(csr_addr, value) \\
    __asm__ __volatile__("csrw %0, %1" : : "i"(csr_addr), "r"((${uint_t})(value)) : "memory")

/** @brief Raw CSR atomic swap by compile-time 12-bit address (`csrrw`). */
#define RISCV_CSR_RAW_SWAP(csr_addr, value) \\
    __extension__ ({ \\
        ${uint_t} prev_val_ = ${zero_lit}; \\
        __asm__ __volatile__("csrrw %0, %1, %2" : "=r"(prev_val_) : "i"(csr_addr), "r"((${uint_t})(value)) : "memory"); \\
        prev_val_; \\
    })

/** @brief Raw CSR atomic bit-set by compile-time 12-bit address (`csrs`). */
#define RISCV_CSR_RAW_SET(csr_addr, mask) \\
    __asm__ __volatile__("csrs %0, %1" : : "i"(csr_addr), "r"((${uint_t})(mask)) : "memory")

/** @brief Raw CSR atomic read-and-set by compile-time 12-bit address (`csrrs`). */
#define RISCV_CSR_RAW_READ_SET(csr_addr, mask) \\
    __extension__ ({ \\
        ${uint_t} prev_val_ = ${zero_lit}; \\
        __asm__ __volatile__("csrrs %0, %1, %2" : "=r"(prev_val_) : "i"(csr_addr), "r"((${uint_t})(mask)) : "memory"); \\
        prev_val_; \\
    })

/** @brief Raw CSR atomic bit-clear by compile-time 12-bit address (`csrc`). */
#define RISCV_CSR_RAW_CLEAR(csr_addr, mask) \\
    __asm__ __volatile__("csrc %0, %1" : : "i"(csr_addr), "r"((${uint_t})(mask)) : "memory")

/** @brief Raw CSR atomic read-and-clear by compile-time 12-bit address (`csrrc`). */
#define RISCV_CSR_RAW_READ_CLEAR(csr_addr, mask) \\
    __extension__ ({ \\
        ${uint_t} prev_val_ = ${zero_lit}; \\
        __asm__ __volatile__("csrrc %0, %1, %2" : "=r"(prev_val_) : "i"(csr_addr), "r"((${uint_t})(mask)) : "memory"); \\
        prev_val_; \\
    })

/** @brief Raw CSR 5-bit immediate bit-set (`csrsi`). */
#define RISCV_CSR_RAW_SET_IMM(csr_addr, uimm5) \\
    __asm__ __volatile__("csrsi %0, %1" : : "i"(csr_addr), "i"(uimm5) : "memory")

/** @brief Raw CSR 5-bit immediate bit-clear (`csrci`). */
#define RISCV_CSR_RAW_CLEAR_IMM(csr_addr, uimm5) \\
    __asm__ __volatile__("csrci %0, %1" : : "i"(csr_addr), "i"(uimm5) : "memory")
""")

CSR_SECTION_BANNER_TEMPLATE = Template("""\
/* ============================================================================
 * @defgroup riscv_csr_${csr_fn} ${csr_name} (${full_name})
 * @{
 *   - Address    : ${addr_summary}
 *   - Privilege  : ${priv_mode} | Access: ${access_str} | Width: ${length}
 *   - Defined-By : ${defined_by}
 *   - Source     : ${file_name} (${generated_date} ${generated_time})
 *   - Bit Layout : ${layout_map}
 * ============================================================================ */
""")

CSR_REGISTER_MASKS_TEMPLATE = Template("""\
#define RISCV_CSR_${csr_macro}_PRIV_LEVEL     ${priv_level_u}
#define RISCV_CSR_${csr_macro}_IS_READ_ONLY   ${is_ro_u}

/* Register-level architectural bitmasks & reset constants for `${csr_name}` */
#define RISCV_CSR_${csr_macro}_FULL_MASK      ${full_mask}
#define RISCV_CSR_${csr_macro}_VALID_MASK     ${valid_mask}
#define RISCV_CSR_${csr_macro}_RSVD_MASK      ${rsvd_mask}
#define RISCV_CSR_${csr_macro}_WRITE_MASK     ${write_mask}
#define RISCV_CSR_${csr_macro}_RO_MASK        ${ro_mask}
#define RISCV_CSR_${csr_macro}_DYNAMIC_MASK   ${dynamic_mask}
#define RISCV_CSR_${csr_macro}_RESET_MASK     ${reset_mask}
#define RISCV_CSR_${csr_macro}_RESET_VAL      ${reset_val}

/* Register-level mask filtering & reserved-bit check helpers */
#define RISCV_CSR_${csr_macro}_MASK_VALID(reg)     (((${uint_t})(reg)) & RISCV_CSR_${csr_macro}_VALID_MASK)
#define RISCV_CSR_${csr_macro}_MASK_WRITABLE(reg)  (((${uint_t})(reg)) & RISCV_CSR_${csr_macro}_WRITE_MASK)
#define RISCV_CSR_${csr_macro}_HAS_RESERVED(reg)   ((((${uint_t})(reg)) & RISCV_CSR_${csr_macro}_RSVD_MASK) != ${zero_lit})
""")

CSR_READ_PRIMITIVE_TEMPLATE = Template("""\
/**
 * @brief Reads the full `${csr_name}` CSR (`0x${addr_hex}`).
 * @return Current `${csr_name}` register value.
 */
__attribute__((always_inline))
static inline ${uint_t} static_riscv_csr_read_${csr_fn}(void)
{
    ${uint_t} reg_val = ${zero_lit};
    __asm__ __volatile__("csrr %0, %1" : "=r"(reg_val) : "i"(RISCV_CSR_${csr_macro}_ADDR) : "memory");
    return reg_val;
}
""")

CSR_WRITE_PRIMITIVES_TEMPLATE = Template("""\
/* 5-bit immediate Zicsr helpers (`uimm5` must be a compile-time constant in 0..31) */
#define RISCV_CSR_SET_IMM_${csr_macro}(uimm5) \\
    __asm__ __volatile__("csrsi %0, %1" : : "i"(RISCV_CSR_${csr_macro}_ADDR), "i"(uimm5) : "memory")
#define RISCV_CSR_CLEAR_IMM_${csr_macro}(uimm5) \\
    __asm__ __volatile__("csrci %0, %1" : : "i"(RISCV_CSR_${csr_macro}_ADDR), "i"(uimm5) : "memory")

/**
 * @brief Writes a full value into `${csr_name}` (`0x${addr_hex}`).
 * @param value Value to write into `${csr_name}`.
 */
__attribute__((always_inline))
static inline void static_riscv_csr_write_${csr_fn}(${uint_t} value)
{
    __asm__ __volatile__("csrw %0, %1" : : "i"(RISCV_CSR_${csr_macro}_ADDR), "r"(value) : "memory");
}

/**
 * @brief Writes `value` masked by `RISCV_CSR_${csr_macro}_WRITE_MASK` into `${csr_name}`.
 * @param value Value whose writable bits will be written into `${csr_name}`.
 */
__attribute__((always_inline))
static inline void static_riscv_csr_write_masked_${csr_fn}(${uint_t} value)
{
    static_riscv_csr_write_${csr_fn}(value & RISCV_CSR_${csr_macro}_WRITE_MASK);
}

/**
 * @brief Atomically swaps `${csr_name}` with `value` (`csrrw`).
 * @param value New value to write into `${csr_name}`.
 * @return Previous value of `${csr_name}` prior to the write.
 */
__attribute__((always_inline))
static inline ${uint_t} static_riscv_csr_swap_${csr_fn}(${uint_t} value)
{
    ${uint_t} prev_val = ${zero_lit};
    __asm__ __volatile__("csrrw %0, %1, %2" : "=r"(prev_val) : "i"(RISCV_CSR_${csr_macro}_ADDR), "r"(value) : "memory");
    return prev_val;
}

/**
 * @brief Atomically sets bits specified by `mask` in `${csr_name}` (`csrs`).
 * @param mask Bitmask of bits to set.
 */
__attribute__((always_inline))
static inline void static_riscv_csr_set_${csr_fn}(${uint_t} mask)
{
    __asm__ __volatile__("csrs %0, %1" : : "i"(RISCV_CSR_${csr_macro}_ADDR), "r"(mask) : "memory");
}

/**
 * @brief Atomically sets bits specified by `mask` in `${csr_name}` and returns prior value (`csrrs`).
 * @param mask Bitmask of bits to set.
 * @return Previous value of `${csr_name}` prior to setting bits.
 */
__attribute__((always_inline))
static inline ${uint_t} static_riscv_csr_read_set_${csr_fn}(${uint_t} mask)
{
    ${uint_t} prev_val = ${zero_lit};
    __asm__ __volatile__("csrrs %0, %1, %2" : "=r"(prev_val) : "i"(RISCV_CSR_${csr_macro}_ADDR), "r"(mask) : "memory");
    return prev_val;
}

/**
 * @brief Atomically clears bits specified by `mask` in `${csr_name}` (`csrc`).
 * @param mask Bitmask of bits to clear.
 */
__attribute__((always_inline))
static inline void static_riscv_csr_clear_${csr_fn}(${uint_t} mask)
{
    __asm__ __volatile__("csrc %0, %1" : : "i"(RISCV_CSR_${csr_macro}_ADDR), "r"(mask) : "memory");
}

/**
 * @brief Atomically clears bits specified by `mask` in `${csr_name}` and returns prior value (`csrrc`).
 * @param mask Bitmask of bits to clear.
 * @return Previous value of `${csr_name}` prior to clearing bits.
 */
__attribute__((always_inline))
static inline ${uint_t} static_riscv_csr_read_clear_${csr_fn}(${uint_t} mask)
{
    ${uint_t} prev_val = ${zero_lit};
    __asm__ __volatile__("csrrc %0, %1, %2" : "=r"(prev_val) : "i"(RISCV_CSR_${csr_macro}_ADDR), "r"(mask) : "memory");
    return prev_val;
}

/**
 * @brief Performs a read-modify-write update on `${csr_name}`: `(reg & ~clear_mask) | set_mask`.
 * @param clear_mask Bits to clear before applying `set_mask`.
 * @param set_mask Bits to set after clearing `clear_mask`.
 */
__attribute__((always_inline))
static inline void static_riscv_csr_update_${csr_fn}(${uint_t} clear_mask, ${uint_t} set_mask)
{
    ${uint_t} reg_val = static_riscv_csr_read_${csr_fn}();
    reg_val = (reg_val & (~clear_mask)) | set_mask;
    static_riscv_csr_write_${csr_fn}(reg_val);
}
""")

CSR_RESET_PRIMITIVE_TEMPLATE = Template("""\
/**
 * @brief Restores writable static-reset fields of `${csr_name}` to `RISCV_CSR_${csr_macro}_RESET_VAL`.
 */
__attribute__((always_inline))
static inline void static_riscv_csr_reset_${csr_fn}(void)
{
    static_riscv_csr_update_${csr_fn}(
        RISCV_CSR_${csr_macro}_RESET_MASK & RISCV_CSR_${csr_macro}_WRITE_MASK,
        RISCV_CSR_${csr_macro}_RESET_VAL & RISCV_CSR_${csr_macro}_WRITE_MASK
    );
}
""")

FILE_EPILOGUE_TEMPLATE = Template("""\
#ifdef __cplusplus
}
#endif

#endif /* ${guard} */
""")

# ==============================================================================
# Validation Rules & Architectural Helpers
# ==============================================================================

VALID_IDENTIFIER_RE: re.Pattern[str] = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
HEX_ADDR_RE: re.Pattern[str] = re.compile(r"^0x[0-9A-Fa-f]+$")
BIT_RANGE_RE: re.Pattern[str] = re.compile(r"^(\d+)(?:-(\d+))?$")
BIT_LITERAL_RE: re.Pattern[str] = re.compile(r"^(\d+)'([bhd])([0-9a-fA-F_]+)$")

ENUM_ITEM_RE: re.Pattern[str] = re.compile(
    r"(?:^|[:;,.\n\*]\s*|\bEither\s+)(\d+)\s*-\s*`?([A-Za-z][A-Za-z0-9_ ]{1,30}?)`?(?=\s*(?:[,;\.\n]|$|\s-\s))"
)

ALLOWED_PRIV_MODES: set[str] = {"M", "S", "VS", "U", "D"}
ALLOWED_LENGTHS: set[str] = {"MXLEN", "SXLEN", "VSXLEN", "UXLEN", "DXLEN", "32", "64", "128"}
NON_WRITABLE_FIELD_KINDS: set[str] = {"RO", "RO-H", "ROH", "WPRI"}
HARDWIRED_RO_FIELDS: set[tuple[str, str]] = {
    ("mideleg", "MSI"),
    ("mideleg", "MTI"),
    ("mideleg", "MEI"),
}

PRIV_MODE_ENCODING: dict[str, int] = {
    "U": 0,
    "S": 1,
    "VS": 2,
    "M": 3,
    "D": 3,
}

BUILTIN_FIELD_ENUMS: dict[tuple[str, str], list[tuple[str, int]]] = {
    ("mstatus", "MPP"): [("U", 0), ("S", 1), ("M", 3)],
    ("mstatus", "SPP"): [("U", 0), ("S", 1)],
    ("mstatus", "UBE"): [("LITTLE", 0), ("BIG", 1)],
    ("mstatus", "SBE"): [("LITTLE", 0), ("BIG", 1)],
    ("mstatus", "MBE"): [("LITTLE", 0), ("BIG", 1)],
    ("mstatush", "SBE"): [("LITTLE", 0), ("BIG", 1)],
    ("mstatush", "MBE"): [("LITTLE", 0), ("BIG", 1)],
    ("mcause", "INT"): [("EXCEPTION", 0), ("INTERRUPT", 1)],
}


class CodegenValidationError(Exception):
    """Raised when static code-generation invariants or post-render checks fail."""


@dataclass(frozen=True)
class BitSegment:
    """Single contiguous bit range `[msb:lsb]` belonging to a CSR field."""

    msb: int
    lsb: int

    @property
    def width(self) -> int:
        return self.msb - self.lsb + 1

    @property
    def mask(self) -> int:
        return ((1 << self.width) - 1) << self.lsb


@dataclass(frozen=True)
class CsrFieldDef:
    """Parsed and XLEN-filtered bitfield definition."""

    name: str
    long_name: str | None
    alias: str | None
    description_summary: str
    segments: tuple[BitSegment, ...]
    lsb: int
    msb: int
    width: int
    contiguous: bool
    mask: int
    raw_mask: int
    type_kind: str
    effectively_writable: bool
    is_dynamic: bool
    reset_value: int | None
    defined_by_summary: str
    enum_values: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class CsrDef:
    """Parsed and XLEN-filtered CSR definition."""

    name: str
    full_name: str
    alias: str | None
    address: int | None
    indirect_address: int | None
    indirect_slot: int | None
    virtual_address: int | None
    writable: bool
    priv_mode: str
    length: str
    defined_by_summary: str
    file_name: str
    generated_date: str
    generated_time: str
    fields: list[CsrFieldDef]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments for C99 CSR header generation."""
    parser = argparse.ArgumentParser(description="Generate C99 header file for RISC-V CSRs")

    parser.add_argument("--core", required=True, help="Target core name")
    parser.add_argument(
        "--xlen",
        required=True,
        type=int,
        choices=[32, 64, 128],
        help="Target XLEN (32, 64, or 128)",
    )
    parser.add_argument(
        "--json",
        dest="json_target",
        required=True,
        help="Path to aggregated csr.json, a single CSR .json file, or a directory of .json files",
    )
    parser.add_argument(
        "--out",
        dest="out_file",
        required=True,
        help="Output .h file path",
    )

    return parser.parse_args(argv)


def sanitize_c_ident(raw: str) -> str:
    """Convert a token into a valid uppercase C identifier fragment."""
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", raw.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if cleaned and cleaned[0].isdigit():
        cleaned = f"_{cleaned}"
    return cleaned.upper()


def c_symbol_name(raw: str) -> str:
    """Convert a CSR or field identifier into a lowercase C function token."""
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", raw.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if cleaned and cleaned[0].isdigit():
        cleaned = f"_{cleaned}"
    return cleaned.lower()


def summarize_prose(raw: Any, max_len: int = 110) -> str:
    """Collapse multi-line AsciiDoc prose into a single clean Doxygen line."""
    if not isinstance(raw, str) or not raw.strip():
        return "No description provided."
    first_para = raw.strip().split("\n\n", 1)[0]
    cleaned = re.sub(r"<%[-=]?\s*.*?\s*-?%>", "", first_para, flags=re.DOTALL)
    cleaned = re.sub(r"[`*]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


def defined_by_allows_xlen(node: dict[str, Any] | None, xlen: int) -> bool:
    """Check whether a normalized `defined-by` AST permits the target `xlen`."""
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
        return all(defined_by_allows_xlen(child, xlen) for child in conds)
    if op in ("anyOf", "oneOf"):
        return any(defined_by_allows_xlen(child, xlen) for child in conds) if conds else True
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
    return True


def summarize_defined_by(node: dict[str, Any] | None) -> str:
    """Render a concise human-readable summary of a `defined-by` condition tree."""
    if not isinstance(node, dict):
        return "unconditional"

    op = node.get("op", "none")
    xlen = node.get("xlen")
    exts = node.get("extensions") or []
    conds = node.get("conditions") or []

    parts: list[str] = []
    if xlen is not None:
        parts.append(f"XLEN=={xlen}")
    for ext in exts:
        if isinstance(ext, dict) and ext.get("name"):
            ver = f" ({ext['version']})" if ext.get("version") else ""
            parts.append(f"{ext['name']}{ver}")

    if op == "none" and not parts:
        return "base"
    if op == "leaf":
        return " && ".join(parts) if parts else "base"
    if op == "not" and conds:
        inner = summarize_defined_by(conds[0])
        prefix = f"{' && '.join(parts)} && " if parts else ""
        return f"{prefix}!({inner})"
    if op in ("allOf", "anyOf", "oneOf") and conds:
        joiner = " && " if op == "allOf" else (" || " if op == "anyOf" else " ^^ ")
        joined = joiner.join(summarize_defined_by(c) for c in conds)
        prefix = f"{' && '.join(parts)} && " if parts else ""
        return f"{prefix}({joined})"

    return " && ".join(parts) if parts else "base"


def parse_bit_location(loc_str: str, xlen: int, ctx: str) -> tuple[BitSegment, ...]:
    """Parse single, range, or comma-separated multi-segment bit ranges."""
    raw_segments = [seg.strip() for seg in loc_str.split(",") if seg.strip()]
    if not raw_segments:
        raise CodegenValidationError(f"Empty bit location '{loc_str}' in {ctx}")

    parsed: list[BitSegment] = []
    seen_bits: set[int] = set()

    for seg in raw_segments:
        match = BIT_RANGE_RE.match(seg)
        if not match:
            raise CodegenValidationError(f"Invalid bit range syntax '{seg}' in {ctx}")
        msb = int(match.group(1), 10)
        lsb = int(match.group(2), 10) if match.group(2) is not None else msb
        if lsb < 0 or msb < lsb or msb >= xlen:
            raise CodegenValidationError(
                f"Bit range [{msb}:{lsb}] out of bounds for XLEN={xlen} in {ctx}"
            )
        for bit in range(lsb, msb + 1):
            if bit in seen_bits:
                raise CodegenValidationError(
                    f"Duplicate bit {bit} within field location '{loc_str}' in {ctx}"
                )
            seen_bits.add(bit)
        parsed.append(BitSegment(msb=msb, lsb=lsb))

    parsed.sort(key=lambda s: s.lsb)
    return tuple(parsed)


def parse_reset_value(reset_obj: Any, width: int, ctx: str) -> int | None:
    """Extract and width-check a static integer reset value."""
    if not isinstance(reset_obj, dict):
        return None

    kind = reset_obj.get("kind")
    val = reset_obj.get("value")
    parsed_val: int | None = None

    if kind == "int" and isinstance(val, int) and not isinstance(val, bool):
        parsed_val = val
    elif kind == "bit-literal" and isinstance(val, str):
        match = BIT_LITERAL_RE.match(val.strip())
        if not match:
            raise CodegenValidationError(f"Malformed bit-literal reset value '{val}' in {ctx}")
        lit_width = int(match.group(1), 10)
        if lit_width != width:
            raise CodegenValidationError(
                f"Reset bit-literal width ({lit_width}) does not match field width ({width}) in {ctx}"
            )
        base = {"b": 2, "d": 10, "h": 16}[match.group(2)]
        digits = match.group(3).replace("_", "")
        parsed_val = int(digits, base)

    if parsed_val is not None:
        if parsed_val < 0 or parsed_val >= (1 << width):
            raise CodegenValidationError(
                f"Reset value {parsed_val} overflows {width}-bit field in {ctx}"
            )

    return parsed_val


def parse_optional_hex(raw: Any, ctx: str) -> int | None:
    """Parse and range-check a 12-bit hexadecimal CSR address."""
    if raw is None:
        return None
    if not isinstance(raw, str) or not HEX_ADDR_RE.match(raw.strip()):
        raise CodegenValidationError(f"Invalid hexadecimal address '{raw}' in {ctx}")
    addr = int(raw.strip(), 16)
    if not (0x000 <= addr <= 0xFFF):
        raise CodegenValidationError(
            f"CSR address 0x{addr:X} exceeds 12-bit architectural range (0x000..0xFFF) in {ctx}"
        )
    return addr


def format_c_hex(value: int, xlen: int) -> str:
    """Format an unsigned integer as a standard C99 literal for the target XLEN."""
    full_mask = (1 << xlen) - 1
    masked = value & full_mask
    if xlen == 32:
        return f"0x{masked:08X}U"
    if xlen == 64:
        return f"0x{masked:016X}ULL"
    if masked <= 0xFFFFFFFFFFFFFFFF:
        return f"0x{masked:016X}ULL"
    lo = masked & 0xFFFFFFFFFFFFFFFF
    hi = (masked >> 64) & 0xFFFFFFFFFFFFFFFF
    return f"(((__uint128_t)0x{hi:016X}ULL << 64) | 0x{lo:016X}ULL)"


def c_uint_type(xlen: int) -> str:
    """Return the C unsigned integer type corresponding to `xlen`."""
    if xlen == 32:
        return "uint32_t"
    if xlen == 64:
        return "uint64_t"
    return "__uint128_t"


def is_field_writable(
    csr_name: str, field_name: str, csr_writable: bool, type_obj: Any
) -> tuple[str, bool, bool]:
    """Determine `(type_kind, effectively_writable, is_dynamic)` for a field."""
    if not isinstance(type_obj, dict):
        return "UNKNOWN", False, False

    kind = str(type_obj.get("kind", "UNKNOWN")).strip()
    expr = str(type_obj.get("value", "")).strip()
    is_dyn = kind == "DYNAMIC" or "-H" in kind or "RH" in kind

    if not csr_writable or kind in NON_WRITABLE_FIELD_KINDS:
        return kind, False, is_dyn

    if (csr_name, field_name) in HARDWIRED_RO_FIELDS:
        return kind, False, is_dyn

    if kind == "DYNAMIC":
        has_rw = bool(re.search(r"CsrFieldType::RW", expr))
        has_ro = bool(re.search(r"CsrFieldType::RO", expr))
        if has_ro and not has_rw:
            return kind, False, True

    return kind, True, is_dyn


def extract_field_enums(
    csr_name: str,
    field_name: str,
    description: Any,
    width: int,
    core_warl: dict[str, Any] | None = None,
) -> tuple[tuple[str, int], ...]:
    """Extract architectural enum constants from field description or built-in mappings."""
    max_val = (1 << width) - 1
    allowed_vals: set[int] | None = None
    if isinstance(core_warl, dict) and isinstance(core_warl.get("allowed-values"), list):
        allowed_vals = {int(v) for v in core_warl["allowed-values"]}

    found: dict[str, int] = {}

    if (csr_name, field_name) in BUILTIN_FIELD_ENUMS:
        for label, val in BUILTIN_FIELD_ENUMS[(csr_name, field_name)]:
            if 0 <= val <= max_val and (allowed_vals is None or val in allowed_vals):
                found[label] = val

    if isinstance(description, str) and description.strip():
        for raw_num, raw_label in ENUM_ITEM_RE.findall(description):
            val = int(raw_num, 10)
            if not (0 <= val <= max_val) or (allowed_vals is not None and val not in allowed_vals):
                continue
            ident = sanitize_c_ident(raw_label)
            if not ident or ident in ("BIT", "BITS", "RESERVED"):
                continue
            if ident not in found and val not in found.values():
                found[ident] = val

    return tuple(sorted(found.items(), key=lambda kv: (kv[1], kv[0])))


def parse_csr_entry(
    entry_obj: dict[str, Any],
    source_ctx: str,
    xlen: int,
    fallback_info: dict[str, Any] | None = None,
) -> CsrDef | None:
    """Parse a single `{info, csr}` entry; returns `None` if inapplicable to `xlen`."""
    if "csr" in entry_obj and isinstance(entry_obj["csr"], dict):
        csr = entry_obj["csr"]
        info = entry_obj.get("info") if isinstance(entry_obj.get("info"), dict) else fallback_info
    else:
        csr = entry_obj
        info = fallback_info

    if not isinstance(info, dict):
        raise CodegenValidationError(f"Missing 'info' metadata block for {source_ctx}")

    name = csr.get("name")
    if not isinstance(name, str) or not VALID_IDENTIFIER_RE.match(name.strip()):
        raise CodegenValidationError(f"Invalid or missing C identifier 'csr.name' in {source_ctx}")
    name = name.strip()

    file_name = (
        info.get("file-name")
        if isinstance(info.get("file-name"), str)
        else (info.get("name") if isinstance(info.get("name"), str) else f"{name}.json")
    )
    generated_date = (
        info.get("generated-date") if isinstance(info.get("generated-date"), str) else "unknown"
    )
    generated_time = (
        info.get("generated-time") if isinstance(info.get("generated-time"), str) else "unknown"
    )

    defined_by = csr.get("defined-by")
    if not defined_by_allows_xlen(defined_by, xlen):
        return None

    length_str = str(csr.get("length", "MXLEN")).strip()
    if length_str not in ALLOWED_LENGTHS:
        raise CodegenValidationError(f"Unsupported 'csr.length' '{length_str}' in {source_ctx}")
    if length_str in ("32", "64", "128") and int(length_str, 10) != xlen:
        return None

    priv_mode = str(csr.get("priv-mode", "M")).strip()
    if priv_mode not in ALLOWED_PRIV_MODES:
        raise CodegenValidationError(f"Unsupported 'csr.priv-mode' '{priv_mode}' in {source_ctx}")

    address = parse_optional_hex(csr.get("address"), f"{name}.address")
    indirect_address = parse_optional_hex(csr.get("indirect-address"), f"{name}.indirect-address")
    virtual_address = parse_optional_hex(csr.get("virtual-address"), f"{name}.virtual-address")
    raw_slot = csr.get("indirect-slot")
    indirect_slot = (
        int(raw_slot) if isinstance(raw_slot, int) and not isinstance(raw_slot, bool) else None
    )

    full_name = csr.get("full-name") if isinstance(csr.get("full-name"), str) else name
    alias = csr.get("alias") if isinstance(csr.get("alias"), str) else None
    writable = bool(csr.get("writable", False))

    raw_fields = csr.get("fields") or {}
    if not isinstance(raw_fields, dict):
        raise CodegenValidationError(f"Invalid 'csr.fields' block in {source_ctx}")

    xlen_loc_key = f"rv{xlen}-location"
    parsed_fields: list[CsrFieldDef] = []

    for field_name, field_obj in raw_fields.items():
        if not isinstance(field_obj, dict):
            continue

        fname = str(field_name).strip()
        if not VALID_IDENTIFIER_RE.match(fname):
            raise CodegenValidationError(
                f"Invalid C identifier '{fname}' in '{name}.fields' ({source_ctx})"
            )

        field_defined_by = field_obj.get("defined-by")
        if not defined_by_allows_xlen(field_defined_by, xlen):
            continue

        loc = field_obj.get("location")
        if loc is None:
            loc = field_obj.get(xlen_loc_key)
        if loc is None:
            continue

        if not isinstance(loc, str):
            raise CodegenValidationError(f"Invalid location type for {name}.{fname} in {source_ctx}")

        segments = parse_bit_location(loc, xlen=xlen, ctx=f"{name}.{fname}")
        overall_lsb = segments[0].lsb
        overall_msb = segments[-1].msb
        total_width = sum(seg.width for seg in segments)
        contiguous = len(segments) == 1

        mask = 0
        for seg in segments:
            mask |= seg.mask
        raw_mask = (1 << total_width) - 1

        type_kind, eff_writable, is_dyn = is_field_writable(name, fname, writable, field_obj.get("type"))
        reset_val = parse_reset_value(
            field_obj.get("reset-value"),
            width=total_width,
            ctx=f"{name}.{fname}",
        )
        long_name = (
            field_obj.get("long-name") if isinstance(field_obj.get("long-name"), str) else None
        )
        field_alias = field_obj.get("alias") if isinstance(field_obj.get("alias"), str) else None
        enums = extract_field_enums(
            name, fname, field_obj.get("description"), total_width, field_obj.get("core-warl")
        )

        parsed_fields.append(
            CsrFieldDef(
                name=fname,
                long_name=long_name,
                alias=field_alias,
                description_summary=summarize_prose(field_obj.get("description")),
                segments=segments,
                lsb=overall_lsb,
                msb=overall_msb,
                width=total_width,
                contiguous=contiguous,
                mask=mask,
                raw_mask=raw_mask,
                type_kind=type_kind,
                effectively_writable=eff_writable,
                is_dynamic=is_dyn,
                reset_value=reset_val,
                defined_by_summary=summarize_defined_by(field_defined_by),
                enum_values=enums,
            )
        )

    parsed_fields.sort(key=lambda f: (f.lsb, f.msb, f.name))

    return CsrDef(
        name=name,
        full_name=full_name,
        alias=alias,
        address=address,
        indirect_address=indirect_address,
        indirect_slot=indirect_slot,
        virtual_address=virtual_address,
        writable=writable,
        priv_mode=priv_mode,
        length=length_str,
        defined_by_summary=summarize_defined_by(defined_by),
        file_name=file_name,
        generated_date=generated_date,
        generated_time=generated_time,
        fields=parsed_fields,
    )


def parse_json_file(json_path: Path, xlen: int) -> tuple[list[CsrDef], dict[str, str], list[str]]:
    """Parse either an aggregated `csr.json` (`{info, csrs}`) or a single CSR JSON (`{info, csr}`)."""
    with json_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)

    if not isinstance(data, dict):
        raise CodegenValidationError(f"Top-level JSON object expected in '{json_path}'.")

    top_info = data.get("info")
    if not isinstance(top_info, dict):
        raise CodegenValidationError(f"Missing top-level 'info' block in '{json_path}'.")

    bundle_meta = {
        "name": str(top_info.get("name") or json_path.name),
        "generated-date": str(top_info.get("generated-date") or "unknown"),
        "generated-time": str(top_info.get("generated-time") or "unknown"),
    }

    unimpl_diffs = data.get("unimplemented-differences") or []
    placeholder_comments: list[str] = []
    if isinstance(unimpl_diffs, list):
        for item in unimpl_diffs:
            if isinstance(item, dict) and isinstance(item.get("comment"), str):
                safe_text = item["comment"].replace("/*", "/ *").replace("*/", "* /")
            placeholder_comments.append(safe_text)

    if "csrs" in data:
        if not isinstance(top_info.get("name"), str) or not top_info["name"].strip():
            raise CodegenValidationError(
                f"Missing or invalid 'info.name' in aggregated bundle '{json_path}'."
            )
        csrs_map = data["csrs"]
        if not isinstance(csrs_map, dict) or not csrs_map:
            raise CodegenValidationError(f"Expected non-empty 'csrs' object in '{json_path}'.")

        parsed_list: list[CsrDef] = []
        for map_key, entry_obj in csrs_map.items():
            if not isinstance(entry_obj, dict):
                raise CodegenValidationError(
                    f"Invalid entry for 'csrs.{map_key}' in '{json_path}': expected JSON object."
                )
            parsed = parse_csr_entry(
                entry_obj,
                source_ctx=f"{json_path}:csrs.{map_key}",
                xlen=xlen,
                fallback_info=top_info,
            )
            if parsed is None:
                continue
            if parsed.name != str(map_key).strip():
                raise CodegenValidationError(
                    f"Key mismatch in '{json_path}': 'csrs.{map_key}' contains CSR '{parsed.name}'."
                )
            parsed_list.append(parsed)
        return parsed_list, bundle_meta, placeholder_comments

    if "csr" in data:
        single = parse_csr_entry(
            data,
            source_ctx=str(json_path),
            xlen=xlen,
            fallback_info=top_info,
        )
        return ([single] if single is not None else []), bundle_meta, placeholder_comments

    raise CodegenValidationError(
        f"Unrecognized CSR JSON schema in '{json_path}': expected 'csrs' or 'csr' top-level key."
    )


def validate_codegen_invariants(core: str, xlen: int, csrs: list[CsrDef]) -> None:
    """Run static architectural, geometric, and symbol-collision checks before code emission."""
    safe_core = sanitize_c_ident(core)
    if not safe_core or not VALID_IDENTIFIER_RE.match(safe_core):
        raise CodegenValidationError(
            f"Target core name '{core}' does not yield a valid C identifier."
        )

    if not csrs:
        raise CodegenValidationError(
            f"No active CSRs resolved for core='{core}', XLEN={xlen}; refusing to emit empty header."
        )

    max_mask = (1 << xlen) - 1
    seen_csr_names: dict[str, str] = {}
    seen_direct_addrs: dict[int, str] = {}
    seen_virtual_addrs: dict[int, str] = {}
    seen_indirect_pairs: dict[tuple[int, int], str] = {}

    for csr in csrs:
        upper_name = csr.name.upper()
        if upper_name in seen_csr_names:
            raise CodegenValidationError(
                f"Case-insensitive CSR name collision: '{seen_csr_names[upper_name]}' vs '{csr.name}'."
            )
        seen_csr_names[upper_name] = csr.name

        if (csr.indirect_address is None) != (csr.indirect_slot is None):
            raise CodegenValidationError(
                f"CSR '{csr.name}' has incomplete indirect address/slot metadata."
            )
        if csr.indirect_address is not None and csr.address is not None:
            raise CodegenValidationError(
                f"CSR '{csr.name}' cannot define both direct and indirect CSR addresses."
            )
        if (
            csr.address is None
            and csr.indirect_address is None
            and csr.virtual_address is None
            and csr.alias is None
        ):
            raise CodegenValidationError(
                f"Non-alias CSR '{csr.name}' has no direct, indirect, or virtual address."
            )

        for addr_label, addr_val in (
            ("address", csr.address),
            ("indirect-address", csr.indirect_address),
            ("virtual-address", csr.virtual_address),
        ):
            if addr_val is not None:
                if ((addr_val >> 10) & 0x3) == 0x3 and csr.writable:
                    raise CodegenValidationError(
                        f"CSR '{csr.name}' {addr_label} 0x{addr_val:03X} encodes read-only "
                        "bits[11:10]==0b11, but 'writable' is true."
                    )

        if csr.address is not None:
            if csr.address in seen_direct_addrs:
                raise CodegenValidationError(
                    f"Duplicate CSR address 0x{csr.address:03X}: "
                    f"'{seen_direct_addrs[csr.address]}' and '{csr.name}'."
                )
            seen_direct_addrs[csr.address] = csr.name

        if csr.virtual_address is not None:
            if csr.virtual_address in seen_virtual_addrs:
                raise CodegenValidationError(
                    f"Duplicate virtual CSR address 0x{csr.virtual_address:03X}: "
                    f"'{seen_virtual_addrs[csr.virtual_address]}' and '{csr.name}'."
                )
            seen_virtual_addrs[csr.virtual_address] = csr.name

        if csr.indirect_address is not None and csr.indirect_slot is not None:
            pair = (csr.indirect_address, csr.indirect_slot)
            if pair in seen_indirect_pairs:
                raise CodegenValidationError(
                    f"Duplicate indirect CSR mapping (0x{pair[0]:03X}, slot {pair[1]}): "
                    f"'{seen_indirect_pairs[pair]}' and '{csr.name}'."
                )
            seen_indirect_pairs[pair] = csr.name

        seen_field_names: dict[str, str] = {}
        occupied_bits: dict[int, str] = {}

        for field in csr.fields:
            upper_fname = field.name.upper()
            if upper_fname in seen_field_names:
                raise CodegenValidationError(
                    f"Case-insensitive field collision in '{csr.name}': "
                    f"'{seen_field_names[upper_fname]}' vs '{field.name}'."
                )
            seen_field_names[upper_fname] = field.name

            if not csr.writable and field.effectively_writable:
                raise CodegenValidationError(
                    f"Writable field '{csr.name}.{field.name}' ({field.type_kind}) "
                    "cannot belong to a read-only CSR."
                )

            if field.mask <= 0 or field.mask > max_mask:
                raise CodegenValidationError(
                    f"Computed mask 0x{field.mask:X} for '{csr.name}.{field.name}' "
                    f"is invalid for XLEN={xlen}."
                )

            for seg in field.segments:
                for bit in range(seg.lsb, seg.msb + 1):
                    if bit in occupied_bits:
                        raise CodegenValidationError(
                            f"Bit {bit} overlap on RV{xlen} in '{csr.name}': "
                            f"'{occupied_bits[bit]}' vs '{field.name}'."
                        )
                    occupied_bits[bit] = field.name


def _csr_sort_key(csr: CsrDef) -> tuple[int, int, str]:
    """Deterministic ordering by architectural address, indirect slot, and CSR name."""
    primary_addr = (
        csr.address
        if csr.address is not None
        else (
            csr.indirect_address
            if csr.indirect_address is not None
            else (csr.virtual_address if csr.virtual_address is not None else (1 << 30))
        )
    )
    slot = csr.indirect_slot if csr.indirect_slot is not None else -1
    return (primary_addr, slot, csr.name)


def load_csrs(json_target: Path, xlen: int) -> tuple[list[CsrDef], dict[str, str], list[str]]:
    """Load, filter by XLEN, deduplicate, and deterministically sort CSR descriptors."""
    if not json_target.exists():
        raise FileNotFoundError(f"CSR JSON path does not exist: {json_target}")

    if json_target.is_file():
        json_files = [json_target]
    elif json_target.is_dir():
        json_files = sorted(json_target.glob("*.json"))
        if not json_files:
            raise CodegenValidationError(f"No .json files found in directory: {json_target}")
    else:
        raise CodegenValidationError(f"Unsupported path type for CSR JSON input: {json_target}")

    csrs: list[CsrDef] = []
    seen_names: dict[str, Path] = {}
    all_comments: list[str] = []
    bundle_meta = {"name": json_target.name, "generated-date": "unknown", "generated-time": "unknown"}

    for path in json_files:
        parsed_entries, meta, comments = parse_json_file(path, xlen=xlen)
        all_comments.extend(comments)
        bundle_meta = meta
        for parsed in parsed_entries:
            if parsed.name in seen_names:
                raise CodegenValidationError(
                    f"Duplicate CSR '{parsed.name}' found in '{path}' "
                    f"(already defined in '{seen_names[parsed.name]}')"
                )
            seen_names[parsed.name] = path
            csrs.append(parsed)

    csrs.sort(key=_csr_sort_key)
    return csrs, bundle_meta, all_comments


def build_bitfield_layout_summary(csr: CsrDef) -> str:
    """Format a compact MSB-to-LSB bitfield map for Doxygen register documentation."""
    if not csr.fields:
        return "unsegmented register"
    parts: list[str] = []
    for fld in reversed(csr.fields):
        span = f"{fld.msb}:{fld.lsb}" if fld.msb != fld.lsb else f"{fld.lsb}"
        parts.append(f"[{span}] {fld.name}")
    return " | ".join(parts)


def render_field_extract_expr(field: CsrFieldDef, reg_expr: str, prefix: str, uint_t: str) -> str:
    """Build a C99 expression extracting a contiguous or segmented field from `reg_expr`."""
    if field.contiguous:
        return f"((({uint_t})({reg_expr}) & {prefix}_MASK) >> {prefix}_LSB)"

    terms: list[str] = []
    packed_offset = 0
    for seg in field.segments:
        seg_mask_lit = f"0x{seg.mask:X}ULL" if seg.msb >= 32 else f"0x{seg.mask:X}U"
        shifted = f"((({uint_t})({reg_expr}) & ({uint_t}){seg_mask_lit}) >> {seg.lsb}U)"
        if packed_offset > 0:
            shifted = f"({shifted} << {packed_offset}U)"
        terms.append(shifted)
        packed_offset += seg.width
    return f"({' | '.join(terms)})"


def render_field_insert_expr(field: CsrFieldDef, val_expr: str, prefix: str, uint_t: str) -> str:
    """Build a C99 expression positioning a value into a contiguous or segmented field."""
    if field.contiguous:
        return f"(((({uint_t})({val_expr})) << {prefix}_LSB) & {prefix}_MASK)"

    terms: list[str] = []
    packed_offset = 0
    for seg in field.segments:
        seg_width_mask = (1 << seg.width) - 1
        seg_w_lit = f"0x{seg_width_mask:X}ULL" if seg.width > 32 else f"0x{seg_width_mask:X}U"
        extracted = f"((({uint_t})({val_expr}) >> {packed_offset}U) & ({uint_t}){seg_w_lit})"
        positioned = f"({extracted} << {seg.lsb}U)" if seg.lsb > 0 else extracted
        terms.append(positioned)
        packed_offset += seg.width
    return f"({' | '.join(terms)})"


def shift_value_into_field(field: CsrFieldDef, logical_val: int) -> int:
    """Compute the shifted bitmask value of `logical_val` inside `field`."""
    if field.contiguous:
        return (logical_val << field.lsb) & field.mask

    shifted = 0
    packed_offset = 0
    for seg in field.segments:
        seg_chunk = (logical_val >> packed_offset) & ((1 << seg.width) - 1)
        shifted |= seg_chunk << seg.lsb
        packed_offset += seg.width
    return shifted & field.mask


def render_header(
    core: str,
    xlen: int,
    csrs: list[CsrDef],
    header_filename: str,
    bundle_meta: dict[str, str],
    placeholder_comments: list[str] | None = None,
) -> str:
    """Render the complete C99 header (`.h`) from the structured templates."""
    safe_core = sanitize_c_ident(core)
    guard = f"CSR_{safe_core}_RV{xlen}_H"
    uint_t = c_uint_type(xlen)
    full_xlen_mask = (1 << xlen) - 1
    full_mask_lit = format_c_hex(full_xlen_mask, xlen)
    zero_lit = f"({uint_t})0U"
    emitted_symbols: set[str] = set()

    def register_symbol(sym: str) -> str:
        if sym in emitted_symbols:
            raise CodegenValidationError(f"Generated C symbol collision detected: '{sym}'")
        emitted_symbols.add(sym)
        return sym

    register_symbol(guard)

    chunks: list[str] = [
        FILE_PROLOGUE_TEMPLATE.substitute(
            header_filename=header_filename,
            core=core,
            xlen=xlen,
            csr_count=len(csrs),
            csr_names_csv=", ".join(c.name for c in csrs),
            bundle_name=bundle_meta["name"],
            bundle_date=bundle_meta["generated-date"],
            bundle_time=bundle_meta["generated-time"],
            guard=guard,
            uint_t=uint_t,
            full_mask_lit=full_mask_lit,
            zero_lit=zero_lit,
        )
    ]

    if placeholder_comments:
        placeholder_lines = [
            "/* ============================================================================",
            f" * Unimplemented Core-Specific CSRs ({core})",
            " * The following CSRs have architectural overrides in the core profile,",
            " * but are not yet implemented in the default CSR library bundle:",
            " * ============================================================================ */",
        ]
        for cmt in placeholder_comments:
            safe_cmt = cmt.replace("/*", "/ *").replace("*/", "* /")
            placeholder_lines.append(f"/* {safe_cmt} */")
        placeholder_lines.append("")
        chunks.append("\n".join(placeholder_lines))

    for csr in csrs:
        csr_macro = sanitize_c_ident(csr.name)
        csr_fn = c_symbol_name(csr.name)
        access_str = "RW" if csr.writable else "RO"

        valid_mask = 0
        write_mask = 0
        ro_mask = 0
        dynamic_mask = 0
        reset_mask = 0
        reset_val = 0

        for fld in csr.fields:
            valid_mask |= fld.mask
            if fld.effectively_writable:
                write_mask |= fld.mask
            else:
                ro_mask |= fld.mask
            if fld.is_dynamic:
                dynamic_mask |= fld.mask
            if fld.reset_value is not None:
                reset_mask |= fld.mask
                reset_val |= shift_value_into_field(fld, fld.reset_value)

        rsvd_mask = (~valid_mask) & full_xlen_mask

        addr_desc_parts: list[str] = []
        if csr.address is not None:
            addr_desc_parts.append(f"0x{csr.address:03X}")
        if csr.indirect_address is not None:
            slot_str = f" (slot {csr.indirect_slot})" if csr.indirect_slot is not None else ""
            addr_desc_parts.append(f"indirect 0x{csr.indirect_address:03X}{slot_str}")
        if csr.virtual_address is not None:
            addr_desc_parts.append(f"virtual 0x{csr.virtual_address:03X}")
        if csr.alias is not None:
            addr_desc_parts.append(f"alias of {csr.alias}")
        addr_summary = " | ".join(addr_desc_parts) if addr_desc_parts else "N/A"

        chunks.append(
            CSR_SECTION_BANNER_TEMPLATE.substitute(
                csr_fn=csr_fn,
                csr_name=csr.name,
                full_name=csr.full_name,
                addr_summary=addr_summary,
                priv_mode=csr.priv_mode,
                access_str=access_str,
                length=csr.length,
                defined_by=csr.defined_by_summary,
                file_name=csr.file_name,
                generated_date=csr.generated_date,
                generated_time=csr.generated_time,
                layout_map=build_bitfield_layout_summary(csr),
            )
        )

        addr_lines: list[str] = []
        addr_macro_name: str | None = None
        if csr.address is not None:
            addr_macro_name = register_symbol(f"RISCV_CSR_{csr_macro}_ADDR")
            addr_lines.append(f"#define {addr_macro_name}           0x{csr.address:03X}U")
        if csr.indirect_address is not None:
            ind_addr_macro = register_symbol(f"RISCV_CSR_{csr_macro}_INDIRECT_ADDR")
            addr_lines.append(f"#define {ind_addr_macro}  0x{csr.indirect_address:03X}U")
            if csr.indirect_slot is not None:
                ind_slot_macro = register_symbol(f"RISCV_CSR_{csr_macro}_INDIRECT_SLOT")
                addr_lines.append(f"#define {ind_slot_macro}  {csr.indirect_slot}U")
        if csr.virtual_address is not None:
            virt_addr_macro = register_symbol(f"RISCV_CSR_{csr_macro}_VIRTUAL_ADDR")
            addr_lines.append(f"#define {virt_addr_macro}   0x{csr.virtual_address:03X}U")
        if addr_lines:
            chunks.append("\n".join(addr_lines) + "\n")

        for suffix in (
            "PRIV_LEVEL",
            "IS_READ_ONLY",
            "FULL_MASK",
            "VALID_MASK",
            "RSVD_MASK",
            "WRITE_MASK",
            "RO_MASK",
            "DYNAMIC_MASK",
            "RESET_MASK",
            "RESET_VAL",
            "MASK_VALID",
            "MASK_WRITABLE",
            "HAS_RESERVED",
        ):
            register_symbol(f"RISCV_CSR_{csr_macro}_{suffix}")

        priv_enc = PRIV_MODE_ENCODING.get(csr.priv_mode, 3)
        is_ro = 0 if csr.writable else 1
        chunks.append(
            CSR_REGISTER_MASKS_TEMPLATE.substitute(
                csr_macro=csr_macro,
                csr_name=csr.name,
                priv_level_u=f"{priv_enc}U",
                is_ro_u=f"{is_ro}U",
                full_mask=full_mask_lit,
                valid_mask=format_c_hex(valid_mask, xlen),
                rsvd_mask=format_c_hex(rsvd_mask, xlen),
                write_mask=format_c_hex(write_mask, xlen),
                ro_mask=format_c_hex(ro_mask, xlen),
                dynamic_mask=format_c_hex(dynamic_mask, xlen),
                reset_mask=format_c_hex(reset_mask, xlen),
                reset_val=format_c_hex(reset_val, xlen),
                uint_t=uint_t,
                zero_lit=zero_lit,
            )
        )

        has_direct_addr = addr_macro_name is not None and csr.address is not None
        if has_direct_addr:
            assert csr.address is not None
            register_symbol(f"static_riscv_csr_read_{csr_fn}")
            chunks.append(
                CSR_READ_PRIMITIVE_TEMPLATE.substitute(
                    csr_name=csr.name,
                    addr_hex=f"{csr.address:03X}",
                    uint_t=uint_t,
                    csr_fn=csr_fn,
                    zero_lit=zero_lit,
                    csr_macro=csr_macro,
                )
            )

            if csr.writable:
                register_symbol(f"RISCV_CSR_SET_IMM_{csr_macro}")
                register_symbol(f"RISCV_CSR_CLEAR_IMM_{csr_macro}")
                for fn_prefix in (
                    "static_riscv_csr_write_",
                    "static_riscv_csr_write_masked_",
                    "static_riscv_csr_swap_",
                    "static_riscv_csr_set_",
                    "static_riscv_csr_read_set_",
                    "static_riscv_csr_clear_",
                    "static_riscv_csr_read_clear_",
                    "static_riscv_csr_update_",
                ):
                    register_symbol(f"{fn_prefix}{csr_fn}")

                chunks.append(
                    CSR_WRITE_PRIMITIVES_TEMPLATE.substitute(
                        csr_macro=csr_macro,
                        csr_name=csr.name,
                        addr_hex=f"{csr.address:03X}",
                        uint_t=uint_t,
                        csr_fn=csr_fn,
                        zero_lit=zero_lit,
                    )
                )

                if (write_mask & reset_mask) != 0:
                    register_symbol(f"static_riscv_csr_reset_{csr_fn}")
                    chunks.append(
                        CSR_RESET_PRIMITIVE_TEMPLATE.substitute(
                            csr_name=csr.name,
                            csr_macro=csr_macro,
                            csr_fn=csr_fn,
                        )
                    )

        for field in csr.fields:
            fld_macro = sanitize_c_ident(field.name)
            fld_fn = c_symbol_name(field.name)
            prefix = f"RISCV_CSR_{csr_macro}_{fld_macro}"
            mask_lit = format_c_hex(field.mask, xlen)
            inv_mask_lit = format_c_hex((~field.mask) & full_xlen_mask, xlen)
            raw_mask_lit = format_c_hex(field.raw_mask, xlen)

            for suffix in (
                "LSB",
                "MSB",
                "SHIFT",
                "WIDTH",
                "RAW_MASK",
                "MASK",
                "INV_MASK",
                "GET",
                "EXTRACT",
                "SET",
                "PREP",
                "CLR",
                "CLEAR",
                "INS",
                "INSERT",
                "MASKED",
                "TEST",
            ):
                register_symbol(f"{prefix}_{suffix}")

            title_extra = f" ({field.long_name})" if field.long_name else ""
            alias_extra = f" [alias of {field.alias}]" if field.alias else ""
            rw_tag = "RW" if field.effectively_writable else "RO"
            rst_str = (
                format_c_hex(field.reset_value, xlen) if field.reset_value is not None else "dynamic"
            )

            fld_lines: list[str] = [
                "/**",
                f" * @brief `{csr.name}.{field.name}`{title_extra}{alias_extra} [{field.msb}:{field.lsb}]",
                f" * @details Access: {rw_tag} ({field.type_kind}) | Reset: {rst_str} | Defined-By: {field.defined_by_summary}",
                f" *          {field.description_summary}",
                " */",
                f"#define {prefix}_LSB             {field.lsb}U",
                f"#define {prefix}_MSB             {field.msb}U",
                f"#define {prefix}_SHIFT           {field.lsb}U",
                f"#define {prefix}_WIDTH           {field.width}U",
                f"#define {prefix}_RAW_MASK        {raw_mask_lit}",
                f"#define {prefix}_MASK            {mask_lit}",
                f"#define {prefix}_INV_MASK        {inv_mask_lit}",
            ]

            if field.width == 1:
                register_symbol(f"{prefix}_BIT")
                fld_lines.append(f"#define {prefix}_BIT             {mask_lit}")
            else:
                register_symbol(f"{prefix}_BIT_MASK")
                shift_mask_lit = f"0x{xlen - 1:X}U"
                fld_lines.append(
                    f"#define {prefix}_BIT_MASK(n)     (((({uint_t})1U) << (({prefix}_LSB + ({uint_t})(n)) & {shift_mask_lit})) & {prefix}_MASK)"
                )

            if field.reset_value is not None:
                register_symbol(f"{prefix}_RESET")
                register_symbol(f"{prefix}_RESET_MASKED")
                shifted_rst = shift_value_into_field(field, field.reset_value)
                fld_lines.append(
                    f"#define {prefix}_RESET           {format_c_hex(field.reset_value, xlen)}"
                )
                fld_lines.append(
                    f"#define {prefix}_RESET_MASKED    {format_c_hex(shifted_rst, xlen)}"
                )

            extract_expr = render_field_extract_expr(field, "reg", prefix, uint_t)
            insert_expr = render_field_insert_expr(field, "val", prefix, uint_t)
            fld_lines.extend(
                [
                    f"#define {prefix}_GET(reg)        {extract_expr}",
                    f"#define {prefix}_EXTRACT(reg)    {prefix}_GET(reg)",
                    f"#define {prefix}_SET(val)        {insert_expr}",
                    f"#define {prefix}_PREP(val)       {prefix}_SET(val)",
                    f"#define {prefix}_CLR(reg)        ((({uint_t})(reg)) & {prefix}_INV_MASK)",
                    f"#define {prefix}_CLEAR(reg)      {prefix}_CLR(reg)",
                    f"#define {prefix}_INS(reg, val)   ((((({uint_t})(reg)) & {prefix}_INV_MASK) | {prefix}_SET(val)))",
                    f"#define {prefix}_INSERT(reg, val) {prefix}_INS(reg, val)",
                    f"#define {prefix}_MASKED(reg)     ((({uint_t})(reg)) & {prefix}_MASK)",
                    f"#define {prefix}_TEST(reg)       ((((({uint_t})(reg)) & {prefix}_MASK) != {zero_lit}))",
                ]
            )

            if field.width == 1:
                register_symbol(f"{prefix}_IS_SET")
                register_symbol(f"{prefix}_IS_CLEAR")
                register_symbol(f"{prefix}_TOGGLE")
                fld_lines.extend(
                    [
                        f"#define {prefix}_IS_SET(reg)     ((((({uint_t})(reg)) & {prefix}_MASK) != {zero_lit}))",
                        f"#define {prefix}_IS_CLEAR(reg)   ((((({uint_t})(reg)) & {prefix}_MASK) == {zero_lit}))",
                        f"#define {prefix}_TOGGLE(reg)     ((({uint_t})(reg)) ^ {prefix}_MASK)",
                    ]
                )

            for enum_label, enum_val in field.enum_values:
                register_symbol(f"{prefix}_VAL_{enum_label}")
                register_symbol(f"{prefix}_{enum_label}")
                shifted_enum_val = shift_value_into_field(field, enum_val)
                fld_lines.append(
                    f"#define {prefix}_VAL_{enum_label}    {format_c_hex(enum_val, xlen)}"
                )
                fld_lines.append(
                    f"#define {prefix}_{enum_label}        {format_c_hex(shifted_enum_val, xlen)}"
                )

            fld_lines.append("")

            if has_direct_addr:
                read_fld_fn = register_symbol(f"static_riscv_csr_read_{csr_fn}_{fld_fn}")
                fld_lines.extend(
                    [
                        "/**",
                        f" * @brief Reads bitfield `{csr.name}.{field.name}` [{field.msb}:{field.lsb}].",
                        f" * @return Extracted `{field.name}` field value.",
                        " */",
                        "__attribute__((always_inline))",
                        f"static inline {uint_t} {read_fld_fn}(void)",
                        "{",
                        f"    return {prefix}_GET(static_riscv_csr_read_{csr_fn}());",
                        "}",
                        "",
                    ]
                )

                if field.width == 1:
                    is_set_fn = register_symbol(f"static_riscv_csr_is_{csr_fn}_{fld_fn}_set")
                    fld_lines.extend(
                        [
                            "/**",
                            f" * @brief Tests whether 1-bit field `{csr.name}.{field.name}` [{field.lsb}] is set.",
                            f" * @return `true` if `{field.name}` is 1, `false` otherwise.",
                            " */",
                            "__attribute__((always_inline))",
                            f"static inline bool {is_set_fn}(void)",
                            "{",
                            f"    return {prefix}_IS_SET(static_riscv_csr_read_{csr_fn}());",
                            "}",
                            "",
                        ]
                    )

                if field.effectively_writable and csr.writable:
                    write_fld_fn = register_symbol(f"static_riscv_csr_write_{csr_fn}_{fld_fn}")
                    set_fld_fn = register_symbol(f"static_riscv_csr_set_{csr_fn}_{fld_fn}")
                    clear_fld_fn = register_symbol(f"static_riscv_csr_clear_{csr_fn}_{fld_fn}")

                    fld_lines.extend(
                        [
                            "/**",
                            f" * @brief Updates bitfield `{csr.name}.{field.name}` [{field.msb}:{field.lsb}].",
                            f" * @param value New value for `{field.name}`.",
                            " */",
                            "__attribute__((always_inline))",
                            f"static inline void {write_fld_fn}({uint_t} value)",
                            "{",
                        ]
                    )

                    if field.width == 1:
                        fld_lines.extend(
                            [
                                f"    if ((value & ({uint_t})1U) != {zero_lit})",
                                "    {",
                                f"        static_riscv_csr_set_{csr_fn}({prefix}_MASK);",
                                "    }",
                                "    else",
                                "    {",
                                f"        static_riscv_csr_clear_{csr_fn}({prefix}_MASK);",
                                "    }",
                            ]
                        )
                    else:
                        fld_lines.extend(
                            [
                                f"    {uint_t} reg_val = static_riscv_csr_read_{csr_fn}();",
                                f"    reg_val = {prefix}_INS(reg_val, value);",
                                f"    static_riscv_csr_write_{csr_fn}(reg_val);",
                            ]
                        )

                    fld_lines.extend(
                        [
                            "}",
                            "",
                            "/**",
                            f" * @brief Atomically sets bits within `{csr.name}.{field.name}` [{field.msb}:{field.lsb}].",
                            f" * @param value Bit pattern to set inside `{field.name}`.",
                            " */",
                            "__attribute__((always_inline))",
                            f"static inline void {set_fld_fn}({uint_t} value)",
                            "{",
                            f"    static_riscv_csr_set_{csr_fn}({prefix}_SET(value));",
                            "}",
                            "",
                            "/**",
                            f" * @brief Atomically clears bits within `{csr.name}.{field.name}` [{field.msb}:{field.lsb}].",
                            f" * @param value Bit pattern to clear inside `{field.name}`.",
                            " */",
                            "__attribute__((always_inline))",
                            f"static inline void {clear_fld_fn}({uint_t} value)",
                            "{",
                            f"    static_riscv_csr_clear_{csr_fn}({prefix}_SET(value));",
                            "}",
                            "",
                        ]
                    )

                    if field.width == 1:
                        enable_fn = register_symbol(f"static_riscv_csr_enable_{csr_fn}_{fld_fn}")
                        disable_fn = register_symbol(f"static_riscv_csr_disable_{csr_fn}_{fld_fn}")
                        fld_lines.extend(
                            [
                                "/**",
                                f" * @brief Atomically sets 1-bit field `{csr.name}.{field.name}` [{field.lsb}] to 1.",
                                " */",
                                "__attribute__((always_inline))",
                                f"static inline void {enable_fn}(void)",
                                "{",
                                f"    static_riscv_csr_set_{csr_fn}({prefix}_MASK);",
                                "}",
                                "",
                                "/**",
                                f" * @brief Atomically clears 1-bit field `{csr.name}.{field.name}` [{field.lsb}] to 0.",
                                " */",
                                "__attribute__((always_inline))",
                                f"static inline void {disable_fn}(void)",
                                "{",
                                f"    static_riscv_csr_clear_{csr_fn}({prefix}_MASK);",
                                "}",
                                "",
                            ]
                        )

            chunks.append("\n".join(fld_lines))

        chunks.append(f"/** @}} */ /* end of riscv_csr_{csr_fn} */\n")

    chunks.append(FILE_EPILOGUE_TEMPLATE.substitute(guard=guard))
    return "\n".join(chunks)


def verify_rendered_header(header_text: str, core: str, xlen: int) -> None:
    """Post-render static verification of C99 header structural integrity."""
    safe_core = sanitize_c_ident(core)
    guard = f"CSR_{safe_core}_RV{xlen}_H"

    if f"#ifndef {guard}" not in header_text or f"#define {guard}" not in header_text:
        raise CodegenValidationError(f"Post-render check failed: missing header guard '{guard}'.")
    if f"#endif /* {guard} */" not in header_text:
        raise CodegenValidationError(
            f"Post-render check failed: missing closing #endif for '{guard}'."
        )
    if header_text.count("/*") != header_text.count("*/"):
        raise CodegenValidationError("Post-render check failed: unbalanced C block comments in .h.")
    if header_text.count('extern "C" {') != 1:
        raise CodegenValidationError(
            'Post-render check failed: missing or duplicate extern "C" block.'
        )

    for line_no, raw_line in enumerate(header_text.splitlines(), start=1):
        stripped = raw_line.strip()
        if stripped.startswith(("/*", "*", "//", "#")):
            continue
        if re.search(r"\b(?:None|null|NaN)\b", stripped):
            raise CodegenValidationError(
                f"Post-render check failed in .h at line {line_no}: unresolved token in '{stripped}'."
            )


def main(argv: list[str] | None = None) -> int:
    """Entry point for C99 CSR header generation."""
    args = parse_args(argv)
    out_h_path = Path(args.out_file)

    try:
        csrs, bundle_meta, placeholder_comments = load_csrs(Path(args.json_target), xlen=args.xlen)
        validate_codegen_invariants(core=args.core, xlen=args.xlen, csrs=csrs)
        header_code = render_header(
            core=args.core,
            xlen=args.xlen,
            csrs=csrs,
            header_filename=out_h_path.name,
            bundle_meta=bundle_meta,
            placeholder_comments=placeholder_comments,
        )
        verify_rendered_header(header_code, core=args.core, xlen=args.xlen)
    except (FileNotFoundError, ValueError, json.JSONDecodeError, CodegenValidationError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    out_h_path.parent.mkdir(parents=True, exist_ok=True)
    out_h_path.write_text(header_code, encoding="utf-8")

    print(
        f"Generated CSR header for [xlen:{args.xlen}, core:{args.core}] "
        f"({len(csrs)} active CSR(s)) -> {out_h_path}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())