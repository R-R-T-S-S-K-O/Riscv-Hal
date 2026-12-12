# CSRs Generation Toolchain

This document describes the architecture, normative sources, data transformation workflow, core-profile resolution engine, static verification mechanisms, and C99 code-generation contract implemented in the RISC-V **Control and Status Registers (CSRs)** generation toolchain.

The toolchain is designed with **traceability, determinism, and verifiability** as core objectives and is intended for **safety-critical** contexts (although the tools are not yet formally qualified for such environments). Every hardware/architectural definition translated into C99 code (and subsequently exposed to Rust via `bindgen`) is traced back to official RISC-V specifications and verified against static schema, addressing, bit-geometry, core-compatibility, and symbol-safety invariants prior to emitting final artifacts.

## 1. Pipeline Architecture

Code generation is structured into decoupled stages executed across four deterministic Python tools, isolating per-configuration build artifacts inside `.build/gen/<core>_rv<xlen>/`:

```text
+-------------------+      +---------------------+      +------------------------+
|  UDB Spec (.yaml) | ---> |   gen_csr_json.py   | ---> | Individual CSR (.json) |
+-------------------+      +---------------------+      +------------------------+
                                     ^                               |
                                     |                               v
                           +-------------------+        +------------------------+
                           | csr_template.json |        |   merge_csrs_json.py   |
                           +-------------------+        +------------------------+
                                                                     |
                                                                     v
+-------------------+      +---------------------+      +------------------------+
| <core>_core.json  | ---> | resolve_core_csrs.py| <--- |   Per-Build csrs.json  |
| & Core Custom CSR |      +---------------------+      +------------------------+
+-------------------+                 |
                                      v
+-------------------+      +---------------------+      +------------------------+
|   Final Header    | <--- |  csrs_gen_header.py | <--- |  csrs_<core>.json (or  |
|  (.h / bindgen)   |      +---------------------+      |  base csrs.json)       |
+-------------------+                                   +------------------------+
```

1. **Stage 1A — Single-CSR Extraction & Static Validation (`YAML` + `Template` $\rightarrow$ `JSON`):**
   [`gen_csr_json.py`](../../../codegen/csrs/gen_csr_json.py) ingests a single register specification from `riscv-unified-db`, normalizes it according to [`csr_template.json`](../../../codegen/csrs/templates/csr_template.json), enforces structural and architectural static checks, and emits an individual canonical descriptor (`codegen/csrs/generated/<csr>.json`).

2. **Stage 1B — Bundle Aggregation & Cross-CSR Validation (`*.json` $\rightarrow$ `csrs.json`):**
   [`merge_csrs_json.py`](../../../codegen/csrs/merge_csrs_json.py) discovers individual CSR JSON descriptors, applies optional privilege or register filters, verifies cross-register uniqueness (no duplicate names, direct/virtual addresses, or indirect `(address, slot)` pairs), sorts registers deterministically, and atomically writes the aggregated `csrs.json` bundle inside the active per-configuration build directory (`.build/gen/<core>_rv<xlen>/csrs.json`).

3. **Stage 1C — Core-Specific Profile Resolution (`csrs.json` + `<core>_core.json` $\rightarrow$ `csrs_<core>.json`):**
   When targeting a specific core profile (e.g., `hazard3`), [`resolve_core_csrs.py`](../../../codegen/csrs/resolve_core_csrs.py) filters out registers unsupported by the core, verifies whether core-specific `differences` exist in the baseline bundle (leaving comment placeholders if unimplemented), resolves collisions in favor of the core, merges custom core CSRs, and emits `.build/gen/<core>_rv<xlen>/csrs_<core>.json`.

4. **Stage 2 — Target-Specific C99 Header Generation (`csrs[_<core>].json` $\rightarrow$ `.h`):**
   [`csrs_gen_header.py`](../../../codegen/csrs/csrs_gen_header.py) consumes the active bundle (`csrs_<core>.json` when a core profile is present, or `csrs.json` for `generic`) for a target `--core` and `--xlen` (`32`, `64`, or `128`), filters registers and bitfields applicable to that XLEN, computes register- and field-level bitmasks, and emits a self-contained C99 header (`.build/gen/<core>_rv<xlen>/csrs_<core>_rv<xlen>.h`) ready for direct C inclusion and Rust `bindgen` FFI binding generation.

> **Verification Boundary:** Stage 1 and Stage 2 checks guarantee conformance to the syntactic, type, addressing, bit-geometry, core-profile, and C99 symbol-uniqueness rules encoded in the validators; semantic fidelity to the RISC-V ISA and vendor core RTL remains anchored by direct traceability to official specifications and independent review of generated artifacts.

## 2. Official Normative Sources

To ensure traceability to reference documentation and adherence to the RISC-V specifications, the toolchain combines official RISC-V standards with core-specific architectural specifications:

### 2.1 RISC-V Unified Database (`riscv-unified-db`)

Machine-readable definitions of registers, bitfields, and extension constraints are sourced from the official unified database maintained by RISC-V International:

