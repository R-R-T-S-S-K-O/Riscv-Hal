#include <riscv_lib.h>

riscv_xlen_t xlen_toolchain_test(void)
{
    riscv_xlen_t xlen = RISCV_XLEN;
    return xlen;
}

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

void fence_toolchain_test(void)
{
    riscv_compiler_barrier();
    riscv_fence_rw_rw();
    riscv_fence_w_o();
    riscv_fence_i_r();
    riscv_fence_iorw_iorw();
}

void zifencei_toolchain_test(void)
{
    riscv_fence_i();
}

void zicsrs_toolchain_test(void)
{
    riscv_xlen_t val = RISCV_CSR_READ(mscratch);

    RISCV_CSR_WRITE(mscratch, (riscv_xlen_t)0U);
    RISCV_CSR_SET(mscratch, (riscv_xlen_t)0x55U);
    RISCV_CSR_CLEAR(mscratch, (riscv_xlen_t)0x05U);
    val = RISCV_CSR_READ_CLEAR(mscratch, (riscv_xlen_t)0x50U);

    RISCV_CSR_WRITE(mscratch, val);
}