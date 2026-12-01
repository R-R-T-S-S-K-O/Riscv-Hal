cmake_minimum_required(VERSION 4.3.4)

project(riscvlib
    VERSION 0.1.0
    LANGUAGES C ASM
)

find_package(Python3 COMPONENTS Interpreter REQUIRED)

set(CMAKE_C_STANDARD 99)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)

# Supported XLEN and cores
set(SUPPORTED_XLEN "32" "64" "128")
set(SUPPORTED_CORES "generic" "hazard3")

set(TARGET_PROC "generic" CACHE STRING "Target Core")
set(TARGET_XLEN "32"      CACHE STRING "XLEN (${SUPPORTED_XLEN})")
set_property(CACHE TARGET_PROC PROPERTY STRINGS ${SUPPORTED_CORES})
set_property(CACHE TARGET_XLEN PROPERTY STRINGS ${SUPPORTED_XLEN})

# Normalize target core identifier
string(TOLOWER "${TARGET_PROC}" TARGET_PROC_LOWER)
string(REGEX REPLACE "[^a-z0-9_]" "_" TARGET_PROC_SAFE "${TARGET_PROC_LOWER}")

# Check if the selected XLEN is supported
if(NOT TARGET_XLEN IN_LIST SUPPORTED_XLEN)
    message(FATAL_ERROR "ERROR: XLEN not supported: '${TARGET_XLEN}'. Supported values: ${SUPPORTED_XLEN}")
endif()

# Check if the selected core is supported
if(TARGET_PROC_SAFE STREQUAL "" OR NOT TARGET_PROC_SAFE IN_LIST SUPPORTED_CORES)
    message(FATAL_ERROR "ERROR: Core not supported: '${TARGET_PROC}'. Supported cores: ${SUPPORTED_CORES}")
endif()

# Specific check for `hazard3` core, which only supports XLEN=32
if(TARGET_PROC_SAFE STREQUAL "hazard3" AND NOT TARGET_XLEN STREQUAL "32")
    message(FATAL_ERROR "ERROR: 'hazard3' core supports only XLEN=32 (got XLEN=${TARGET_XLEN})")
endif()

# Check consistency between TARGET_XLEN and active C compiler pointer width (when cross-compiling)
if(CMAKE_CROSSCOMPILING AND DEFINED CMAKE_SIZEOF_VOID_P)
    math(EXPR COMPILER_XLEN "${CMAKE_SIZEOF_VOID_P} * 8")
    if(NOT COMPILER_XLEN EQUAL TARGET_XLEN)
        message(FATAL_ERROR
            "ERROR: Toolchain XLEN mismatch: compiler targets ${COMPILER_XLEN}-bit, "
            "but TARGET_XLEN is set to ${TARGET_XLEN}"
        )
    endif()
endif()

# Codegen scripts, templates, and per-CSR JSON directory
set(CSRS_MERGE_SCRIPT   "${CMAKE_CURRENT_SOURCE_DIR}/codegen/csrs/merge_csrs_json.py")
set(CSRS_RESOLVE_SCRIPT "${CMAKE_CURRENT_SOURCE_DIR}/codegen/csrs/resolve_core_csrs.py")
set(CSRS_GEN_SCRIPT     "${CMAKE_CURRENT_SOURCE_DIR}/codegen/csrs/csrs_gen_header.py")
set(CSRS_TEMPLATES_DIR  "${CMAKE_CURRENT_SOURCE_DIR}/codegen/csrs/templates")
set(CSRS_WRAPPER_H_IN   "${CSRS_TEMPLATES_DIR}/riscv_csrs.h.in")
set(CSRS_WRAPPER_C_IN   "${CSRS_TEMPLATES_DIR}/riscv_csrs.c.in")
set(CSRS_PER_REG_DIR    "${CMAKE_CURRENT_SOURCE_DIR}/codegen/csrs/generated")

file(GLOB CSR_PER_REG_FILES CONFIGURE_DEPENDS "${CSRS_PER_REG_DIR}/*.json")

# Core-specific paths (submodule under cores/<core>/)
set(CORE_DIR            "${CMAKE_CURRENT_SOURCE_DIR}/cores/${TARGET_PROC_SAFE}")
set(CORE_SPEC_JSON      "${CORE_DIR}/${TARGET_PROC_SAFE}_core.json")
set(CORE_CSRS_DIR       "${CORE_DIR}/csrs/generated")