* **Repository:** [riscv-unified-db (`spec/std/isa/csr`)](https://github.com/riscv/riscv-unified-db/tree/main/spec/std/isa/csr)

The `.yaml` files provide formal specifications for addresses, register widths (`MXLEN`, `SXLEN`, `32`, `64`, `128`), privilege modes, bit locations across RV32/RV64/RV128, access modes (`RW`, `RW-R`, `RW-H`, `RW-RH`, `RO`, `RO-H`, `WLRL`, `WARL`, `WPRI`), reset values, and UDB IDL expressions (`type()`, `reset_value()`, `sw_read()`, `sw_write()`).

### 2.2 RISC-V Instruction Set Manual — Volume II: Privileged Architecture

Alongside the `.yaml` files, direct reference is made to the official Privileged Architecture manual for independent verification of architectural invariants, CSR address allocation tables, and hardware/software semantics of system registers:

* **Specification:** [RISC-V Instruction Set Manual, Volume II: Privileged Architecture (PDF)](https://docs.riscv.org/reference/isa/_attachments/riscv-privileged.pdf)

* **Reference Sections:** Chapter 2 (*Control and Status Registers (CSRs)*, CSR address allocation table), Chapter 3 (*Machine-Level ISA*), and Supervisor-Level CSR chapters.

### 2.3 Core-Specific Architectural Specifications (e.g., Hazard3)

Per-core microarchitectural profiles and vendor custom CSR specifications are maintained in dedicated core repositories mounted as Git submodules under `cores/<core>/`:

* **Hazard3 Core Repository (`cores/hazard3/`):** [Wren6991/Hazard3 (`doc/sections`)](https://github.com/Wren6991/Hazard3/tree/stable/doc/sections) (`v1.1.1`)
* **Standalone HAL Submodule:** `hazard3-hal` mounted at `cores/hazard3/` (Apache-2.0 licensed), providing `cores/hazard3/hazard3_core.json`, core headers under `cores/hazard3/include/`, and optional standalone core CSR `.yaml`/`.json` definitions.

## 3. Generation Directory Layout

All scripts, source specifications, templates, and intermediate per-register descriptors reside under [`codegen/csrs/`](../../../codegen/csrs/), core profiles live under `cores/<core>/`, and per-configuration build outputs are isolated under `.build/gen/<core>_rv<xlen>/`:

```text
riscv_hal/
├── codegen/csrs/
│   ├── sourcefiles/               # Official .yaml files extracted from riscv-unified-db (read-only)
│   │   ├── mcause.yaml
│   │   ├── medeleg.yaml
│   │   ├── mepc.yaml
│   │   ├── mhartid.yaml
│   │   ├── mideleg.yaml
│   │   ├── mie.yaml
│   │   ├── mip.yaml
│   │   ├── misa.yaml
│   │   ├── mscratch.yaml
│   │   ├── mstatus.yaml
│   │   ├── mstatush.yaml
│   │   ├── mtval.yaml
│   │   ├── mtvec.yaml
│   │   ├── scause.yaml
│   │   ├── sepc.yaml
│   │   ├── sie.yaml
│   │   ├── sip.yaml
│   │   ├── sscratch.yaml
│   │   ├── sstatus.yaml
│   │   ├── stval.yaml
│   │   └── stvec.yaml
│   ├── templates/                 # Formal JSON schema contracts & CMake wrapper templates
│   │   ├── csr_template.json
│   │   ├── riscv_csrs.h.in
│   │   └── riscv_csrs.c.in        # (Optional) CMake C wrapper template
│   ├── generated/                 # Statically validated intermediate .json descriptors
│   │   └── *.json                 # Individual validated CSR descriptors
│   ├── final/                     # Optional manual export directory for C99 headers
│   ├── gen_csr_json.py            # Stage 1A: YAML -> individual canonical JSON + static validator
│   ├── merge_csrs_json.py         # Stage 1B: Individual JSONs -> per-build csrs.json bundle
│   ├── resolve_core_csrs.py       # Stage 1C: Base csrs.json + <core>_core.json -> csrs_<core>.json
│   └── csrs_gen_header.py         # Stage 2: Canonical JSON -> target C99 header (.h)
├── cores/
│   └── hazard3/                   # Git submodule (`hazard3-hal`, Apache-2.0)
│       ├── hazard3_core.json      # Hazard3 architectural profile, diffs & custom CSRs
│       ├── CMakeLists.txt
│       ├── LICENSE
│       └── include/
│           └── riscv_hazard3.h
├── Documentation/codegen/csrs/
│   └── csrs_generation.md         # This document
└── .build/gen/
    ├── generic_rv32/              # Per-build artifacts for TARGET_PROC=generic, TARGET_XLEN=32
    │   ├── csrs.json
    │   ├── csrs_generic_rv32.h
    │   └── riscv_csrs.h
    └── hazard3_rv32/              # Per-build artifacts for TARGET_PROC=hazard3, TARGET_XLEN=32
        ├── csrs.json
        ├── csrs_hazard3.json
        ├── csrs_hazard3_rv32.h
        └── riscv_csrs.h
```

> **Quick Links to Project Directories & Contracts:**
>
> * **Source YAML Directory:** [`codegen/csrs/sourcefiles/`](../../../codegen/csrs/sourcefiles/)
> * **Templates Directory:** [`codegen/csrs/templates/`](../../../codegen/csrs/templates/)
> * **Schema Template:** [`codegen/csrs/templates/csr_template.json`](../../../codegen/csrs/templates/csr_template.json)
> * **Generated JSON Directory:** [`codegen/csrs/generated/`](../../../codegen/csrs/generated/)
> * **Core Profiles Directory:** [`cores/`](../../../cores/)
> * **Optional Export Headers Directory:** [`codegen/csrs/final/`](../../../codegen/csrs/final/)

## 4. Scope of Implemented CSRs

Implementation proceeds by functional privilege subsystems rather than bulk-generating unverified registers. Currently, **20 CSRs** across **Supervisor-Level** and **Machine-Level** trap setup, trap handling, and hardware identification are validated and actively emitted into the bundle (with `medeleg` already staged in `sourcefiles/` and `generated/`).

### 4.1 Supervisor Trap Setup & Handling

| Address | Access | Register | Description | Status | Source / Descriptor |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `0x100` | `SRW` | `sstatus` | Supervisor status register | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/sstatus.yaml) · [JSON](../../../codegen/csrs/generated/sstatus.json) |
| `0x104` | `SRW` | `sie` | Supervisor interrupt-enable register | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/sie.yaml) · [JSON](../../../codegen/csrs/generated/sie.json) |
| `0x105` | `SRW` | `stvec` | Supervisor trap handler base address | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/stvec.yaml) · [JSON](../../../codegen/csrs/generated/stvec.json) |
| `0x140` | `SRW` | `sscratch` | Supervisor scratch register | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/sscratch.yaml) · [JSON](../../../codegen/csrs/generated/sscratch.json) |
| `0x141` | `SRW` | `sepc` | Supervisor exception program counter | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/sepc.yaml) · [JSON](../../../codegen/csrs/generated/sepc.json) |
| `0x142` | `SRW` | `scause` | Supervisor trap cause | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/scause.yaml) · [JSON](../../../codegen/csrs/generated/scause.json) |
| `0x143` | `SRW` | `stval` | Supervisor trap value | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/stval.yaml) · [JSON](../../../codegen/csrs/generated/stval.json) |
| `0x144` | `SRW` | `sip` | Supervisor interrupt pending | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/sip.yaml) · [JSON](../../../codegen/csrs/generated/sip.json) |

