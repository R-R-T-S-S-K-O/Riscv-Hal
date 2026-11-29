# CSRs Generation Toolchain

This document describes the architecture, normative sources, data transformation workflow, and static verification mechanisms implemented in the RISC-V **Control and Status Registers (CSRs)** generation toolchain.

The toolchain is designed with **traceability and verifiability** as core objectives and is intended for **safety-critical** contexts (although the tool is not yet formally qualified for such environments). Every hardware/architectural definition translated into C code (and subsequently exposed to Rust via `bindgen`) is traced back to official specifications and checked against the static validation rules encoded in the validator prior to emitting final artifacts.

## 1. Pipeline Architecture

Code generation is divided into two decoupled stages:

```
+-------------------+      +---------------------+      +-------------------+
|  UDB Spec (.yaml) | ---> |   gen_csr_json.py   | ---> | Canonical (.json) |
+-------------------+      +---------------------+      +-------------------+
                                     ^                            |
                                     |                            v
                           +-------------------+      +---------------------+
                           | csr_template.json |      |  csrs_gen_header.py |
                           +-------------------+      +---------------------+
                                                                  |
                                                                  v
                                                        +-------------------+
                                                        |   Final Header    |
                                                        |     (.h / Rust)   |
                                                        +-------------------+
```

1. **Stage 1 (`YAML` + `Template` $\rightarrow$ `JSON`):** The `gen_csr_json.py` script ingests the source definition from `riscv-unified-db`, normalizes it according to the formal schema `csr_template.json`, runs the structural and architectural static checks implemented in the validator, and outputs the `.json` descriptor into `generated/`.
2. **Stage 2 (`JSON` $\rightarrow$ `C Header`):** The `csrs_gen_header.py` script consumes exclusively the `.json` files produced in Stage 1 to emit the final C headers (addresses, bitmasks, bit shifts, reset values, and access primitives). Stage 1 validation proves that the data conforms to the syntactic, geometric, and architectural rules encoded in the validator; semantic correctness with respect to the RISC-V specification remains anchored by explicit traceability to official sources and independent review of the generated artifacts.

## 2. Official Normative Sources

To ensure traceability to reference documentation and adherence to the RISC-V specifications, the toolchain combines two official sources:

### 2.1 RISC-V Unified Database (`riscv-unified-db`)

Machine-readable definitions of registers, bitfields, and extension constraints are sourced from the official unified database maintained by RISC-V International:

* **Repository:** [riscv-unified-db (`spec/std/isa/csr`)](https://github.com/riscv/riscv-unified-db/tree/main/spec/std/isa/csr)

The `.yaml` files provide formal specifications for addresses, register widths (`MXLEN`, `32`, `64`), privilege modes, bit locations across RV32/RV64/RV128, access modes (`RW`, `RW-R`, `RW-H`, `RW-RH`, `RO`, `RO-H`, `WLRL`, `WARL`, `WPRI`), reset values, and UDB IDL expressions (`type()`, `reset_value()`, `sw_read()`, `sw_write()`).

### 2.2 RISC-V Instruction Set Manual — Volume II: Privileged Architecture

Alongside the `.yaml` files, direct reference is made to the official Privileged Architecture manual for independent verification of architectural invariants, CSR address allocation tables, and hardware/software semantics of system registers:

* **Specification:** [RISC-V Instruction Set Manual, Volume II: Privileged Architecture (PDF)](https://docs.riscv.org/reference/isa/_attachments/riscv-privileged.pdf)
* **Reference Sections:** Chapter 2 (*Control and Status Registers (CSRs)*, CSR address allocation table on p. 20) and Chapter 3 (*Machine-Level ISA*).

## 3. Generation Directory Layout

All scripts, source files, templates, and generated artifacts reside under:

* [`codegen/csrs/`](../../../codegen/csrs/)

```
codegen/csrs/
├── sourcefiles/               # Official .yaml files extracted from riscv-unified-db (read-only)
│   ├── mcause.yaml
│   ├── mepc.yaml
│   ├── mstatus.yaml
│   ├── mstatush.yaml
│   └── mtvec.yaml
├── templates/                 # Formal JSON schema contracts
│   └── csr_template.json
├── generated/                 # Statically validated intermediate .json descriptors
│   └── mcause.json
├── final/                     # Generated C headers ready for integration / bindgen
├── gen_csr_json.py            # Stage 1: YAML -> JSON parser, normalizer, and static validator
└── csrs_gen_header.py         # Stage 2: C header generator from validated JSON descriptors
```

## 4. Scope of Implemented CSRs

In alignment with the project's verifiability goals, implementation proceeds by functional subsystems rather than bulk-generating the entire CSR address space without verification. The current target scope covers **Machine-Level** registers dedicated to trap setup and trap handling (exceptions and interrupts), with `misa` planned in the near term.

### 4.1 Machine Trap Setup

| Address | Access | Register | Description | Status |
| :--- | :--- | :--- | :--- | :--- |
| `0x300` | MRW | `mstatus` | Machine status register | In progress |
| `0x301` | MRW | `misa` | ISA and extensions | Planned |
| `0x302` | MRW | `medeleg` | Machine exception delegation register | Planned |
| `0x303` | MRW | `mideleg` | Machine interrupt delegation register | Planned |
| `0x304` | MRW | `mie` | Machine interrupt enable register | Planned |
| `0x305` | MRW | `mtvec` | Machine trap handler base address | In progress |
| `0x306` | MRW | `mcounteren` | Machine counter enable | Planned |
| `0x310` | MRW | `mstatush` | Additional machine status register (RV32 only) | In progress |
| `0x312` | MRW | `medelegh` | Upper 32 bits of `medeleg` (RV32 only) | Planned |

### 4.2 Machine Trap Handling

| Address | Access | Register | Description | Status |
| :--- | :--- | :--- | :--- | :--- |
| `0x340` | MRW | `mscratch` | Machine scratch register | Planned |
| `0x341` | MRW | `mepc` | Machine exception program counter | In progress |
| `0x342` | MRW | `mcause` | Machine trap cause | Validated |
| `0x343` | MRW | `mtval` | Machine trap value | Planned |
| `0x344` | MRW | `mip` | Machine interrupt pending | Planned |
| `0x34A` | MRW | `mtinst` | Machine trap instruction transformed | Planned |
| `0x34B` | MRW | `mtval2` | Machine second trap value | Planned |

## 5. Stage 1: From `.yaml` to `.json` (`gen_csr_json.py`)

The `gen_csr_json.py` script transforms a heterogeneous `riscv-unified-db` `.yaml` specification into a strictly typed and normalized `.json` descriptor.

### 5.1 Command-Line Usage

```bash
python3 gen_csr_json.py <path_to_file.yaml> <destination_directory> <path_to_template.json>
```

**Example:**

```bash
python3 gen_csr_json.py sourcefiles/mcause.yaml generated templates/csr_template.json
```

If any schema constraint or implemented static check is violated, the script aborts immediately with `exit code 1`, prints detailed diagnostics to `stderr` identifying the exact offending node path, and **writes no output file**.

### 5.2 Internal Execution Workflow

The execution pipeline inside `gen_csr_json.py` consists of seven sequential phases:

1. **Input File Verification (`verify_file`):** Verifies the existence and regular-file status of both the source `.yaml` file and `csr_template.json`.
2. **Dynamic Recursive Template Parsing (`parse_template_node`):** The template is not assumed to have hardcoded keys. The script builds an Abstract Syntax Tree (AST) of the entire `"template"` section, classifying each node into:
   * `object`: dictionary with fixed keys (`properties`) or a dynamic map with a `<...>` placeholder (`dynamic_properties`, such as `<field_name>`).
   * `list`: typed array with an item schema (`items`).
   * `scalar`: leaf node with `|`-delimited alternatives (primitive types `str`, `code`, `int`, `bool`, literal enums, and a `nullable` flag when `null` is present).
   * `reference`: recursive back-reference enclosed in `<...>` (e.g., `<recursive defined-by node>`).
   * `literal`: exact constant value.
3. **Static Template Validation (`validate_template_definition`):** Before reading any YAML data, verifies that the template itself is well-formed (no empty objects, no mixing of static and dynamic keys in the same object, no duplicate or empty scalar options, and full resolvability of all `<...>` references).
4. **YAML Loading and Parsing (`load_yaml_file`):** Reads the source `.yaml` file. Includes an automatic extractor for files saved as GitHub HTML blob pages (`react-app.embeddedData`), ensuring raw YAML lines are extracted without alteration.
5. **Canonical Normalization of the `csr` Payload (`build_object_from_schema`):** Maps UDB properties onto the template structure, explicitly setting absent optional properties to `null`:
   * **Addresses:** Converts integers or strings into canonical uppercase hexadecimal (`0x342`).
   * **`definedBy` Constraints:** Normalizes bare strings, lists, negations (`not`), `xlen` restrictions, and boolean combinator trees (`allOf`, `anyOf`, `oneOf`) into a uniform `{ "op", "xlen", "extensions", "conditions" }` structure.
   * **Bitfield Types and Resets:** Unifies static access strings (`type: RW-RH`, `RWH` $\rightarrow$ `RW-H`) and executable IDL blocks (`type()` $\rightarrow$ `kind: "DYNAMIC"`), as well as integer reset values (`kind: "int"`), Verilog sized literals (`2'b11` $\rightarrow$ `kind: "bit-literal"`), symbolic constants (`UNDEFINED_LEGAL` $\rightarrow$ `kind: "symbolic"`), and dynamic reset functions (`reset_value()` $\rightarrow$ `kind: "dynamic"`).
   * **Text Normalization (`normalize_text_block`):** Converts all line endings to LF (`\n`) and strips trailing whitespace on each line.
   * **Deterministic Ordering (`sort_fields_deterministically`):** Orders bitfields within `fields` by ascending least significant bit (`lsb`), then ascending `msb`, and finally lexicographically by field name.
6. **Strict Schema Validation (`validate_against_schema`):** Validates every property of the reconstructed `csr` object against the types, enums, and nullability rules defined in the template AST.
7. **Architectural and Geometric Static Checks (`run_static_generation_checks`):** Executes the domain-specific consistency checks prior to final serialization (`allow_nan=False`, UTF-8 encoding, 2-space indentation).

### 5.3 Generated JSON Structure and Determinism

Each file generated under `generated/<csr_name>.json` explicitly separates execution metadata (`info`) from the canonical architectural payload (`csr`):

```json
{
  "info": {
    "file-name": "mcause.json",
    "csr-name": "mcause",
    "generated-date": "MM/DD/YYYY",
    "generated-time": "HH:MM:SS"
  },
  "csr": {
    "name": "...",
    "full-name": "...",
    "alias": null,
    "address": "0x...",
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

* **`csr` Block (Deterministic Canonical Output):** Given identical `.yaml` and `csr_template.json` inputs, the entire `csr` block (key ordering, bitfield ordering, text normalization, hexadecimal formatting, and `defined-by` structures) is **100% deterministic** and byte-for-byte reproducible.
* **`info` Block (Non-Deterministic Traceability Metadata):** The `generated-date` and `generated-time` fields record the execution timestamp and change across runs. Stage 2 (`csrs_gen_header.py`) uses the `info` block solely for header/audit comments and generates all C definitions exclusively from the deterministic `csr` block.

### 5.4 Implemented Static Checks

`gen_csr_json.py` enforces the following blocking static checks (representing the verified set of rules encoded in the validator, rather than an exhaustive formal proof of the entire RISC-V specification):

| Category | Check Performed | Verified Rule |
| :--- | :--- | :--- |
| **Schema & Types** | Key completeness | No missing or unexpected keys relative to `csr_template.json`. |
| **Schema & Types** | Nullability & primitives | Non-nullable fields cannot be `null`; `int`, `bool`, `str`, and `code` are strictly checked (excluding Python's `bool` from `int`). |
| **Identifiers** | C/Rust symbol syntax | `csr.name` and every key in `fields` must match `^[a-zA-Z_][a-zA-Z0-9_]*$`. |
| **Identifiers** | Name collisions | Disallows two bitfields in the same CSR differing only by case (e.g., `INT` vs. `int`). |
| **Addressing** | 12-bit address bounds | Every address (`address`, `indirect-address`, `virtual-address`) must match `^0x[0-9A-Fa-f]+$` and fall within `0x000..0xFFF`. |
| **Addressing** | Mutual exclusivity | A CSR cannot declare both `address` and `indirect-address`; `indirect-address` and `indirect-slot` (`>= 0`) must be either both present or both `null`. |
| **RISC-V Architecture** | Read-only encoding | Per the Privileged Spec (`bits[11:10] == 0b11`, addresses `0xC00..0xFFF`), a read-only CSR cannot set `writable: true` or declare writable bitfields (`RW`, `RW-R`, `RW-H`, `RW-RH`, `WLRL`, `WARL`). |
| **Bitfield Geometry** | `location` exclusivity | A field cannot mix XLEN-invariant `location` with `rv32-location` / `rv64-location` / `rv128-location`. |
| **Bitfield Geometry** | Width bounds (`XLEN`) | For every active `XLEN` (`32`, `64`, `128`), each `msb-lsb` range must satisfy `0 <= lsb <= msb < XLEN`. |
| **Bitfield Geometry** | Bit overlap detection | Within each `XLEN`, no bit may be assigned twice to the same field or shared across two concurrently active fields. |
| **Reset Values** | Bit-width capacity | Integer reset values (`>= 0`) must satisfy `value < 2^width`; Verilog literals (`<w>'<base><digits>`) must match the field width and not exceed `2^w - 1`. |
| **`defined-by` Logic** | Operator arity | `none` must be empty; `leaf` requires `xlen` or at least one extension; `allOf`/`anyOf`/`oneOf` require $\ge 1$ condition; `not` requires exactly $1$ condition. |