# Per-configuration build output directory (.build/gen/<core>_rv<xlen>/)
set(CSRS_GEN_DIR        "${CMAKE_CURRENT_BINARY_DIR}/gen/${TARGET_PROC_SAFE}_rv${TARGET_XLEN}")
set(CSRS_BASE_JSON_FILE "${CSRS_GEN_DIR}/csrs.json")
set(CSRS_OUT_H_FILENAME "csrs_${TARGET_PROC_SAFE}_rv${TARGET_XLEN}.h")
set(CSRS_OUT_H_FILE     "${CSRS_GEN_DIR}/${CSRS_OUT_H_FILENAME}")
set(CSRS_WRAPPER_H_FILE "${CSRS_GEN_DIR}/riscv_csrs.h")

# Check if required codegen inputs exist
if(NOT EXISTS "${CSRS_MERGE_SCRIPT}")
    message(FATAL_ERROR "ERROR: CSR merge script not found: ${CSRS_MERGE_SCRIPT}")
endif()
if(NOT EXISTS "${CSRS_GEN_SCRIPT}")
    message(FATAL_ERROR "ERROR: CSR generation script not found: ${CSRS_GEN_SCRIPT}")
endif()
if(NOT EXISTS "${CSRS_WRAPPER_H_IN}")
    message(FATAL_ERROR "ERROR: CSR header wrapper template not found: ${CSRS_WRAPPER_H_IN}")
endif()
list(LENGTH CSR_PER_REG_FILES CSR_PER_REG_COUNT)
if(CSR_PER_REG_COUNT EQUAL 0)
    message(FATAL_ERROR "ERROR: No per-CSR JSON files found in: ${CSRS_PER_REG_DIR}")
endif()

# Generate stable wrapper header (`riscv_csrs.h`) pointing to `csrs_<core>_rv<xlen>.h`
configure_file(
    "${CSRS_WRAPPER_H_IN}"
    "${CSRS_WRAPPER_H_FILE}"
    @ONLY
)

set(CSRS_GENERATED_DEPS
    "${CSRS_BASE_JSON_FILE}"
    "${CSRS_OUT_H_FILE}"
    "${CSRS_WRAPPER_H_FILE}"
)

# Generate wrapper C source from `riscv_csrs.c.in` if present, otherwise use static source
if(EXISTS "${CSRS_WRAPPER_C_IN}")
    set(CSRS_WRAPPER_C_FILE "${CSRS_GEN_DIR}/riscv_csrs.c")
    configure_file(
        "${CSRS_WRAPPER_C_IN}"
        "${CSRS_WRAPPER_C_FILE}"
        @ONLY
    )
    set(RISCV_CSRS_C_SOURCE "${CSRS_WRAPPER_C_FILE}")
    list(APPEND CSRS_GENERATED_DEPS "${CSRS_WRAPPER_C_FILE}")
else()
    set(RISCV_CSRS_C_SOURCE "${CMAKE_CURRENT_SOURCE_DIR}/src/riscv/csrs/riscv_csrs.c")
endif()

# Stage 1: Merge per-register JSONs into per-build `.build/gen/<core>_rv<xlen>/csrs.json`
add_custom_command(
    OUTPUT "${CSRS_BASE_JSON_FILE}"
    COMMAND "${CMAKE_COMMAND}" -E make_directory "${CSRS_GEN_DIR}"
    COMMAND "${Python3_EXECUTABLE}" "${CSRS_MERGE_SCRIPT}"
            --files ${CSR_PER_REG_FILES}
            --out "${CSRS_BASE_JSON_FILE}"
            --deterministic
    DEPENDS
        "${CSRS_MERGE_SCRIPT}"
        ${CSR_PER_REG_FILES}
    COMMENT "Merging base CSR bundle: ${CSRS_BASE_JSON_FILE}"
    VERBATIM
)

