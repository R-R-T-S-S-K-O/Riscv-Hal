# Contributing Guidelines

Thank you for your interest in contributing to this project. To ensure high code traceability, maintainability, and build reliability across supported RISC-V targets, all contributors are expected to follow the workflow and conventions outlined below.

## Development Workflow

To maintain clear traceability between requirements, active work, and verification, code changes follow an issue-driven workflow:

1. **Open an Issue First:** Before writing or modifying code—whether introducing a new feature, refactoring existing modules, fixing a defect, or conducting a technical investigation—create a tracking issue using the appropriate template below.

2. **Create a Working Branch:** Branch off the latest `main` branch using the naming convention `<type>/<issue-number>-<short-description>` (e.g., `feat/14-hazard3-csr-export`, `fix/18-zicsr-macro-syntax`).

3. **Open a Pull Request (Draft or Ready):** For standard feature and bug-fix tasks, open a Draft Pull Request targeting `main` early in the process and link the tracking issue (`Closes #<issue-number>` or `Part of #<issue-number>`).
   > **Exception for Exploratory Work:** Experimental prototypes, technical investigations, documentation research, and feasibility spikes do **not** require an immediate Pull Request. Keep the tracking issue updated with findings, and open a Pull Request only once the changes are ready for integration into `main`.

4. **Implement the Changes:** Write the code on the working branch using focused, atomic commits that adhere to the [Conventional Commits](https://www.conventionalcommits.org/) specification (`feat`, `fix`, `build`, `test`, `docs`, `refactor`).

5. **Review & Verification:** Once implementation is complete, mark the Pull Request as ready for review and verify that all active target configurations pass the required build and test checks (see [Supported Target Matrix](#supported-target-matrix) and [Verification Commands](#verification-commands)).

6. **Approval & Merge into `main`:**
   * **Collaborative Review:** When other reviewers are available, the Pull Request author must **not** self-approve their own changes; at least one independent review approval is required before merging.
   * **Solo Maintainer Exception:** When working as the sole active maintainer on the repository, self-approval is permitted once all automated and local verification checks pass, without simulating an artificial peer review.
   * Merge the approved Pull Request into `main` and delete the working branch.

## Issue Templates

### Feature / Enhancement Issue

Use the following structure when proposing a new capability, build improvement, or architectural change:

```markdown
## Feature
A clear explanation of the proposed feature, its scope, and why it is needed.

## Goal
High-level design notes, architectural considerations, and the intended implementation strategy.

## Tasks
- [ ] Step-by-step actionable implementation item 1
- [ ] Step-by-step actionable implementation item 2
- [ ] Verification and documentation updates

## Branch / Pull Request
Link to the working branch and associated Pull Request (if applicable).
```

> **Note:** If an individual task within a feature is particularly complex or introduces blocking dependencies, break it out into a separate **sub-issue** and link it explicitly.

### Bug Report Issue

> **Security Policy:** Public bug issues should **only** be opened for non-security defects. If you discover a vulnerability that could compromise the security or integrity of dependent projects or the **R.R.T.S.S.** kernel, **do not** disclose it in a public issue; report it privately to the project maintainers.

Use the following structure for standard, non-security bug reports:

```markdown
## Bug Description
A clear and concise description of the defect, including steps to reproduce, target configuration (`TARGET_PROC`, `TARGET_XLEN`), and actual vs. expected behavior.

## Goal
Root-cause analysis and the intended approach to resolve the issue without introducing regressions.

## Tasks
- [ ] Reproduce and isolate the defect
- [ ] Implement the fix
- [ ] Add or update regression tests (`tests/`)

## Branch / Pull Request
Link to the working branch and associated Pull Request.
```

## Coding & Verification Standards

### Language & Compiler Compliance

* **C99 Freestanding Standard:** All C source and header files must conform to **C99** (`-std=c99`) in a freestanding environment (`-ffreestanding`).
* **Compiler Warnings:** Code must compile cleanly without unintended compiler warnings. Any warning suppression required by compiler extensions (such as `__extension__` for GNU statement expressions in inline CSR macros) or hardware constraints must be explicitly scoped, documented inline, and justified.

### Supported Target Matrix

All Pull Requests must preserve compatibility across the active configurations defined below:

| Core (`TARGET_PROC`) | Architecture (`TARGET_XLEN`) | Status | Expected Build Result |
| :--- | :--- | :--- | :--- |
| `hazard3` | `32` (`rv32imac_zicsr`) | **Active** | Must configure, generate CSR headers, and compile cleanly (`PASS`) |
| `hazard3` | `64` | **Unsupported (Enforced)** | Must fail at CMake/Makefile configuration time (`FAIL`) |
| `generic` | `32` (`rv32imac_zicsr`) | **Active** | Must configure, generate CSR headers, and compile cleanly (`PASS`) |
| `generic` | `64` (`rv64imac_zicsr`) | **Planned** | Pending RV64 CMake toolchain integration |
| `generic` | `128` | **Planned / Out of Scope** | Not currently supported by the build toolchain |

### Verification Commands

Before marking a Pull Request ready for merge, run the operational verification targets provided by the root `Makefile`:

| Command | Operational Scope & Expected Result |
| :--- | :--- |
| `make test_all` | Runs isolated builds (`build_test`) across the entire active core/XLEN matrix (`hazard3` RV32, `hazard3` RV64 negative check, `generic` RV32) and verifies that all configurations match their expected `PASS`/`FAIL` outcome. |
| `make TARGET_PROC=<core> verify_app` | Builds the bare-metal test executable (`riscv-hal_app`), inspects the generated ELF sections via `objdump`, and verifies that all expected CSR JSON bundles and C99 headers (`csrs_<core>_<xlen>.h`, `riscv_csrs.h`) are generated. |

### Documentation & Traceability

* **Code Documentation:** Public APIs, CSR definitions, and test suites must include clear Doxygen comments and corresponding updates under `docs/` where applicable.
* **Requirements & Verification Evidence:** Formal mapping between system/software requirements and verification evidence (`Requirement -> Verification Evidence`) is maintained separately in the project's verification documentation rather than in this contribution guide.