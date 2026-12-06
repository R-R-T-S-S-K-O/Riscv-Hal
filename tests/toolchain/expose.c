/**
 * @file expose.c
 * @brief Toolchain compilation and public API exposure test suite.
 *
 * Verifies that all static library headers compile cleanly and that their
 * public functions, macros, and type definitions are properly exposed when
 * including `<riscv_lib.h>`. Each test function validates a specific header
 * module under `include/riscv/`.
 *
 * @note Auto-generated CSR headers and functions produced by the codegen
 *       pipeline are excluded from this test suite.
 */

#include <riscv_lib.h>

/**
 * @brief Verifies the exposure of the `RISCV_XLEN` macro and `riscv_xlen_t`
 *        type definition from `include/riscv/riscv_xlen.h`.
 *
 * @return The configured architecture register width (`RISCV_XLEN`).
 */
riscv_xlen_t xlen_toolchain_test(void)
{
    riscv_xlen_t xlen = RISCV_XLEN;
    return xlen;
}

/**
 * @brief Verifies the exposure of fenced and atomic CSR synchronization
 *        macros (`RISCV_CSR_READ_FENCED`, `RISCV_CSR_WRITE_FENCED`, and
 *        `RISCV_CSR_UPDATE_ATOMIC`) from `include/riscv/riscv_csr_sync.h`.
 */
void csr_sync_toolchain_test(void)
{
    riscv_xlen_t clear_mask = (riscv_xlen_t)0x1U;
    riscv_xlen_t set_mask   = (riscv_xlen_t)0x2U;
    riscv_xlen_t val        = (riscv_xlen_t)0x12345678U;

    (void)RISCV_CSR_READ_FENCED(mstatus);
    (void)RISCV_CSR_READ_FENCED(mtvec);
    (void)RISCV_CSR_READ_FENCED(mscratch);

    RISCV_CSR_WRITE_FENCED(mstatus, val);
    RISCV_CSR_WRITE_FENCED(mtvec, val);
    RISCV_CSR_WRITE_FENCED(mscratch, val);

    RISCV_CSR_UPDATE_ATOMIC(mstatus, clear_mask, set_mask);
    RISCV_CSR_UPDATE_ATOMIC(mtvec, clear_mask, set_mask);
    RISCV_CSR_UPDATE_ATOMIC(mscratch, clear_mask, set_mask);
}

/**
 * @brief Verifies the exposure of compiler barrier and memory ordering fence
 *        primitives (`riscv_compiler_barrier`, `riscv_fence_rw_rw`,
 *        `riscv_fence_w_o`, `riscv_fence_i_r`, and `riscv_fence_iorw_iorw`)
 *        from `include/riscv/riscv_fence.h`.
 */
void fence_toolchain_test(void)
{
    riscv_compiler_barrier();
    riscv_fence_rw_rw();
    riscv_fence_w_o();
    riscv_fence_i_r();
    riscv_fence_iorw_iorw();
}

/**
 * @brief Verifies the exposure of the instruction-stream synchronization
 *        primitive (`riscv_fence_i`) from `include/riscv/riscv_zifencei.h`.
 */
void zifencei_toolchain_test(void)
{
    riscv_fence_i();
}

/**
 * @brief Verifies the exposure of raw Zicsr register access macros
 *        (`RISCV_CSR_READ`, `RISCV_CSR_WRITE`, `RISCV_CSR_SET`,
 *        `RISCV_CSR_CLEAR`, and `RISCV_CSR_READ_CLEAR`) from
 *        `include/riscv/riscv_zicsrs.h`.
 */
void zicsrs_toolchain_test(void)
{
    riscv_xlen_t val = RISCV_CSR_READ(mscratch);

    RISCV_CSR_WRITE(mscratch, (riscv_xlen_t)0U);
    RISCV_CSR_SET(mscratch, (riscv_xlen_t)0x55U);
    RISCV_CSR_CLEAR(mscratch, (riscv_xlen_t)0x05U);
    val = RISCV_CSR_READ_CLEAR(mscratch, (riscv_xlen_t)0x50U);

    RISCV_CSR_WRITE(mscratch, val);
}