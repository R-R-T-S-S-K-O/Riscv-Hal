cmake_minimum_required(VERSION 4.3.4)

project(riscv-hal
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

# Track explicit TARGET_PROC passed via CLI (-DTARGET_PROC=...)
if(DEFINED TARGET_PROC)
    get_property(_TARGET_PROC_CACHE_TYPE CACHE TARGET_PROC PROPERTY TYPE)
    if(NOT _TARGET_PROC_CACHE_TYPE OR _TARGET_PROC_CACHE_TYPE STREQUAL "UNINITIALIZED")
        set(_TARGET_PROC_EXPLICIT TRUE CACHE INTERNAL "Explicit TARGET_PROC provided")
    endif()
endif()

# Allow aliases / environment / toolchain processor when TARGET_PROC was not explicitly passed
if(DEFINED TARGET_CORE AND NOT TARGET_CORE STREQUAL "")
    set(TARGET_PROC "${TARGET_CORE}" CACHE STRING "Target Core" FORCE)
    set(_TARGET_PROC_EXPLICIT TRUE CACHE INTERNAL "Explicit TARGET_PROC provided")
elseif(DEFINED CORE AND NOT CORE STREQUAL "")
    set(TARGET_PROC "${CORE}" CACHE STRING "Target Core" FORCE)
    set(_TARGET_PROC_EXPLICIT TRUE CACHE INTERNAL "Explicit TARGET_PROC provided")
elseif(NOT _TARGET_PROC_EXPLICIT)
    if(DEFINED ENV{TARGET_PROC} AND NOT "$ENV{TARGET_PROC}" STREQUAL "")
        set(TARGET_PROC "$ENV{TARGET_PROC}" CACHE STRING "Target Core" FORCE)
    elseif(DEFINED CMAKE_SYSTEM_PROCESSOR AND NOT CMAKE_SYSTEM_PROCESSOR STREQUAL "")
        string(TOLOWER "${CMAKE_SYSTEM_PROCESSOR}" _SYS_PROC_LOWER)
        if(_SYS_PROC_LOWER IN_LIST SUPPORTED_CORES)
            set(TARGET_PROC "${_SYS_PROC_LOWER}" CACHE STRING "Target Core" FORCE)
        endif()
    endif()
endif()

set(TARGET_PROC "generic" CACHE STRING "Target Core")
set_property(CACHE TARGET_PROC PROPERTY STRINGS ${SUPPORTED_CORES})

# Normalize target core identifier
string(TOLOWER "${TARGET_PROC}" TARGET_PROC_LOWER)
string(REGEX REPLACE "[^a-z0-9_]" "_" TARGET_PROC_SAFE "${TARGET_PROC_LOWER}")

# Check if the selected core is supported
if(TARGET_PROC_SAFE STREQUAL "" OR NOT TARGET_PROC_SAFE IN_LIST SUPPORTED_CORES)
    message(FATAL_ERROR "ERROR: Core not supported: '${TARGET_PROC}'. Supported cores: ${SUPPORTED_CORES}")
endif()

# Detect whether TARGET_XLEN was explicitly provided (-DTARGET_XLEN=... or non-cache var)
set(_XLEN_EXPLICITLY_SET FALSE)
if(DEFINED TARGET_XLEN)
    get_property(_TARGET_XLEN_CACHE_TYPE CACHE TARGET_XLEN PROPERTY TYPE)
    if(NOT _TARGET_XLEN_CACHE_TYPE)
        set(TARGET_XLEN "${TARGET_XLEN}" CACHE STRING "XLEN (${SUPPORTED_XLEN})" FORCE)
        set(_XLEN_EXPLICITLY_SET TRUE)
    elseif(_TARGET_XLEN_CACHE_TYPE STREQUAL "UNINITIALIZED")
        set(_XLEN_EXPLICITLY_SET TRUE)
    endif()
endif()

# Automatically set XLEN=32 for `hazard3` when TARGET_XLEN is omitted or stale from another core
if(TARGET_PROC_SAFE STREQUAL "hazard3")
    if(NOT _XLEN_EXPLICITLY_SET AND (NOT DEFINED TARGET_XLEN OR TARGET_XLEN STREQUAL "" OR NOT _PREV_TARGET_PROC STREQUAL "hazard3"))
        set(TARGET_XLEN "32" CACHE STRING "XLEN (${SUPPORTED_XLEN})" FORCE)
        message(STATUS "TARGET_XLEN not specified for 'hazard3'; automatically setting XLEN=32")
    endif()
endif()

set(TARGET_XLEN "32" CACHE STRING "XLEN (${SUPPORTED_XLEN})")
set_property(CACHE TARGET_XLEN PROPERTY STRINGS ${SUPPORTED_XLEN})
set(_PREV_TARGET_PROC "${TARGET_PROC_SAFE}" CACHE INTERNAL "Previous normalized target core")

# Check if the selected XLEN is supported
if(NOT TARGET_XLEN IN_LIST SUPPORTED_XLEN)
    message(FATAL_ERROR "ERROR: XLEN not supported: '${TARGET_XLEN}'. Supported values: ${SUPPORTED_XLEN}")
endif()

# Specific check for `hazard3` core, which only supports XLEN=32
if(TARGET_PROC_SAFE STREQUAL "hazard3" AND NOT TARGET_XLEN STREQUAL "32")
    message(FATAL_ERROR "ERROR: 'hazard3' core supports only XLEN=32 (got XLEN=${TARGET_XLEN})")
endif()

message(STATUS "riscv-hal target configuration: core=${TARGET_PROC_SAFE}, XLEN=${TARGET_XLEN}")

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

# Per-configuration build output directory (.build/gen/<core>_<xlen>/)
set(CSRS_GEN_DIR        "${CMAKE_CURRENT_BINARY_DIR}/gen/${TARGET_PROC_SAFE}_${TARGET_XLEN}")
set(CSRS_BASE_JSON_FILE "${CSRS_GEN_DIR}/csrs.json")
set(CSRS_OUT_H_FILENAME "csrs_${TARGET_PROC_SAFE}_${TARGET_XLEN}.h")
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

# Generate stable wrapper header (`riscv_csrs.h`) pointing to `csrs_<core>_<xlen>.h`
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

# Stage 1: Merge per-register JSONs into per-build `.build/gen/<core>_<xlen>/csrs.json`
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

# Stage 3: Generate C99 header (`csrs_<core>_<xlen>.h`)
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
add_library(riscv-hal STATIC
    "${RISCV_CSRS_C_SOURCE}"
)

add_dependencies(riscv-hal generate_csrs)

target_include_directories(riscv-hal
    PUBLIC
        "${CMAKE_CURRENT_SOURCE_DIR}/include"
        "${CSRS_GEN_DIR}"
)

target_sources(riscv-hal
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
add_library(riscv-hal_tests STATIC
    tests/toolchain/expose.c
)

target_link_libraries(riscv-hal_tests
    PRIVATE
        riscv-hal
)
# ------------------------------------------

# ------------- Library Test -------------
set(APP_LINKER_SCRIPT "${CMAKE_CURRENT_SOURCE_DIR}/tests/lib/linker.ld")
if(NOT EXISTS "${APP_LINKER_SCRIPT}")
    message(FATAL_ERROR "ERROR: Linker script not found: ${APP_LINKER_SCRIPT}")
endif()

add_executable(riscv-hal_app
    tests/lib/start.s
    tests/lib/main.c
)

target_link_libraries(riscv-hal_app
    PRIVATE
        riscv-hal
)

target_link_options(riscv-hal_app
    PRIVATE
        -nostdlib
        "-T${APP_LINKER_SCRIPT}"
)

set_target_properties(riscv-hal_app PROPERTIES
    LINK_DEPENDS "${APP_LINKER_SCRIPT}"
)
# ----------------------------------------