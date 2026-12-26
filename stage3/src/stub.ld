OUTPUT_FORMAT("elf32-littlearm", "elf32-bigarm", "elf32-littlearm")
OUTPUT_ARCH(arm)
ENTRY(start)
SECTIONS
{
  . = 0x00201000;
  .text : { *(.text.start) }
  /DISCARD/ : { *(.comment) *(.ARM.exidx) *(.ARM.attributes) }
}
