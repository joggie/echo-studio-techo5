.syntax unified
.code 32
.section .text.start,"ax"
.global start
start:
    ldr r0, =stub_blob_start
    ldr r1, =0x00100000
    ldr r2, =stub_blob_end - stub_blob_start
1:
    ldr r3, [r0], #4
    str r3, [r1], #4
    subs r2, r2, #4
    bne 1b
    ldr r0, =0x00100000
    bx r0
    .ltorg
    .balign 4
stub_blob_start:
    .incbin "payload.bin"
stub_blob_end:
