#ifndef RISCV_ZICSRS_H
#define RISCV_ZICSRS_H

#include "riscv_xlen.h"

#define RISCV_CSR_READ(csr) __extension__ ({            \
    riscv_xlen_t _val;                                  \
    __asm__ __volatile__("csrr %0, " #csr               \
                         : "=r"(_val)                   \
                         :                              \
                         : "memory");                   \
    _val;                                               \
})

#define RISCV_CSR_WRITE(csr, val) do {                  \
    riscv_xlen_t _tmp = (riscv_xlen_t)(val);            \
    __asm__ __volatile__("csrw " #csr ", %0"            \
                         :                              \
                         : "r"(_tmp)                    \
                         : "memory");                   \
} while (0)

#define RISCV_CSR_SET(csr, mask) do {                   \
    riscv_xlen_t _tmp = (riscv_xlen_t)(mask);           \
    __asm__ __volatile__("csrs " #csr ", %0"            \
                         :                              \
                         : "r"(_tmp)                    \
                         : "memory");                   \
} while (0)

#define RISCV_CSR_CLEAR(csr, mask) do {                 \
    riscv_xlen_t _tmp = (riscv_xlen_t)(mask);           \
    __asm__ __volatile__("csrc " #csr ", %0"            \
                         :                              \
                         : "r"(_tmp)                    \
                         : "memory");                   \
} while (0)

#define RISCV_CSR_READ_CLEAR(csr, mask) __extension__ ({\
    riscv_xlen_t _prev;                                 \
    riscv_xlen_t _tmp = (riscv_xlen_t)(mask);           \
    __asm__ __volatile__("csrrc %0, " #csr ", %1"       \
                         : "=r"(_prev)                  \
                         : "r"(_tmp)                    \
                         : "memory");                   \
    _prev;                                              \
})

#endif /* RISCV_ZICSRS_H */