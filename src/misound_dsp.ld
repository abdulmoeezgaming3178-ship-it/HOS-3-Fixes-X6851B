ENTRY(misound_effect_process)

g_params = 0x64200;
g_eq     = 0x64300;
g_dsp    = 0x64400;

SECTIONS {
  . = 0x5ce00;
  .text : {
    *(.text.entry)
    *(.text .text.*)
  }
  .rodata : ALIGN(16) {
    *(.rodata .rodata.* .cst*)
  }
  /DISCARD/ : {
    *(.comment)
    *(.note*)
    *(.eh_frame*)
    *(.ARM*)
    *(.interp)
    *(.dynamic*)
    *(.dynsym*)
    *(.dynstr*)
    *(.rela*)
    *(.hash*)
    *(.gnu.hash*)
    *(.got*)
    *(.plt*)
  }
}
