cmake_minimum_required(VERSION 4.3.4)

project(riscvlib
    VERSION 0.1.0
    LANGUAGES C ASM
)

find_package(Python3 COMPONENTS Interpreter REQUIRED)

set(CMAKE_C_STANDARD 99)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)

set(TARGET_PROC "generic" CACHE STRING "Processore target")
set(TARGET_XLEN "32"      CACHE STRING "XLEN (32, 64 o 128)")
set_property(CACHE TARGET_XLEN PROPERTY STRINGS "32" "64" "128")

string(TOLOWER "${TARGET_PROC}" TARGET_PROC_LOWER)
string(REGEX REPLACE "[^a-z0-9_]" "_" TARGET_PROC_SAFE "${TARGET_PROC_LOWER}")

set(CSR_GEN_SCRIPT "${CMAKE_CURRENT_SOURCE_DIR}/codegen/csrs/csrs_gen_header.py")
set(CSR_JSON_FILE   "${CMAKE_CURRENT_SOURCE_DIR}/codegen/csrs/csrs.json")
set(CSR_GEN_DIR     "${CMAKE_CURRENT_BINARY_DIR}/gen/${TARGET_PROC_SAFE}_rv${TARGET_XLEN}")
set(CSR_OUT_H_FILE  "${CSR_GEN_DIR}/csr_${TARGET_PROC_SAFE}_rv${TARGET_XLEN}.h")

if(NOT EXISTS "${CSR_JSON_FILE}")
    message(FATAL_ERROR "File JSON CSR non trovato: ${CSR_JSON_FILE}")
endif()

add_custom_command(
    OUTPUT "${CSR_OUT_H_FILE}"
    COMMAND "${CMAKE_COMMAND}" -E make_directory "${CSR_GEN_DIR}"
    COMMAND "${Python3_EXECUTABLE}" "${CSR_GEN_SCRIPT}"
            --core "${TARGET_PROC}"
            --xlen "${TARGET_XLEN}"
            --json "${CSR_JSON_FILE}"
            --out  "${CSR_OUT_H_FILE}"
    DEPENDS
        "${CSR_GEN_SCRIPT}"
        "${CSR_JSON_FILE}"
    COMMENT "Generazione header CSR: ${CSR_OUT_H_FILE} (core=${TARGET_PROC}, XLEN=${TARGET_XLEN})"
    VERBATIM
)

add_custom_target(generate_csrs DEPENDS "${CSR_OUT_H_FILE}")

# ------------- Library (STATIC) -------------
add_library(riscvlib STATIC
    src/riscv/csrs/riscv_csrs.c
    src/riscv/csrs/riscv_mstatus_csr.c
)

add_dependencies(riscvlib generate_csrs)

target_include_directories(riscvlib
    PUBLIC
        "${CMAKE_CURRENT_SOURCE_DIR}/include"
        "${CSR_GEN_DIR}"
)

target_sources(riscvlib
    PUBLIC
        FILE_SET generated_headers
        TYPE HEADERS
        BASE_DIRS "${CSR_GEN_DIR}"
        FILES "${CSR_OUT_H_FILE}"
)
# --------------------------------------------

# ------------- Toolchain test -------------
add_library(riscvlib_tests STATIC
    tests/toolchain/lib_test.c
)

target_link_libraries(riscvlib_tests
    PRIVATE
        riscvlib
)
# ------------------------------------------

# ------------- Library Test -------------
add_executable(riscvlib_app
    tests/lib/start.s
    tests/lib/main.c
)

target_link_libraries(riscvlib_app
    PRIVATE
        riscvlib
)

target_link_options(riscvlib_app
    PRIVATE
        -nostdlib
        -T${CMAKE_CURRENT_SOURCE_DIR}/tests/lib/linker.ld
)
# ----------------------------------------