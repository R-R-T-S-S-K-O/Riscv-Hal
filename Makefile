CMAKE_BUILD_DIR      := ./.build

TARGET_PROC          ?= generic
TARGET_XLEN          ?= 32

CMAKE_TOOLCHAIN_FILE ?= cmake/toolchains/rv$(TARGET_XLEN)-toolchain.cmake
CMAKE_APP_ELF        := $(CMAKE_BUILD_DIR)/riscvlib_app
QEMU_BIN             ?= qemu-system-riscv$(TARGET_XLEN)

CSRS_CODEGEN_DIR     := codegen/csrs
CSR_YAML_DIR         := $(CSRS_CODEGEN_DIR)/sourcefiles
CSR_TEMPLATE         := $(CSRS_CODEGEN_DIR)/templates/csr_template.json
CSR_GEN_JSON_SCRIPT  := $(CSRS_CODEGEN_DIR)/gen_csr_json.py
CSRS_MERGE_SCRIPT    := $(CSRS_CODEGEN_DIR)/merge_csrs_json.py
CSR_GEN_DIR          := $(CSRS_CODEGEN_DIR)/generated
CSRS_MERGED_JSON     := $(CSRS_CODEGEN_DIR)/csrs.json
CSR_YAMLS            := $(wildcard $(CSR_YAML_DIR)/*.yaml)
CSR_GEN_JSONS        := $(patsubst $(CSR_YAML_DIR)/%.yaml,$(CSR_GEN_DIR)/%.json,$(CSR_YAMLS))

TARGET_PROC_SAFE     := $(shell printf '%s' "$(TARGET_PROC)" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9_]/_/g')
GEN_DIR              := $(CMAKE_BUILD_DIR)/gen/$(TARGET_PROC_SAFE)_rv$(TARGET_XLEN)
GEN_H_FILE           := $(GEN_DIR)/csrs_$(TARGET_PROC_SAFE)_rv$(TARGET_XLEN).h
GEN_WRAPPER_FILE     := $(GEN_DIR)/riscv_csrs.h

.PHONY: all clean clean_csr_json configure gen_csr_json merge_csr gen_csr build_test build_app verify_app run_app

all: build_app

clean:
	rm -rf $(CMAKE_BUILD_DIR)

clean_csr_json:
	rm -rf $(CSR_GEN_DIR)/*.json $(CSRS_MERGED_JSON)

configure: merge_csr
	cmake -S . -B $(CMAKE_BUILD_DIR) \
		-DCMAKE_TOOLCHAIN_FILE=$(CMAKE_TOOLCHAIN_FILE) \
		-DTARGET_PROC=$(TARGET_PROC) \
		-DTARGET_XLEN=$(TARGET_XLEN)

$(CSR_GEN_DIR)/%.json: $(CSR_YAML_DIR)/%.yaml $(CSR_TEMPLATE) $(CSR_GEN_JSON_SCRIPT)
	@mkdir -p $(CSR_GEN_DIR)
	python3 $(CSR_GEN_JSON_SCRIPT) "$<" "$(CSR_GEN_DIR)" "$(CSR_TEMPLATE)"

gen_csr_json: $(CSR_GEN_JSONS)

merge_csr: gen_csr_json
	python3 $(CSRS_MERGE_SCRIPT) --files $(CSR_GEN_JSONS) --out "$(CSRS_MERGED_JSON)" --deterministic

gen_csr: configure
	cmake --build $(CMAKE_BUILD_DIR) --target generate_csrs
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
	test -f "$(GEN_H_FILE)"
	test -f "$(GEN_WRAPPER_FILE)"

run_app: build_app
	$(QEMU_BIN) -machine virt -nographic -bios none -kernel "$(CMAKE_APP_ELF)"