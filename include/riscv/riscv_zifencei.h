/**
 * @file riscv_zifencei.h
 * @brief RISC-V `Zifencei` instruction-fetch synchronization primitive.
 *
 * Declares and defines routines for executing the `fence.i` instruction to
 * synchronize instruction fetches with prior data stores on the local hart.
 */

#ifndef RISCV_ZIFENCE_H
#define RISCV_ZIFENCE_H

/**
 * @brief Executes the `fence.i` instruction inline to synchronize instruction
 *        fetch with prior memory stores on the current hart.
 */
__attribute__((always_inline))
static inline void static_riscv_fence_i(void)
{
#if defined(__riscv_zifencei)
    __asm__ __volatile__("fence.i" ::: "memory");
#else
    __asm__ __volatile__("fence rw, rw" ::: "memory");
#endif
}

/**
 * @brief External entry point for `static_riscv_fence_i()`.
 */
void riscv_fence_i(void)
{
    static_riscv_fence_i();
}

#endif /* RISCV_ZIFENCE_H */