.syntax unified
.thumb
.section .text.jump,"ax"
.global stage3_jump
.thumb_func
stage3_jump:
    mov r4, r1
    mov r12, r0
    mov r2, #0
    ldr r3, =0x00200d00
1:
    mcr p15, 0, r3, c7, c14, 1
    add r3, r3, #32
    ldr r0, =0x00224a00
    cmp r3, r0
    blo 1b
    dsb sy
    /* also clean payload page so its patched bytes are in RAM */
    ldr r3, =0x00100000
2:
    mcr p15, 0, r3, c7, c14, 1
    add r3, r3, #32
    ldr r0, =0x00101000
    cmp r3, r0
    blo 2b
    dsb sy
    mcr p15, 0, r2, c7, c5, 0
    mcr p15, 0, r2, c7, c5, 6
    dsb sy
    /* disable MMU, alignment check, D-cache, I-cache before preloader entry */
    mrc p15, 0, r0, c1, c0, 0
    bic r0, r0, #0x0001
    bic r0, r0, #0x0002
    bic r0, r0, #0x0004
    bic r0, r0, #0x1000
    mcr p15, 0, r0, c1, c0, 0
    dsb sy
    isb sy
    bx r12
    .ltorg

.macro RESETNOW
    ldr r0, =0x10007008
    ldr r1, =0x1971
    str r1, [r0]
    ldr r0, =0x10007000
    ldr r1, =0x22000014
    str r1, [r0]
    ldr r0, =0x10007014
    ldr r1, =0x1209
    str r1, [r0]
9:  b 9b
.endm

.balign 4
.global preloader_tramp_1401
.thumb_func
preloader_tramp_1401:
    ldr r0, =0x14000108
    movs r1, #3
    str r1, [r0]
    RESETNOW

.balign 4
.global verify_prodkey_stub
.thumb_func
verify_prodkey_stub:
    movs r0, #0
    movs r1, #1
    str r1, [sp, #0x14]
    bx lr
    .ltorg
