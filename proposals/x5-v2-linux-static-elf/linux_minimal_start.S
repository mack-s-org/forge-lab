/* Link X5 + V2 + X10: Minimal, loader-free, libc-free Linux ARM64 runtime entry and exit.
 *
 * Zero glibc, zero musl, zero ld.so, zero malloc, zero GOT/PLT.
 * Uses ONLY three Linux ARM64 syscalls across the entire binary:
 *   - SYS_read (63)       [stdin fd 0 only]
 *   - SYS_write (64)      [stdout fd 1 / stderr fd 2 only]
 *   - SYS_exit_group (94) [64-bit exact exit status via cbz x0]
 */

    .section .note.GNU-stack,"",%progbits

    .bss
    .p2align 12
forge_arena_heap:
    .space 33554432          /* 32 MiB static heap (page-aligned, >= 8192 bytes, disjoint from .text/.data) */
forge_arena_stack:
    .space 16777216          /* 16 MiB static stack */
forge_arena_stack_end:

    .text
    .p2align 4

    .global _start
    .type _start, %function
_start:
    /* Populate cml_heap, cml_stack, cml_stackend with fixed, page-aligned, disjoint static arena bounds.
     * Satisfies entry-state alignment, ordering (h <= e, 8192 <= e - h), and heap-clear premises P1..P6
     * without dyld, ld.so, libc, or malloc. */
    adrp x0, forge_arena_heap
    add  x0, x0, :lo12:forge_arena_heap
    adrp x1, cml_heap
    add  x1, x1, :lo12:cml_heap
    str  x0, [x1]

    adrp x0, forge_arena_stack
    add  x0, x0, :lo12:forge_arena_stack
    adrp x1, cml_stack
    add  x1, x1, :lo12:cml_stack
    str  x0, [x1]

    adrp x0, forge_arena_stack_end
    add  x0, x0, :lo12:forge_arena_stack_end
    adrp x1, cml_stackend
    add  x1, x1, :lo12:cml_stackend
    str  x0, [x1]

    b    cml_main
    .size _start, . - _start

    .p2align 4
    .global cml_exit
    .type cml_exit, %function
cml_exit:
    /* Link X10: Proved in HOL4 (forge_refundExitStep):
     *   - Exact 64-bit check `cbz x0`: ONLY x0 == 0w exits 0 (Success).
     *   - ANY non-zero 64-bit x0 (including 2^32 or 256!) maps to exit code 2 (Resource_limit_hit).
     * Exact bytes: 40 00 00 b4  40 00 80 d2  c8 0b 80 d2  01 00 00 d4 */
    cbz  x0, .Lexit_zero
    mov  x0, #2
.Lexit_zero:
    mov  x8, #94             /* Linux ARM64 SYS_exit_group */
    svc  #0
    .size cml_exit, . - cml_exit

    .p2align 4
    .global cml_install
    .type cml_install, %function
cml_install:
    /* Dynamic code installation is unused by the refund program; fail closed with exit 2. */
    mov  x0, #2
    b    cml_exit
    .size cml_install, . - cml_install

    .p2align 4
    .global forge_sys_read
    .type forge_sys_read, %function
forge_sys_read:
    mov  x8, #63             /* Linux ARM64 SYS_read */
    svc  #0
    ret
    .size forge_sys_read, . - forge_sys_read

    .p2align 4
    .global forge_sys_write
    .type forge_sys_write, %function
forge_sys_write:
    mov  x8, #64             /* Linux ARM64 SYS_write */
    svc  #0
    ret
    .size forge_sys_write, . - forge_sys_write