### 4.2 Machine Information, Trap Setup & Trap Handling

| Address | Access | Register | Description | Status | Source / Descriptor |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `0x300` | `MRW` | `mstatus` | Machine status register | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/mstatus.yaml) · [JSON](../../../codegen/csrs/generated/mstatus.json) |
| `0x301` | `MRW` | `misa` | ISA and extensions | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/misa.yaml) · [JSON](../../../codegen/csrs/generated/misa.json) |
| `0x302` | `MRW` | `medeleg` | Machine exception delegation register | *Staged / Planned* | [YAML](../../../codegen/csrs/sourcefiles/medeleg.yaml) · [JSON](../../../codegen/csrs/generated/medeleg.json) |
| `0x303` | `MRW` | `mideleg` | Machine interrupt delegation register | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/mideleg.yaml) · [JSON](../../../codegen/csrs/generated/mideleg.json) |
| `0x304` | `MRW` | `mie` | Machine interrupt-enable register | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/mie.yaml) · [JSON](../../../codegen/csrs/generated/mie.json) |
| `0x305` | `MRW` | `mtvec` | Machine trap handler base address | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/mtvec.yaml) · [JSON](../../../codegen/csrs/generated/mtvec.json) |
| `0x306` | `MRW` | `mcounteren` | Machine counter enable | *Planned* | — |
| `0x310` | `MRW` | `mstatush` | Additional machine status register (RV32 only) | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/mstatush.yaml) · [JSON](../../../codegen/csrs/generated/mstatush.json) |
| `0x312` | `MRW` | `medelegh` | Upper 32 bits of `medeleg` (RV32 only) | *Planned* | — |
| `0x340` | `MRW` | `mscratch` | Machine scratch register | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/mscratch.yaml) · [JSON](../../../codegen/csrs/generated/mscratch.json) |
| `0x341` | `MRW` | `mepc` | Machine exception program counter | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/mepc.yaml) · [JSON](../../../codegen/csrs/generated/mepc.json) |
| `0x342` | `MRW` | `mcause` | Machine trap cause | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/mcause.yaml) · [JSON](../../../codegen/csrs/generated/mcause.json) |
| `0x343` | `MRW` | `mtval` | Machine trap value | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/mtval.yaml) · [JSON](../../../codegen/csrs/generated/mtval.json) |
| `0x344` | `MRW` | `mip` | Machine interrupt pending | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/mip.yaml) · [JSON](../../../codegen/csrs/generated/mip.json) |
| `0x34A` | `MRW` | `mtinst` | Machine trap instruction transformed | *Planned* | — |
| `0x34B` | `MRW` | `mtval2` | Machine second trap value | *Planned* | — |
| `0xF14` | `MRO` | `mhartid` | Hardware thread ID | **Validated** | [YAML](../../../codegen/csrs/sourcefiles/mhartid.yaml) · [JSON](../../../codegen/csrs/generated/mhartid.json) |

## 5. Stage 1A: From `.yaml` to Individual `.json` (`gen_csr_json.py`)

[`gen_csr_json.py`](../../../codegen/csrs/gen_csr_json.py) transforms a heterogeneous `riscv-unified-db` `.yaml` specification into a strictly typed and normalized `.json` descriptor.

### 5.1 Command-Line Usage

```bash
python3 codegen/csrs/gen_csr_json.py <path_to_file.yaml> <destination_directory> <path_to_template.json>
```

**Example (from repository root):**

```bash
python3 codegen/csrs/gen_csr_json.py \
  codegen/csrs/sourcefiles/mcause.yaml \
  codegen/csrs/generated \
  codegen/csrs/templates/csr_template.json
```

> **Fail-Fast Behavior:** If any schema constraint or static check fails, the script aborts immediately with exit code `1`, prints diagnostics to `stderr` identifying the exact offending node path, and writes no output file.

### 5.2 Internal Execution Workflow

1. **Input File Verification (`verify_file`):** Verifies the existence and regular-file status of both the source `.yaml` file and [`csr_template.json`](../../../codegen/csrs/templates/csr_template.json).

2. **Dynamic Recursive Template Parsing (`parse_template_node`):** Builds an Abstract Syntax Tree (AST) of the `"template"` section without hardcoded keys, classifying every node into:
   * **`object`**: dictionary with fixed keys (`properties`) or a dynamic map with a `<...>` placeholder (`dynamic_properties`, such as `<field_name>`).
   * **`list`**: typed array with an item schema (`items`).
   * **`scalar`**: leaf node with `|`-delimited alternatives (primitive tokens `str`, `str[]`, `code`, `int`, `bool`, literal enums, and a `nullable` flag when `null` is present).
   * **`reference`**: recursive back-reference enclosed in `<...>` (e.g., `<recursive defined-by node>`).
   * **`literal`**: exact constant value.

3. **Static Template Validation (`validate_template_definition`):** Verifies template integrity before reading any YAML input (no empty objects, no mixing of static and dynamic keys in the same object, no duplicate/empty scalar options, and full resolvability of all `<...>` references).

