.syntax unified
.code 32
.section .text.start,"ax"
.global _start
_start:
    /* stack just below the preloader BSS (0x102180..0x10acb0) so our frames
       never leave junk in preloader globals (BSS clear is skipped in trace) */
    ldr sp, =0x00102180
    ldr r0, =_bss_start
    ldr r1, =_bss_end
    mov r2, #0
1:  cmp r0, r1
    strlo r2, [r0], #4
    blo 1b
    blx main
2:  b 2b
