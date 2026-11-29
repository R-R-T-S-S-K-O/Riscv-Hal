/**
 * @file riscv_fence.h
 * @brief RISC-V compiler and memory/I/O ordering barrier primitives.
 *
 * This header defines inline and external barrier routines used to constrain
 * compiler instruction reordering and enforce memory and input/output (I/O)
 * ordering semantics on RISC-V targets.
 */

#ifndef RISCV_FENCE_H
#define RISCV_FENCE_H

/**
 * @brief Enforces a compiler-level memory barrier without emitting a hardware
 *        fence instruction.
 *
 * Prevents the compiler from reordering memory accesses across this point or
 * caching memory values in registers across the barrier.
 */
__attribute__((always_inline))
static inline void static_riscv_compiler_barrier(void) {
    __asm__ __volatile__("" ::: "memory");
}

/**
 * @brief Enforces a full read/write memory ordering barrier (`fence rw, rw`).
 *
 * Ensures that all preceding memory reads and writes become visible prior to
 * any subsequent memory reads and writes.
 */
__attribute__((always_inline))
static inline void static_riscv_fence_rw_rw(void) {
    __asm__ __volatile__("fence rw, rw" ::: "memory");
}

/**
 * @brief Enforces ordering from prior memory writes to subsequent I/O writes
 *        (`fence w, o`).
 *
 * Ensures that preceding stores to memory are ordered before subsequent writes
 * to I/O or peripheral registers.
 */
__attribute__((always_inline))
static inline void static_riscv_fence_w_o(void) {
    __asm__ __volatile__("fence w, o" ::: "memory");
}

/**
 * @brief Enforces ordering from prior I/O operations to subsequent memory
 *        reads (`fence i, r`).
 *
 * Ensures that preceding I/O reads/operations are ordered before subsequent
 * reads from memory.
 */
__attribute__((always_inline))
static inline void static_riscv_fence_i_r(void) {
    __asm__ __volatile__("fence i, r" ::: "memory");
}

/**
 * @brief Enforces a full I/O and memory ordering barrier
 *        (`fence iorw, iorw`).
 *
 * Ensures that all preceding I/O and memory operations are ordered prior to
 * any subsequent I/O and memory operations.
 */
__attribute__((always_inline))
static inline void static_riscv_fence_iorw_iorw(void) {
    __asm__ __volatile__("fence iorw, iorw" ::: "memory");
}

/**
 * @brief External entry point for `static_riscv_compiler_barrier()`.
 */
void riscv_compiler_barrier(void) {
    static_riscv_compiler_barrier();
}

/**
 * @brief External entry point for `static_riscv_fence_rw_rw()`.
 */
void riscv_fence_rw_rw(void) {
    static_riscv_fence_rw_rw();
}

/**
 * @brief External entry point for `static_riscv_fence_w_o()`.
 */
void riscv_fence_w_o(void) {
    static_riscv_fence_w_o();
}

/**
 * @brief External entry point for `static_riscv_fence_i_r()`.
 */
void riscv_fence_i_r(void) {
    static_riscv_fence_i_r();
}

/**
 * @brief External entry point for `static_riscv_fence_iorw_iorw()`.
 */
void riscv_fence_iorw_iorw(void) {
    static_riscv_fence_iorw_iorw();
}

#endif /* RISCV_FENCE_H */