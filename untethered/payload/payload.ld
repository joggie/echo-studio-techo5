OUTPUT_FORMAT("elf32-littlearm", "elf32-bigarm", "elf32-littlearm")
OUTPUT_ARCH(arm)
ENTRY(_start)

SECTIONS
{
  . = 0x00101000;

  .text : {
    KEEP(*(.text.start))
    *(.text .text.*)
  }
  .rodata : { *(.rodata .rodata.*) }
  .data : { *(.data .data.*) }

  /DISCARD/ : { *(.comment) *(.note*) *(.ARM*) *(.interp) *(.dynsym) *(.dynstr) *(.hash) *(.dynamic) }

  /* The forged low-SRAM BSS starts at 0x102180; the payload must end before it. */
  ASSERT(. <= 0x00102180, "payload overlaps forged BSS at 0x102180")
}