4. **YAML Ingestion (`load_yaml_file`):** Parses the `.yaml` input. Includes an automatic extractor for files downloaded as GitHub HTML blob pages (`react-app.embeddedData`), extracting `rawLines` verbatim.

5. **Canonical Normalization (`build_object_from_schema`):** Maps UDB fields onto the template key order, explicitly setting absent optional properties to `null`:
   * **Addresses:** Formats integer or string CSR addresses into zero-padded uppercase hexadecimal (`0x342`).
   * **`definedBy` Constraints:** Normalizes bare extension strings, lists, negations (`not`), `xlen` gates, and boolean combinator trees (`allOf`, `anyOf`, `oneOf`) into a uniform `{ "op", "xlen", "extensions", "conditions" }` tree.
   * **Bitfield Types & Resets:** Unifies static access strings (`type: RW-RH`, shorthand `RWH` $\rightarrow$ `RW-H`) and IDL blocks (`type()` $\rightarrow$ `kind: "DYNAMIC"`), as well as integer resets (`kind: "int"`), Verilog sized literals (`2'b11` $\rightarrow$ `kind: "bit-literal"`), symbolic constants (`UNDEFINED_LEGAL` $\rightarrow$ `kind: "symbolic"`), and dynamic reset functions (`reset_value()` $\rightarrow$ `kind: "dynamic"`).

6. **Prose & Line-Ending Normalization (`clean_asciidoc_prose`, `normalize_text_block`):** Strips embedded Ruby (`<% ... %>`) template directives from UDB AsciiDoc descriptions, converts line endings to `LF` (`\n`), and strips trailing whitespace per line.

7. **Deterministic Bitfield Ordering (`sort_fields_deterministically`):** Orders bitfields within `fields` by ascending least significant bit (`lsb`), ascending `msb`, and lexicographically by field name.

8. **Schema Conformance Validation (`validate_against_schema`):** Validates every property of the reconstructed `csr` object against the types, enums, and nullability rules in the template AST.

9. **Architectural & Geometric Static Checks (`run_static_generation_checks`):** Executes domain-specific hardware consistency checks prior to UTF-8 JSON serialization (`indent=2`, `allow_nan=False`).

### 5.3 Individual JSON Descriptor Format & Determinism

Each file emitted under [`codegen/csrs/generated/`](../../../codegen/csrs/generated/) (`<csr_name>.json`) separates execution metadata (`info`) from the canonical architectural payload (`csr`):

```json
{
  "info": {
    "file-name": "mcause.json",
    "csr-name": "mcause",
    "generated-date": "MM/DD/YYYY",
    "generated-time": "HH:MM:SS"
  },
  "csr": {
    "name": "mcause",
    "full-name": "Machine Cause",
    "alias": null,
    "address": "0x342",
    "indirect-address": null,
    "indirect-slot": null,
    "virtual-address": null,
    "writable": true,
    "priv-mode": "M",
    "length": "MXLEN",
    "description": "...",
    "defined-by": { "...": "..." },
    "sw-read": null,
    "sw-write": null,
    "fields": { "...": "..." }
  }
}
```

* **`csr` Block (100% Deterministic):** Given identical `.yaml` and [`csr_template.json`](../../../codegen/csrs/templates/csr_template.json) inputs, key ordering, bitfield ordering, normalized prose, hexadecimal literals, and `defined-by` ASTs are byte-for-byte reproducible.
* **`info` Block (Audit Metadata):** Records generation date/time for traceability without affecting C code generation downstream.

### 5.4 Static Checks Enforced in Stage 1A