# Stage 2 (optional): Resolve core-specific CSR bundle (`csrs_<core>.json`) when core JSON exists
if(EXISTS "${CORE_SPEC_JSON}")
    if(NOT EXISTS "${CSRS_RESOLVE_SCRIPT}")
        message(FATAL_ERROR "ERROR: Core CSR resolver script not found: ${CSRS_RESOLVE_SCRIPT}")
    endif()

    set(CSRS_ACTIVE_JSON "${CSRS_GEN_DIR}/csrs_${TARGET_PROC_SAFE}.json")
    set(CORE_CSRS_DIR_ARGS "")
    if(EXISTS "${CORE_CSRS_DIR}")
        set(CORE_CSRS_DIR_ARGS --core-csrs-dir "${CORE_CSRS_DIR}")
    endif()

    add_custom_command(
        OUTPUT "${CSRS_ACTIVE_JSON}"
        COMMAND "${CMAKE_COMMAND}" -E make_directory "${CSRS_GEN_DIR}"
        COMMAND "${Python3_EXECUTABLE}" "${CSRS_RESOLVE_SCRIPT}"
                --base-json "${CSRS_BASE_JSON_FILE}"
                --core-json "${CORE_SPEC_JSON}"
                --xlen "${TARGET_XLEN}"
                ${CORE_CSRS_DIR_ARGS}
                --out "${CSRS_ACTIVE_JSON}"
        DEPENDS
            "${CSRS_RESOLVE_SCRIPT}"
            "${CSRS_BASE_JSON_FILE}"
            "${CORE_SPEC_JSON}"
        COMMENT "Resolving core CSR bundle: csrs_${TARGET_PROC_SAFE}.json"
        VERBATIM
    )
    list(APPEND CSRS_GENERATED_DEPS "${CSRS_ACTIVE_JSON}")
else()
    set(CSRS_ACTIVE_JSON "${CSRS_BASE_JSON_FILE}")
endif()

# Stage 3: Generate C99 header (`csrs_<core>_rv<xlen>.h`)
add_custom_command(
    OUTPUT "${CSRS_OUT_H_FILE}"
    COMMAND "${CMAKE_COMMAND}" -E make_directory "${CSRS_GEN_DIR}"
    COMMAND "${Python3_EXECUTABLE}" "${CSRS_GEN_SCRIPT}"
            --core "${TARGET_PROC_SAFE}"
            --xlen "${TARGET_XLEN}"
            --json "${CSRS_ACTIVE_JSON}"
            --out  "${CSRS_OUT_H_FILE}"
    DEPENDS
        "${CSRS_GEN_SCRIPT}"
        "${CSRS_ACTIVE_JSON}"
    COMMENT "Generating CSR header: ${CSRS_OUT_H_FILENAME} (core=${TARGET_PROC_SAFE}, XLEN=${TARGET_XLEN})"
    VERBATIM
)

add_custom_target(generate_csrs
    DEPENDS ${CSRS_GENERATED_DEPS}
)

# ------------- Library (STATIC) -------------
add_library(riscvlib STATIC
    "${RISCV_CSRS_C_SOURCE}"
)

add_dependencies(riscvlib generate_csrs)

target_include_directories(riscvlib
    PUBLIC
        "${CMAKE_CURRENT_SOURCE_DIR}/include"
        "${CSRS_GEN_DIR}"
)

target_sources(riscvlib
    PUBLIC
        FILE_SET generated_headers
        TYPE HEADERS
        BASE_DIRS "${CSRS_GEN_DIR}"
        FILES
            "${CSRS_WRAPPER_H_FILE}"
            "${CSRS_OUT_H_FILE}"
)

# Include core-specific HAL submodule CMake if present
if(EXISTS "${CORE_DIR}/CMakeLists.txt")
    add_subdirectory("${CORE_DIR}")
endif()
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
set(APP_LINKER_SCRIPT "${CMAKE_CURRENT_SOURCE_DIR}/tests/lib/linker.ld")
if(NOT EXISTS "${APP_LINKER_SCRIPT}")
    message(FATAL_ERROR "ERROR: Linker script not found: ${APP_LINKER_SCRIPT}")
endif()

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
        "-T${APP_LINKER_SCRIPT}"
)

set_target_properties(riscvlib_app PROPERTIES
    LINK_DEPENDS "${APP_LINKER_SCRIPT}"
)
# ----------------------------------------