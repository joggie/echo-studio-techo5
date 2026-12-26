.syntax unified
.thumb
.text

.macro THUMBFUNC name
    .global \name
    .thumb_func
\name:
.endm

THUMBFUNC __aeabi_memclr8
    mov r2, r1
    movs r1, #0
    b memset

THUMBFUNC __aeabi_memclr4
    mov r2, r1
    movs r1, #0
    b memset

THUMBFUNC __aeabi_memset8
    mov r3, r1
    mov r1, r2
    mov r2, r3
    b memset

THUMBFUNC __aeabi_memset4
    mov r3, r1
    mov r1, r2
    mov r2, r3
    b memset

THUMBFUNC __aeabi_memset
    mov r3, r1
    mov r1, r2
    mov r2, r3
    b memset

THUMBFUNC __aeabi_memcpy8
    b memcpy

THUMBFUNC __aeabi_memcpy4
    b memcpy

THUMBFUNC __aeabi_memcpy
    b memcpy

THUMBFUNC __aeabi_memmove4
    b memmove

THUMBFUNC __aeabi_memmove
    b memmove

THUMBFUNC __aeabi_unwind_cpp_pr0
    bx lr

THUMBFUNC __aeabi_unwind_cpp_pr1
    bx lr
