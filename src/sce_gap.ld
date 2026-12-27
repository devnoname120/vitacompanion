/*
 * vita-elf-create writes about 2 KiB of tables between the code and the data,
 * and the data starts at the next multiple of 64 KiB. When the code ends just
 * before one there is no room for them, and it crashes: go past that multiple.
 */
SECTIONS
{
  .sce_gap (READONLY) :
  {
    BYTE(0)
    . = (ABSOLUTE(.) % 0x10000 > 0xF000) ? . + 0x1000 : .;
    BYTE(0)
  }
}
INSERT AFTER .ARM.exidx;
