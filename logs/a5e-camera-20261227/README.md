# A5E camera tests on Linux 7.1, 2026-12-27

OV5647 on MIPI0, no frames. Results and the next steps: `TODO.md`, Part I, section 1.

The scripts run on the board (BusyBox) and read or change receiver registers while streaming:
`lines.sh` lane levels, `pk2.sh` port K pulls, `all4.sh` all four receivers, `clk.sh` CSI clocks,
`dbg.sh` receiver state.

- Read the receiver and CSI registers only while streaming.
- Do not write `0x80000000` to `0x05800000` (CSI clock mode 0): the board hung there.
- Stop `v4l2-ctl` with TERM; INT is ignored for a background process.
