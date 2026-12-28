/*
 * Preloader payload for the donor-preloader octave untethered (koboreru) route.
 *
 * The overwritten block-device read method pointer calls this after the
 * crafted TEE subimage copy has overwritten low SRAM. It:
 *   1. clears the block-device list head at 0x102188;
 *   2. calls the preloader's block-device init at 0x20ec54 (Thumb entry
 *      0x20ec55) so real eMMC I/O works again;
 *   3. finds GPT partition "expdb" (part_get, 0x213c48) and loads its kaeru LK
 *      image at LK load address 0x41e00000 (part_load, 0x213e44, offset 0);
 *   4. returns -1 (read error), so the crafted tee1 load fails. The preloader
 *      falls back to stock tee2, runs its anti-rollback gate, and jumps to the
 *      kaeru LK loaded from expdb.
 *
 * The forged BSS blob from untethered/build_tee.py keeps the LK current version
 * (u16 at 0x102180) and sets a readable bootarg pointer at 0x102a0c. The
 * payload never writes RPMB.
 */
    .syntax unified
    .thumb

    .section .text.start, "ax", %progbits
    .global _start
    .type _start, %function
    .thumb_func
_start:
    push    {r4-r7, lr}
    mov     r4, sp              /* save caller stack pointer */
    ldr     r5, =0x101000
    sub     r5, r5, #0x40       /* private stack below payload */
    mov     sp, r5
    mov     r6, r0              /* save bdev pointer argument */

    /* clear block-device list head */
    ldr     r0, =0x102188
    movs    r1, #0
    str     r1, [r0]

    /* boot_device_init() */
    ldr     r7, =0x20ec55
    blx     r7

    /* part = part_get("expdb") */
    ldr     r0, =expdb_name
    ldr     r7, =0x213c49
    blx     r7
    cmp     r0, #0
    beq     .Lfail
    mov     r7, r0              /* r7 = part */

    /* part_load(bdev, part, &addr, 0, &size) */
    sub     sp, sp, #8
    add     r0, sp, #0          /* pointer to size slot */
    str     r0, [sp, #0]        /* 5th argument: &size */
    ldr     r1, =0x41e00000
    str     r1, [sp, #4]        /* addr slot: LK load address */
    movs    r3, #0              /* offset */
    mov     r0, r6              /* bdev */
    mov     r1, r7              /* part */
    add     r2, sp, #4          /* &addr */
    ldr     r7, =0x213e45
    blx     r7
    add     sp, sp, #8

.Lfail:
    ldr     r0, =0xffffffff     /* return read error -> tee2 fallback */
    mov     sp, r4
    pop     {r4-r7, pc}

    .align  2
expdb_name:
    .asciz  "expdb"

    .ltorg
    .size _start, . - _start
