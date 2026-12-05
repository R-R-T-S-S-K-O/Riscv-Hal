CMAKE_BUILD_DIR      := ./.build

TARGET_PROC          ?= generic
TARGET_PROC_SAFE     := $(shell printf '%s' "$(TARGET_PROC)" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9_]/_/g')

# Automatically set TARGET_XLEN=32 for hazard3 when omitted/empty; fail if != 32
ifeq ($(TARGET_PROC_SAFE),hazard3)
  ifeq ($(filter command line environment,$(origin TARGET_XLEN)),)
    TARGET_XLEN := 32
  else ifeq ($(strip $(TARGET_XLEN)),)
    TARGET_XLEN := 32
  else ifneq ($(TARGET_XLEN),32)
    $(error ERROR: 'hazard3' core supports only XLEN=32 (got XLEN=$(TARGET_XLEN)))
  endif
else
  TARGET_XLEN ?= 32
endif

CMAKE_TOOLCHAIN_FILE ?= cmake/toolchains/rv$(TARGET_XLEN)-toolchain.cmake
CMAKE_APP_ELF        := $(CMAKE_BUILD_DIR)/riscvlib_app
QEMU_BIN             ?= qemu-system-riscv$(TARGET_XLEN)

CSRS_CODEGEN_DIR     := codegen/csrs
CSR_YAML_DIR         := $(CSRS_CODEGEN_DIR)/sourcefiles
CSR_TEMPLATE         := $(CSRS_CODEGEN_DIR)/templates/csr_template.json
CSR_GEN_JSON_SCRIPT  := $(CSRS_CODEGEN_DIR)/gen_csr_json.py
CSRS_MERGE_SCRIPT    := $(CSRS_CODEGEN_DIR)/merge_csrs_json.py
CSRS_RESOLVE_SCRIPT  := $(CSRS_CODEGEN_DIR)/resolve_core_csrs.py
CSR_GEN_DIR          := $(CSRS_CODEGEN_DIR)/generated
CSR_YAMLS            := $(wildcard $(CSR_YAML_DIR)/*.yaml)
CSR_GEN_JSONS        := $(patsubst $(CSR_YAML_DIR)/%.yaml,$(CSR_GEN_DIR)/%.json,$(CSR_YAMLS))

# Core-specific submodule paths (e.g. cores/hazard3/)
CORE_DIR             := cores/$(TARGET_PROC_SAFE)
CORE_SPEC_JSON       := $(CORE_DIR)/$(TARGET_PROC_SAFE)_core.json
CORE_YAML_DIR        := $(CORE_DIR)/csrs/sourcefiles
CORE_GEN_DIR         := $(CORE_DIR)/csrs/generated
CORE_YAMLS           := $(wildcard $(CORE_YAML_DIR)/*.yaml)
CORE_GEN_JSONS       := $(patsubst $(CORE_YAML_DIR)/%.yaml,$(CORE_GEN_DIR)/%.json,$(CORE_YAMLS))

# Per-configuration generated build artifacts inside .build
GEN_DIR              := $(CMAKE_BUILD_DIR)/gen/$(TARGET_PROC_SAFE)_$(TARGET_XLEN)
CSRS_MERGED_JSON     := $(GEN_DIR)/csrs.json
GEN_CORE_JSON        := $(GEN_DIR)/csrs_$(TARGET_PROC_SAFE).json
GEN_H_FILE           := $(GEN_DIR)/csrs_$(TARGET_PROC_SAFE)_$(TARGET_XLEN).h
GEN_WRAPPER_FILE     := $(GEN_DIR)/riscv_csrs.h

.PHONY: setup all fast_test clean clean_csr_json configure gen_csr_json gen_core_csr_json merge_csr resolve_csr gen_csr build_test build_app verify_app run_app

# Run only once
setup:
	@echo "Running setup..."
	pip install --upgrade cmake
	sudo apt-get update && sudo apt-get install -y build-essential gcc-riscv64-unknown-elf binutils-riscv64-unknown-elf

all: build_app

fast_test:
	$(MAKE) TARGET_PROC=hazard3 build_app

clean:
	rm -rf $(CMAKE_BUILD_DIR)

clean_csr_json:
	rm -rf $(CSR_GEN_DIR)/*.json $(CSRS_CODEGEN_DIR)/csrs.json
	rm -rf $(CORE_GEN_DIR)/*.json

configure: gen_csr_json gen_core_csr_json
	cmake -S . -B $(CMAKE_BUILD_DIR) \
		-DCMAKE_TOOLCHAIN_FILE=$(CMAKE_TOOLCHAIN_FILE) \
		-DTARGET_PROC=$(TARGET_PROC) \
		-DTARGET_XLEN=$(TARGET_XLEN)

$(CSR_GEN_DIR)/%.json: $(CSR_YAML_DIR)/%.yaml $(CSR_TEMPLATE) $(CSR_GEN_JSON_SCRIPT)
	@mkdir -p $(CSR_GEN_DIR)
	python3 $(CSR_GEN_JSON_SCRIPT) "$<" "$(CSR_GEN_DIR)" "$(CSR_TEMPLATE)"

$(CORE_GEN_DIR)/%.json: $(CORE_YAML_DIR)/%.yaml $(CSR_TEMPLATE) $(CSR_GEN_JSON_SCRIPT)
	@mkdir -p $(CORE_GEN_DIR)
	python3 $(CSR_GEN_JSON_SCRIPT) "$<" "$(CORE_GEN_DIR)" "$(CSR_TEMPLATE)"

gen_csr_json: $(CSR_GEN_JSONS)

gen_core_csr_json: $(CORE_GEN_JSONS)

merge_csr: gen_csr_json
	@mkdir -p "$(GEN_DIR)"
	python3 $(CSRS_MERGE_SCRIPT) --files $(CSR_GEN_JSONS) --out "$(CSRS_MERGED_JSON)" --deterministic

resolve_csr: merge_csr gen_core_csr_json
	@if [ -f "$(CORE_SPEC_JSON)" ]; then \
		mkdir -p "$(GEN_DIR)"; \
		python3 "$(CSRS_RESOLVE_SCRIPT)" \
			--base-json "$(CSRS_MERGED_JSON)" \
			--core-json "$(CORE_SPEC_JSON)" \
			--xlen "$(TARGET_XLEN)" \
			$(if $(wildcard $(CORE_GEN_DIR)/*.json),--core-csrs-dir "$(CORE_GEN_DIR)") \
			--out "$(GEN_CORE_JSON)"; \
	else \
		echo "No core profile found at $(CORE_SPEC_JSON); using $(CSRS_MERGED_JSON)"; \
	fi

gen_csr: configure
	cmake --build $(CMAKE_BUILD_DIR) --target generate_csrs
	test -f "$(CSRS_MERGED_JSON)"
	@if [ -f "$(CORE_SPEC_JSON)" ]; then test -f "$(GEN_CORE_JSON)"; fi
	test -f "$(GEN_H_FILE)"
	test -f "$(GEN_WRAPPER_FILE)"

build_test: configure
	@echo "Building library and toolchain test..."
	cmake --build $(CMAKE_BUILD_DIR) --target riscvlib_tests

build_app: configure
	@echo "Building bare-metal app..."
	cmake --build $(CMAKE_BUILD_DIR) --target riscvlib_app

verify_app: build_app
	@echo "Verifying bare-metal ELF..."
	file "$(CMAKE_APP_ELF)"
	riscv64-linux-gnu-objdump -h "$(CMAKE_APP_ELF)"
	test -f "$(CSRS_MERGED_JSON)"
	@if [ -f "$(CORE_SPEC_JSON)" ]; then test -f "$(GEN_CORE_JSON)"; fi
	test -f "$(GEN_H_FILE)"
	test -f "$(GEN_WRAPPER_FILE)"

run_app: build_app
	$(QEMU_BIN) -machine virt -nographic -bios none -kernel "$(CMAKE_APP_ELF)"