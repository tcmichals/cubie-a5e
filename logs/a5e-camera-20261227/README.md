# A5E camera engineering log, 2026-12-27

Cubie A5E, OV5647 (2 lanes) on MIPI0. **No frames with Linux 7.1 or with Nick Sl's A523 series on
7.4. The cause is not known.** Next steps: `TODO.md`, Part I, section 1.

## What works
- Sensor: ID `0x5647` over I2C (bus 1, address 0x36), streaming bit set. The module LED is on only while streaming.
- Lanes PK0-PK5: idle high (LP-11, 150 of 150 samples), toggle while streaming.
- CSI clock (`0x02001c04` = `0x81000000`, 400 MHz), VI power domain and the 1.8 V supply (CLDO1) are on.

## What fails
- 0 CSI interrupts, 0 frames. Receiver 0 status `0x058101f0` stays `0x00010033` whatever the signal does.
- It clears when the receiver is disabled. What a working receiver reads there is not known: no A733 reading was recorded.

## Tried on 7.1, no effect
- Receiver re-enable, top reset and re-init, combo clocks, deskew, forced termination, HS and S2P.
- CSI clock 100, 300 and 400 MHz; camera master clocks; ISP reset, clock and MBUS.
- Port K in 1.8 V mode (`0x02000380` bit 10 cleared).

## Found by reading code
- The camera driver files are identical on the A5E and A7A 7.1 trees. The vendor receiver code is the same for both chips.
- Vendor settings that our code and Nick's leave out: `0x02000384` port bit (self-adaption off) and
  `0x05810004` bits 20:16 = `0xa`. Nick's board works without them.
- Nick's working board (Orange Pi 4A) uses receiver 2 and the same supply. No mistake found in the A5E nodes.
- The T527 lane table differs from the A733 one in our driver. Receiver 0 with 2 lanes is not affected.
- 7.1 had the port voltage modes reversed. Fixed in `c447549916c6`, not booted.

## Not proven
- The flight-stack overlays set CLDO1 to 3.3 V; the receiver supply maximum is 2.16 V. Damage is
  possible but there is no proof. The overlays are back at 1.8 V.

## Other events
- Reboot loop: the PC USB port could not power 6 or more busy cores. On the wall supply 8 cores and
  memory load ran for over 3 minutes.
- A Radxa 5.15 image with our OV5647 driver added reached U-Boot and stopped there. Cause unknown.
  Its boot area was identical to Radxa's.

## Corrections made on the day
- The receiver was first called damaged, without proof.
- Receiver 0 was said to be untested; the camera guide records it working on the A733.
- The A7A comparison came last and should have come first.

## Scripts
The scripts run on the board (BusyBox) and read or change receiver registers while streaming:
`lines.sh` lane levels, `pk2.sh` port K pulls, `all4.sh` all four receivers, `clk.sh` CSI clocks,
`dbg.sh` receiver state.

- Read the receiver and CSI registers only while streaming.
- Do not write `0x80000000` to `0x05800000` (CSI clock mode 0): the board hung there.
- Stop `v4l2-ctl` with TERM; INT is ignored for a background process.
