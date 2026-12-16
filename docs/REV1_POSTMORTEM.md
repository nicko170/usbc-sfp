# rev1 postmortem

rev1 (Cypress FX20 + Lattice ECP5-25F + TI TLK10232) was **not orderable**. It is archived at the git tag `rev1-final` and removed from the tree on purpose, so no Gerber zip or ball map that looks orderable remains one `ls` away.

## What was wrong

1. **Invented BGA ball maps.** Pin assignments were written from memory or plausibility, not taken from a vendor pinout file.
2. **Fictional FX20 registers.** The firmware drove CYUSB4024 registers and a boot flow that were not taken from any datasheet or SDK.
3. **ECP5-25F lacks four SERDES lanes.** The design needed USB 3 (2 lanes) plus 10G (1 lane) plus spare; the chosen device could not provide them.
4. **TLK10232 integration assumed.** The MDIO/Clause-45 model and the lane mapping were never checked against the part's documentation.

Also missing: buck feedback networks, decoupling, and any test that could fail. The tests were self-referential: the verification scripts checked the generators' own output.

## What was kept

`LICENSE`, the SFF-8472 parser in `opensfp-ctl` (reworked), and the enclosure SCAD file (rev1 dimensions, flagged for rework).

## Lesson

Every pin comes from a vendor file. Every test runs against an external reference: a datasheet value, an upstream model, the real Linux driver, KiCad DRC.

Archive tag: `rev1-final`.
