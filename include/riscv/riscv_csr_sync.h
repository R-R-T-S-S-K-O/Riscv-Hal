#ifndef RISCV_CSR_SYNC_H
#define RISCV_CSR_SYNC_H

#include "riscv_fence.h"
#include "riscv_zicsrs.h"

#define RISCV_CSR_READ_FENCED(csr) ({                   \
    static_riscv_fence_iorw_iorw();                     \
    riscv_xlen_t _val = RISCV_CSR_READ(csr);            \
    static_riscv_fence_iorw_iorw();                     \
    _val;                                               \
})

#define RISCV_CSR_WRITE_FENCED(csr, val) do {           \
    static_riscv_fence_iorw_iorw();                     \
    RISCV_CSR_WRITE(csr, (val));                        \
    static_riscv_fence_iorw_iorw();                     \
} while (0)

#define RISCV_CSR_UPDATE_ATOMIC(csr, clear_mask, set_mask) do {                 \
    riscv_xlen_t _mie_prev = RISCV_CSR_READ_CLEAR(mstatus, (riscv_xlen_t)0x8U); \
    riscv_xlen_t _reg = RISCV_CSR_READ(csr);                                    \
    _reg = (_reg & ~(riscv_xlen_t)(clear_mask)) | (riscv_xlen_t)(set_mask);     \
    RISCV_CSR_WRITE(csr, _reg);                                                 \
    if ((_mie_prev & (riscv_xlen_t)0x8U) != 0U) {                               \
        RISCV_CSR_SET(mstatus, (riscv_xlen_t)0x8U);                             \
    }                                                                           \
} while (0)

#endif /* RISCV_CSR_SYNC_H */