#ifndef RISCV_ZICSRS_H
#define RISCV_ZICSRS_H

#include "riscv_xlen.h"

#define RISCV_READ_CSR(csr)
({              \
    riscv_xlen_t _val;                                  \
    __asm__ __volatile__("csrr %0, " #csr               \
                         : "=r"(val)                    \
                         :                              \
                         : "memory");                   \
    _val;                                               \
})

#define RISCV_WRITE_CSR(csr, val) 
({        \
    __asm__ __volatile__("csrw " #csr ", %0"            \
                         :                              \
                         : "r"(val)                     \
                         : "memory");                   \
}) while(0)

#define RISCV_SET_CSR(csr, mask) do {                   \
    riscv_xlen_t _tmp = (riscv_xlen_t)(mask);           \
    __asm__ __volatile__("csrs " #csr ", %0"            \
                         :                              \
                         : "r"(_tmp)                    \
                         : "memory");                   \
} while (0)

#define RISCV_CLEAR_CSR(csr, mask) do {                 \
    riscv_xlen_t _tmp = (riscv_xlen_t)(mask);           \
    __asm__ __volatile__("csrc " #csr ", %0"            \
                         :                              \
                         : "r"(_tmp)                    \
                         : "memory");                   \
} while (0)

#define RISCV_READ_CLEAR_CSR(csr, mask) ({              \
    riscv_xlen_t _prev;                                 \
    riscv_xlen_t _tmp = (riscv_xlen_t)(mask);           \
    __asm__ __volatile__("csrrc %0, " #csr ", %1"       \
                         : "=r"(_prev)                  \
                         : "r"(_tmp)                    \
                         : "memory");                   \
    _prev;                                              \
})

#define RISCV_WRITE_CSR(csr, val)

#endif /* RISCV_ZICSRS_H */