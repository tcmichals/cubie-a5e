# A7Z sensor bring-up, 2026-12-23

Kernel 7.1.0 #51 (`33546b40f221`), Cubie A7Z v2. The scripts ran on the board (`python3 -`, `mm.py` in `/tmp`).

| Item | Result |
|---|---|
| Compass | HMC5883L at `0x1e` on TWI7, ID `48 34 33` |
| GPS | valid NMEA, 9600 baud, 5181 bytes, 0 framing errors, but on PJ24 (pin 16): TX and RX crossed |
| IMU | every register reads 00; PL7 (SDO) is driven low only while PB4 (CS) is low |
| FPGA | reads ff on SPI2, wiring not checked |
| SPI controllers | every Linux transfer completes at 1 and 10 MHz |
| E902 SPI timeouts | TXD written before the FIFO reset ends: `spi-fifo-reset-race.txt` (3 of 3 stuck without a wait, 3 of 3 complete with it, 23 kHz) |

After the wires were corrected (GPS TX/RX swapped, IMU CS), E902 with `e902_bringup_spifix.elf`, 18 s:
`imu=47 fpga=aaaaaaaa compass=1e gps=4992 drdy=1 kcycles=200067`, `gps dma=1`, 38 interrupts per SPI port.

The NMEA output is not stored here: it contains the location.
`pins.py`, `imu.py`: GPIO tests. `spi.py`, `gps.py`: Linux drivers. `gpsd.py`: software UART on PJ24. `seq.py`, `race.py`: SPI2 register sequence.
