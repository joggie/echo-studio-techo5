OUTPUT_FORMAT("elf32-littlearm", "elf32-bigarm", "elf32-littlearm")
OUTPUT_ARCH(arm)
ENTRY(_start)
SECTIONS
{
  . = 0x00100000;
  .text : { *(.text.start) *(.text .text.*) *(.text.jump) }
  .rodata : { *(.rodata .rodata.*) }
  .data : { *(.data .data.*) }
  .bss : { _bss_start = .; *(.bss .bss.*) *(COMMON); _bss_end = .; }
  /DISCARD/ : { *(.comment) *(.ARM.exidx) *(.ARM.attributes) }
}