| Category | Check Performed | Verified Rule |
| :--- | :--- | :--- |
| **Schema & Types** | Key completeness | No missing or unexpected keys relative to `csr_template.json`. |
| **Schema & Types** | Nullability & primitives | Non-nullable fields cannot be `null`; `int`, `bool`, `str`, `str[]`, and `code` are strictly checked (excluding Python's `bool` from `int`). |
| **Identifiers** | C/Rust symbol syntax | `csr.name` and every key in `fields` must match `^[a-zA-Z_][a-zA-Z0-9_]*$`. |
| **Identifiers** | Case-insensitive collisions | Disallows two bitfields in the same CSR differing only by case (e.g., `INT` vs. `int`). |
| **Addressing** | 12-bit address bounds | Every address (`address`, `indirect-address`, `virtual-address`) must match `^0x[0-9A-Fa-f]+$` and fall within `0x000..0xFFF`. |
| **Addressing** | Mutual exclusivity | A CSR cannot declare both `address` and `indirect-address`; `indirect-address` and `indirect-slot` ($\ge 0$) must be both present or both `null`. |
| **RISC-V Architecture** | Read-only encoding | Per the Privileged Spec (`bits[11:10] == 0b11`, addresses `0xC00..0xFFF`), a read-only CSR cannot set `writable: true` or declare writable bitfields (`RW`, `RW-R`, `RW-H`, `RW-RH`, `WLRL`, `WARL`). |
| **Bitfield Geometry** | `location` exclusivity | A field cannot mix XLEN-invariant `location` with `rv32-location` / `rv64-location` / `rv128-location`. |
| **Bitfield Geometry** | Width bounds (`XLEN`) | For every active XLEN (`32`, `64`, `128`), each `msb-lsb` range must satisfy $0 \le \text{lsb} \le \text{msb} < \text{XLEN}$. |
| **Bitfield Geometry** | Bit overlap detection | Within each XLEN, no bit may be assigned twice to the same field or shared across two concurrently active fields. |
| **Reset Values** | Bit-width capacity | Integer reset values ($\ge 0$) must satisfy $\text{value} < 2^{\text{width}}$; Verilog literals (`<w>'<base><digits>`) must match field width and not exceed $2^w - 1$. |
| **`defined-by` Logic** | Operator arity | `none` must be empty; `leaf` requires `xlen` or an extension; `allOf`/`anyOf`/`oneOf` require $\ge 1$ condition; `not` requires exactly $1$ condition. |

## 6. Stage 1B: Aggregating & Cross-Validating CSR Bundles (`merge_csrs_json.py`)

[`merge_csrs_json.py`](../../../codegen/csrs/merge_csrs_json.py) consolidates individual `{info, csr}` JSON files into a single validated `csrs.json` bundle inside the per-configuration build directory (`.build/gen/<core>_rv<xlen>/csrs.json`) while verifying cross-register architectural uniqueness.

### 6.1 Command-Line Usage & Options

```bash
python3 codegen/csrs/merge_csrs_json.py [OPTIONS]
```

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--in-dir DIR` | Script directory | Directory scanned for individual `*.json` CSR descriptors. |
| `--files FILE ...` | `None` | Explicit list of individual CSR `.json` files to merge (overrides `--in-dir` scan). |
| `--out FILE` | `<script_dir>/csr.json` | Output path for the aggregated JSON bundle (set to `.build/gen/<core>_rv<xlen>/csrs.json` by CMake). |
| `--csrs CSV` | `None` | Comma-separated subset of CSR names to include (e.g., `mstatus,mtvec,mepc,mcause`). Fails if any requested CSR is missing. |
| `--priv {M,S,VS,U,D}` | `None` | Optional filter keeping only CSRs matching the specified privilege mode. |
| `--exclude FILE ...` | `[]` | Additional filenames to ignore when scanning `--in-dir` (`csr.json` and `--out` are always excluded automatically). |
| `--deterministic` | `False` | Emits fixed placeholder timestamps (`"01/01/1970"`, `"00:00:00"`) in the bundle `info` block for bit-identical builds. |
| `--check-only` | `False` | Validates all selected inputs without writing the output bundle. |

**Example (from repository root):**

```bash
python3 codegen/csrs/merge_csrs_json.py \
  --files codegen/csrs/generated/*.json \
  --out .build/gen/generic_rv32/csrs.json \
  --deterministic
```

### 6.2 Cross-CSR Validation, Deterministic Ordering & Atomic Serialization

* **Per-Entry Re-Verification (`normalize_and_validate_entry`):** Re-validates `csr.name`, `priv-mode` (`M`, `S`, `VS`, `U`, `D`), `length` (`MXLEN`, `SXLEN`, `VSXLEN`, `UXLEN`, `DXLEN`, `32`, `64`, `128`), boolean `writable`, 12-bit address ranges, read-only `bits[11:10] == 0b11` rules, and RV32/RV64 bitfield geometry and reset widths.
* **Bundle-Wide Uniqueness Checks:** Rejects any bundle containing:
  * Duplicate CSR names across input files.
  * Duplicate direct CSR addresses (`address`).
  * Duplicate virtual CSR addresses (`virtual-address`).
  * Duplicate indirect CSR mappings (`(indirect-address, indirect-slot)` pairs).
* **Deterministic Sorting:** Orders CSR entries by `(primary_addr, indirect_slot_or_-1, name)`, ensuring consistent ordering in `csrs.json` and downstream C headers regardless of filesystem directory traversal order.
* **Atomic Write & Round-Trip Verification:** Serializes the bundle to `<out>.tmp`, atomically replaces `--out` via `Path.replace()`, and re-parses the written file to confirm `info.total-csrs` matches the serialized map length.

### 6.3 Aggregated `csrs.json` Structure

```json
{
  "info": {
    "name": "csrs.json",
    "generated-date": "01/01/1970",
    "generated-time": "00:00:00",
    "total-csrs": 20,
    "csr-list": ["sstatus", "sie", "..."]
  },
  "csrs": {
    "sstatus": {
      "info": { "...": "..." },
      "csr": { "...": "..." }
    }
  }
}
```

## 7. Stage 1C: Core-Specific Profile Resolution (`resolve_core_csrs.py`)

Rather than hardcoding processor-specific quirks inside generic C99 templates or polluting standard `riscv-unified-db` files, each supported core is modeled via a self-contained Git submodule under `cores/<core>/` containing a declarative architectural profile (`<core>_core.json`).

### 7.1 Core Submodule Architecture (`cores/<core>/`)

Each core submodule follows a uniform directory layout:

```text
cores/<core>/
├── <core>_core.json           # Declarative architectural profile, exclusions, diffs & custom CSRs
├── CMakeLists.txt             # Optional core-specific C sources/targets
├── LICENSE                    # Core submodule license (e.g., Apache-2.0 for hazard3-hal)
├── include/                   # Core-specific C headers (e.g., riscv_hazard3.h)
└── csrs/
    ├── sourcefiles/           # Optional standalone .yaml files for core-specific CSRs
    └── generated/             # Optional standalone validated .json descriptors for core CSRs
```

#### Synchronizing Core Submodules (`git submodule`)

* **Updating after committing inside `cores/<core>/`:**
  ```bash
  cd cores/hazard3 && git push && cd ../..
  git add cores/hazard3
  git commit -m "chore(cores): bump hazard3-hal submodule"
  git push
  ```
* **Pulling remote updates made independently on the core repository:**
  ```bash
  git submodule update --remote cores/hazard3
  git add cores/hazard3
  git commit -m "chore(cores): update hazard3-hal to latest commit"
  git push
  ```

### 7.2 Core Profile Schema (`<core>_core.json`)

The core profile JSON defines four architectural sections:

1. **Identity & ISA Envelope (`core`, `version`, `xlen`, `priv`, `isa`):** Declares supported register width (`32`), supported privilege modes (e.g., `["M", "U"]`), standard optional extensions, and vendor custom extensions.
2. **Unsupported Registers (`unsupported`):** Explicit list of standard CSRs absent on the core (e.g., Supervisor CSRs `sstatus`..`sip`, delegation registers `medeleg`/`mideleg`, hardware counters `time`/`cycle`/`instret`, and `dscratch0`/`dscratch1`).
3. **Architectural Differences (`differences`):** Per-CSR overrides for standard registers that exist on the core with restricted or hardwired behavior:
   * `writable: false`: Forces an otherwise writable standard CSR to read-only (e.g., `mip`, `misa`, `mtval`, `mstatush`), suppressing mutator inline functions (`write`, `set`, `clear`) at codegen time.
   * `read-only-zero-fields` / `read-only-fields`: Forces unimplemented bitfields to `RO` with reset `0`.
   * `read-only-zero-bits`: Clips hardwired-zero bit spans out of active fields (e.g., `mcause` bits `30:5` hardwired to `0`, narrowing `mcause.CODE` to `[4:0]`).
   * `warl-constraints`: Attaches legal value sets (`allowed-values`, e.g., `mstatus.MPP` $\in \{0, 3\}$) used to prune illegal enum constants from the generated header.
   * Range keys (`pmpcfg0_3`, `pmpaddr0_15`, `mhpmcounter3_31`): Automatically expanded into individual CSR names (`pmpcfg0`..`pmpcfg3`) during resolution.
4. **Custom CSRs (`custom_csrs`):** Vendor-specific registers defined directly in `<core>_core.json` (and/or standalone `.json` files in `cores/<core>/csrs/generated/`), converted into canonical `{info, csr}` descriptors.

### 7.3 Resolution Rules & Precedence Guarantees

[`resolve_core_csrs.py`](../../../codegen/csrs/resolve_core_csrs.py) enforces four deterministic resolution rules:

| Rule | Behavior |
| :--- | :--- |
| **1. Strict Unsupported Filtering** | Any CSR listed in `unsupported` or requiring a privilege mode outside `priv` (except Debug mode `D`) is completely omitted from `csrs_<core>.json` and never generated in C99. |
| **2. Audit Tracking of Effective CSRs** | Records exact sorted lists of `supported-csrs`, `modified-csrs`, `custom-csrs`, `excluded-csrs`, and `unimplemented-diff-csrs` inside `info.core-resolution` in `csrs_<core>.json`. |
| **3. Default-Library Implementation Check** | Every entry in `differences` is checked against the baseline `csrs.json` bundle. If implemented in the library, core overrides are applied; if **not yet implemented** in the library, the CSR is **not generated** and a structured `TODO(<core>)` entry is recorded in `unimplemented-differences` to emit a C comment placeholder in the final header. |
| **4. Core Precedence on Collisions** | Whenever a core-specific override (`differences`) or custom/standalone core CSR collides by name or 12-bit address with a generic register, the **core definition always prevails**. |

### 7.4 Hazard3 Core Profile (`cores/hazard3/hazard3_core.json`)

The `hazard3` target (`TARGET_PROC=hazard3`, `TARGET_XLEN=32`, Hazard3 `v1.1.1`) applies the following architectural transformations:

* **Excluded Standard CSRs (22 registers):** All S-mode CSRs (`sstatus`, `sie`, `stvec`, `sscratch`, `sepc`, `scause`, `stval`, `sip`, `satp`, `scounteren`, `senvcfg`), trap delegation CSRs (`medeleg`, `mideleg`, `medelegh`), counter aliases (`time`, `timeh`, `cycle`, `cycleh`, `instret`, `instreth`), and `dscratch0`/`dscratch1`.
* **Modified Standard CSRs (from baseline bundle):**
  * `misa` (`0x301`), `mstatush` (`0x310`), `mtval` (`0x343`), `mip` (`0x344`): Forced to `writable: false` (read-only); `misa` unused extension bits and `mstatush.{SBE,MBE}` forced to `RO` reset `0`.
  * `mstatus` (`0x300`): Fields `SIE`, `SPIE`, `UBE`, `SPP`, `VS`, `FS`, `XS`, `SUM`, `MXR`, `TVM`, `TSR`, `SD` forced to `RO` reset `0`; `MPP` enum constants pruned to `U=0` and `M=3` (`S=1` removed).
  * `mie` (`0x304`): Supervisor/counter interrupt enable bits (`SSIE`, `STIE`, `SEIE`, `LCOFIE`) forced to `RO` reset `0`.
  * `mcause` (`0x342`): Bits `[30:5]` clipped as hardwired zero, reducing `mcause.CODE` to `[4:0]`.
  * `mtvec` (`0x305`), `mepc` (`0x341`), `mhartid` (`0xF14`): Annotated with Hazard3 WARL/hardwired constraints.
* **Custom Hazard3 CSRs (10 registers):**
  * `0xBD0`: `h3.pmpcfgm0` (`h3_pmpcfgm0`, `Xh3pmpm` M-mode PMP configuration)
  * `0xBE0`–`0xBE5`: `h3.meiea`, `h3.meipa`, `h3.meifa`, `h3.meipra`, `h3.meinext`, `h3.meicontext` (`Xh3irq` external interrupt array & preemption context)
  * `0xBF0`: `h3.msleep` (`Xh3power` sleep/powerdown control)
  * `0xBF1`: `h3.misa` (`Xh3misa` windowed ISA/extension version query)
  * `0xBFF`: `h3.dmdata0` (`DEBUG_SUPPORT` Debug Module abstract data register)
* **Unimplemented Core Overrides (emitted as `/* TODO(hazard3): ... */` comments):** `mvendorid`, `marchid`, `mimpid`, `mconfigptr`, `mcounteren`, `mcountinhibit`, `mhpmcounter3_31`, `mhpmevent3_31`, `pmpcfg0_3`, `pmpaddr0_15`, `tdata3`, and `dcsr` are tracked in `unimplemented-differences` until their corresponding standard YAML specifications are added to `codegen/csrs/sourcefiles/`.

### 7.5 Command-Line Usage (`resolve_core_csrs.py`)

```bash
python3 codegen/csrs/resolve_core_csrs.py \
  --base-json .build/gen/hazard3_rv32/csrs.json \
  --core-json cores/hazard3/hazard3_core.json \
  --xlen 32 \
  --out .build/gen/hazard3_rv32/csrs_hazard3.json
```

## 8. Stage 2: From Canonical JSON to C99 Header (`csrs_gen_header.py`)

[`csrs_gen_header.py`](../../../codegen/csrs/csrs_gen_header.py) transforms `.build/gen/<core>_rv<xlen>/csrs_<core>.json` (or `csrs.json` / an individual CSR `.json` / directory) into a standalone, MISRA-conscious C99 header file tailored to a specific core and register width (`XLEN`).

### 8.1 Command-Line Usage

```bash
python3 codegen/csrs/csrs_gen_header.py --core <core_name> --xlen {32,64,128} --json <path_to_json_or_dir> --out <output_header.h>
```

**Examples (from repository root):**

```bash
# Generate RV32 header from per-build generic bundle
python3 codegen/csrs/csrs_gen_header.py \
  --core generic \
  --xlen 32 \
  --json .build/gen/generic_rv32/csrs.json \
  --out .build/gen/generic_rv32/csrs_generic_rv32.h

# Generate Hazard3 RV32 header from resolved core bundle
python3 codegen/csrs/csrs_gen_header.py \
  --core hazard3 \
  --xlen 32 \
  --json .build/gen/hazard3_rv32/csrs_hazard3.json \
  --out .build/gen/hazard3_rv32/csrs_hazard3_rv32.h

# Generate RV64 header from per-build generic bundle
python3 codegen/csrs/csrs_gen_header.py \
  --core generic \
  --xlen 64 \
  --json .build/gen/generic_rv64/csrs.json \
  --out .build/gen/generic_rv64/csrs_generic_rv64.h
```

### 8.2 Code-Generation Architecture & Static Safeguards

* **XLEN-Aware Filtering (`defined_by_allows_xlen`):**
  * Evaluates each CSR's `defined-by` AST and fixed `length` against `--xlen`. For example, RV32-only registers such as `mstatush` (`0x310`) are automatically emitted when `--xlen 32` and excluded when `--xlen 64`.
  * Evaluates each bitfield's `defined-by` AST and selects `location` (when XLEN-invariant) or `rv<xlen>-location` (`rv32-location`, `rv64-location`, `rv128-location`). Fields absent on the target XLEN are omitted cleanly.
* **Contiguous & Discontiguous (Multi-Segment) Bitfield Support:**
  * Parses both single ranges (`"30-0"`) and comma-separated discontiguous ranges (`"31-28, 20-0"`) into sorted `BitSegment(msb, lsb)` tuples.
  * For contiguous fields, emits direct shift-and-mask expressions (`((reg & MASK) >> LSB)` and `((val << LSB) & MASK)`).
  * For discontiguous fields, automatically synthesizes packed segment gather/scatter C99 expressions (`render_field_extract_expr` / `render_field_insert_expr`) and shifted constant helpers (`shift_value_into_field`).
* **Effective Writability Resolution (`is_field_writable`):**
  * Classifies a field as read-only if the parent CSR has `writable: false`, if `type.kind` is in `{"RO", "RO-H", "ROH", "WPRI"}`, if `(csr, field)` is architecturally hardwired read-only (e.g., `mideleg.{MSI,MTI,MEI}`), or if a `DYNAMIC` IDL rule contains only `CsrFieldType::RO` without `CsrFieldType::RW`.
  * Read-only CSRs and read-only fields receive read/test primitives only—mutator functions (`write`, `set`, `clear`, `enable`, `disable`) are intentionally omitted so illegal writes fail at compile time.
* **Architectural & WARL-Filtered Enum Extraction (`extract_field_enums`):**
  * Combines curated architectural value tables (`BUILTIN_FIELD_ENUMS`, such as `mstatus.MPP` privilege encodings `U=0`, `S=1`, `M=3`, endianness controls `UBE`/`SBE`/`MBE`, and `mcause.INT`) with pattern-matched enumerations from field descriptions (`stvec.MODE` `DIRECT=0`, `VECTORED=1`), pruning values outside `core-warl.allowed-values` when specified by a core profile (e.g., keeping only `U=0` and `M=3` for `mstatus.MPP` on Hazard3).
  * Emits both unshifted (`_VAL_<ENUM>`) and pre-positioned (`_<ENUM>`) constants.
* **Unimplemented Core Override Placeholders:**
  * Parses `unimplemented-differences` from `csrs_<core>.json` and renders sanitized `/* TODO(<core>): ... */` block comments at the top of the generated header so unimplemented core overrides remain visible without emitting broken definitions.
* **Pre-Render & Post-Render Verification (`validate_codegen_invariants`, `register_symbol`, `verify_rendered_header`):**
  * Enforces symbol collision detection across every emitted C macro and static inline function (`register_symbol`), preventing duplicate preprocessor or linker identifiers.
  * Refuses to emit empty headers if zero CSRs match `--xlen`.
  * Post-render pass verifies balanced `#ifndef` / `#define` / `#endif` include guards (`CSR_<CORE>_RV<XLEN>_H`), balanced `/* ... */` comments, single `extern "C"` linkage block, and absence of unresolved Python/JSON tokens (`None`, `null`, `NaN`).

## 9. Generated C99 Header API Reference

Every generated header (`csrs_<core>_rv<xlen>.h`) defines `riscv_csr_reg_t` (`uint32_t` for RV32, `uint64_t` for RV64, `__uint128_t` for RV128) and enforces compile-time checks on `__riscv_xlen` and `__riscv_zicsr`.

### 9.1 Global Constants & Raw Address Zicsr Macros

| Symbol | Description |
| :--- | :--- |
| `RISCV_CSR_XLEN` | Target register width (`32U`, `64U`, or `128U`). |
| `RISCV_CSR_FULL_MASK` / `RISCV_CSR_ZERO_MASK` | All-ones (`0xFFFFFFFFU` / `0xFFFFFFFFFFFFFFFFULL`) and typed zero masks. |
| `riscv_csr_reg_t` | Architectural register unsigned integer typedef (`uint32_t` / `uint64_t` / `__uint128_t`). |
| `RISCV_CSR_RAW_READ(csr_addr)` | Executes `csrr` against a compile-time 12-bit CSR address. |
| `RISCV_CSR_RAW_WRITE(csr_addr, value)` | Executes `csrw` against a compile-time 12-bit CSR address. |
| `RISCV_CSR_RAW_SWAP(csr_addr, value)` | Executes atomic `csrrw` and returns the prior CSR value. |
| `RISCV_CSR_RAW_SET(csr_addr, mask)` / `RAW_READ_SET` | Executes atomic `csrs` / `csrrs` with bitmask `mask`. |
| `RISCV_CSR_RAW_CLEAR(csr_addr, mask)` / `RAW_READ_CLEAR` | Executes atomic `csrc` / `csrrc` with bitmask `mask`. |
| `RISCV_CSR_RAW_SET_IMM(csr_addr, uimm5)` / `RAW_CLEAR_IMM` | Executes `csrsi` / `csrci` with a 5-bit compile-time immediate (`0..31`). |

## 10. CMake Build Integration & Library Wrapper (`riscv_csrs.h`)

Because target register headers are generated dynamically according to the selected core and register width (`csrs_<core>_rv<xlen>.h`), the build system generates a stable indirection header (`riscv_csrs.h`) so library sources and downstream applications never require target-specific `#ifdef` guards.

### 10.1 Wrapper Templates (`codegen/csrs/templates/`)

The wrapper header is instantiated at CMake configure time from [`codegen/csrs/templates/riscv_csrs.h.in`](../../../codegen/csrs/templates/riscv_csrs.h.in) via `configure_file(... @ONLY)`:

```c
/**
 * @file riscv_csrs.h
 * @brief Auto-generated target CSRs wrapper header. Do not edit manually.
 */
#ifndef RISCV_CSRS_WRAPPER_H
#define RISCV_CSRS_WRAPPER_H

#define RISCV_CSRS_TARGET_PROC "@TARGET_PROC_SAFE@"
#define RISCV_CSRS_TARGET_XLEN @TARGET_XLEN@U

#include "@CSRS_OUT_H_FILENAME@"

#endif /* RISCV_CSRS_WRAPPER_H */
```

During configuration, CMake substitutes `@TARGET_PROC_SAFE@`, `@TARGET_XLEN@`, and `@CSRS_OUT_H_FILENAME@` (e.g., `csrs_generic_rv32.h` or `csrs_hazard3_rv32.h`) and writes `riscv_csrs.h` directly into `${CMAKE_CURRENT_BINARY_DIR}/gen/<core>_rv<xlen>/` alongside the generated CSR header. If [`codegen/csrs/templates/riscv_csrs.c.in`](../../../codegen/csrs/templates/riscv_csrs.c.in) is present, CMake also instantiates `${CMAKE_CURRENT_BINARY_DIR}/gen/<core>_rv<xlen>/riscv_csrs.c` and compiles it into `riscv-hal` (falling back to `src/riscv/csrs/riscv_csrs.c` otherwise).

### 10.2 Build Orchestration & Configuration Validation

The top-level [`Makefile`](../../../Makefile) and [`CMakeLists.txt`](../../../CMakeLists.txt) enforce end-to-end generation, per-build isolation, and target compatibility before compilation:

* **Individual JSON Preparation (`Makefile`):** Running `make configure` (or `build_app` / `build_test`) executes Stage 1A (`gen_csr_json.py`) to ensure `codegen/csrs/generated/*.json` (and any `cores/<core>/csrs/generated/*.json`) are up to date prior to invoking CMake.
* **Target & Toolchain Validation (`CMakeLists.txt`):**
  * Verifies that `TARGET_XLEN` is in `SUPPORTED_XLEN` (`32`, `64`, `128`) and normalized `TARGET_PROC` is in `SUPPORTED_CORES` (`generic`, `hazard3`).
  * Enforces core-specific architectural constraints (e.g., `hazard3` fails configuration if `TARGET_XLEN != 32`).
  * Cross-checks `TARGET_XLEN` against the active cross-compiler pointer width (`CMAKE_SIZEOF_VOID_P * 8`) to prevent ABI/register-width mismatches.
* **Per-Build Bundle Merging & Core Resolution (`CMakeLists.txt`):**
  * Inside `generate_csrs`, CMake invokes `merge_csrs_json.py --deterministic` to emit `.build/gen/<core>_rv<xlen>/csrs.json` for the active build configuration.
  * When `cores/<core>/<core>_core.json` exists, CMake runs `resolve_core_csrs.py` to emit `.build/gen/<core>_rv<xlen>/csrs_<core>.json` and passes it to `csrs_gen_header.py`.
* **Header Emission & Target Export:** `csrs_gen_header.py` emits `csrs_<core>_rv<xlen>.h`, while `riscv-hal` exports both `riscv_csrs.h` and `csrs_<core>_rv<xlen>.h` via `target_include_directories` and `FILE_SET generated_headers`.

### 10.3 Library Umbrella Inclusion (`riscv_lib.h`)

Library modules and external consumers include the top-level library header [`include/riscv_lib.h`](../../../include/riscv_lib.h), which exposes the generated CSR definitions transparently through `<riscv_csrs.h>`:

```c
#ifndef RISCV_LIB_H
#define RISCV_LIB_H

#include "riscv/riscv.h"
#include <riscv_csrs.h>

#endif /* RISCV_LIB_H */
```

To switch target core or architecture width, pass `TARGET_PROC` and `TARGET_XLEN` at build time:

```bash
make TARGET_PROC=generic TARGET_XLEN=32 build_app
make TARGET_PROC=hazard3 TARGET_XLEN=32 build_app
make TARGET_PROC=hazard3 TARGET_XLEN=32 resolve_csr
make TARGET_PROC=generic TARGET_XLEN=64 build_app
```