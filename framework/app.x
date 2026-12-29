ENTRY(capp_entry)
/* R_ARM_SBREL32 is relative to the containing PT_LOAD, so DATA and BSS
   must share a segment even when there are no initialized globals. */
PHDRS { image PT_LOAD FLAGS(5); state PT_LOAD FLAGS(6); }
SECTIONS {
  .text 0x10000000 : { KEEP(*(.text.capp_entry)) *(.text .text.*) } :image
  .rodata : { *(.rodata .rodata.*) } :image
  /* LLD drops empty .data. Anchor the location counter for BSS-only apps. */
  . = 0x20000000;
  .data : { *(.data .data.*) } :state
  .bss (NOLOAD) : { *(.bss .bss.* COMMON) } :state
  /DISCARD/ : { *(.ARM.exidx* .ARM.extab*) }
}
