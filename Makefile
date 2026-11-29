CMAKE_BUILD_DIR         := ./.build
CMAKE_TOOLCHAIN_FILE    := cmake/toolchains/rv32-toolchain.cmake
CMAKE_TEST_LIB_OBJ      := $(CMAKE_BUILD_DIR)/CMakeFiles/riscvlib_tests.dir/tests/toolchain/lib_test.c.obj
CMAKE_APP_ELF           := $(CMAKE_BUILD_DIR)/riscvlib_app

TARGET_PROC             ?= generic
TARGET_XLEN             ?= 32

GEN_DIR                 := $(CMAKE_BUILD_DIR)/gen/$(TARGET_PROC)_rv$(TARGET_XLEN)
GEN_H_FILE              := $(GEN_DIR)/csr_$(TARGET_PROC)_rv$(TARGET_XLEN).h

.PHONY: clean
clean:
	rm -rf $(CMAKE_BUILD_DIR)

.PHONY: configure
configure:
	cmake -S . -B $(CMAKE_BUILD_DIR) \
		-DCMAKE_TOOLCHAIN_FILE=$(CMAKE_TOOLCHAIN_FILE) \
		-DTARGET_PROC=$(TARGET_PROC) \
		-DTARGET_XLEN=$(TARGET_XLEN)

.PHONY: gen_csr
gen_csr: configure
	cmake --build $(CMAKE_BUILD_DIR) --target generate_csrs

.PHONY: verify_test_lib
verify_test_lib: build_test
	@echo "Verifying library object..."
	file $(CMAKE_TEST_LIB_OBJ)
	test -f $(GEN_H_FILE)

.PHONY: build_test
build_test: configure
	@echo "Building library and toolchain test..."
	cmake --build $(CMAKE_BUILD_DIR) --target riscvlib_tests

.PHONY: build_app
build_app: configure
	@echo "Building bare-metal app..."
	cmake --build $(CMAKE_BUILD_DIR) --target riscvlib_app

.PHONY: verify_app
verify_app: build_app
	@echo "Verifying bare-metal ELF..."
	file $(CMAKE_APP_ELF)
	riscv64-linux-gnu-objdump -h $(CMAKE_APP_ELF)
	test -f $(GEN_H_FILE)

.PHONY: run_app
run_app: build_app
	qemu-system-riscv32 -machine virt -nographic -bios none -kernel $(CMAKE_APP_ELF)