# Radxa Cubie A7Z v2 How-To: Linux on UFS + MicroSD Video Streaming & Recording

This guide documents the target deployment architecture for the **Radxa Cubie A7Z v2** (Allwinner A733):

- **OS & Applications on UFS (`ufs0` / `/dev/sda`):** Fast boot, reliable random I/O for Linux 7.1 `PREEMPT_RT`, `libcamera`, and `.tflite` NPU models, isolated from continuous video write wear.
- **Dedicated MicroSD (`mmcblk0`) for Video Recording:** Removable, high-endurance sequential storage for continuous dual-camera (**2× Radxa Camera 13M 214 / IMX214**) Hardware ISP 602 → **3.0 TOPS NPU** + **Cedrus H.264/H.265** video streams.
- **PCIe Gen 3 (1-lane FPC):** Optional high-bandwidth expansion (NVMe / external accelerator).

> [!NOTE]
> **Current Status (2026-12-04):** The unified A733 image (`bld.a7a/images/sdcard.img`) boots from microSD today and auto-selects `sun60i-a733-cubie-a7z.dtb` via U-Boot `${fdtfile}`. Mainline `linux-cubie` does **not** yet include the Allwinner A733 UFS host/PHY glue driver (`0x04520000`) or PCIe combo-PHY driver. Use **Phase 1** for bring-up and **Phases 2–4** once the UFS glue driver lands.

---

## Architecture Overview

```text
  2× Radxa Camera 13M 214 (IMX214, 4-lane MIPI CSI-2: MCSIB/i2c3 + MCSIA/i2c4)
                        │
                        ▼
        Allwinner Hardware ISP 602 (sun60i-isp + libcamera)
                        │  (zero-copy CMA dma-buf)
             ┌──────────┴──────────┐
             ▼                     ▼
   3.0 TOPS NPU (etnaviv      Cedrus VPU Encoder
    + Mesa Teflon PRIME)       (H.264 / H.265)
                                   │
                                   ▼  (segmented .ts / .mkv / fMP4)
                          /mnt/video (microSD)

  OS, kernel, libcamera, .tflite models ──▶ UFS (/dev/sda, read-only or overlayfs)
```

---

## Phase 1: Booting the Unified A733 Image from MicroSD (Bring-Up)

Both **Cubie A7A** and **Cubie A7Z v2** share one Buildroot image (`bld.a7a/images/sdcard.img`). Radxa's unified A733 U-Boot probes the board ID via GPADC/GPIO (`BOARD-ID-SEL-GPIO`) and sets `${fdtfile}` to `allwinner/sun60i-a733-cubie-a7z.dtb`, which `boot.scr` maps to `sun60i-a733-cubie-a7z.dtb`.

```bash
# Flash unified A733 image to microSD (verify /dev/sdX carefully)
sudo dd if=/home/tcmichals/projects/cubie/bld.a7a/images/sdcard.img of=/dev/sdX bs=4M conv=fsync status=progress
sync
```

On first serial boot (`115200 8N1` on `UART0` / `PB9`–`PB10`), verify:
```bash
cat /proc/device-tree/model                    # Radxa Cubie A7Z
lsusb                                          # AIC8800D80 Wi-Fi/BT on USB1
cat /sys/class/thermal/thermal_zone*/temp      # 5 THS zones
ls -l /dev/dri/renderD128                      # VIP9000Nano-DI NPU
cat /sys/class/remoteproc/remoteproc0/state    # E902 coprocessor
```

---

## Phase 2: Loading & Booting Linux on UFS

### Hardware & Kernel Prerequisites
- **UFS Controller:** Allwinner A733 `ufs@4520000` (UFS 2.2 / 3.x; schematic Sheet 09: `VCC12-UFS`, `VCC18-UFS`, `VCC25-UFS`).
- **Kernel Config:** `CONFIG_SCSI_UFSHCD=y`, `CONFIG_SCSI_UFSHCD_PLATFORM=y`, plus the Allwinner A733 UFS platform glue & PHY driver (tracked in [TODO.md Part IV §3](../../TODO.md)).
- Once probed, UFS LUN 0 appears as `/dev/sda` (partitions `/dev/sda1` boot, `/dev/sda2` rootfs).

### Method A: Self-Flash UFS from MicroSD Linux (Recommended)
1. Boot the unified image from microSD and verify UFS is visible:
   ```bash
   lsblk -o NAME,SIZE,MODEL,TRAN
   # Expect /dev/sda (UFS) and /dev/mmcblk0 (microSD)
   ```
2. Copy the unified image (or `boot` + `rootfs` partitions) onto UFS:
   ```bash
   # Write full image (bootloader + boot + rootfs) directly to UFS LUN 0
   dd if=/tmp/sdcard.img of=/dev/sda bs=4M conv=fsync status=progress
   sync
   ```
3. Point the kernel rootfs at UFS by `PARTUUID` (so inserting/removing a microSD card never shifts the root device):
   ```bash
   blkid /dev/sda2
   # In /boot/config.txt on UFS (/dev/sda1), set:
   #   cmdline=root=PARTUUID=<sda2-partuuid> rootwait rw
   ```
4. Power off, remove the OS microSD card (or insert your freshly formatted video microSD card), and boot directly from UFS.

### Method B: USB FEL / U-Boot Mass Storage (UMS)
If the board has no bootable microSD, hold the physical **FEL / U-Boot** button near the Type-C port while powering on to enter Allwinner FEL recovery, or drop into the U-Boot prompt over serial and expose UFS as a USB block device (`ums 0 scsi 0`) to flash from your host PC with `dd`.

### Hardening the UFS Root Filesystem
- Mount UFS rootfs with `noatime` (and optionally read-only + `overlayfs` for `/etc` and `/var`) so sudden power loss during flight/field operation cannot corrupt the OS.
- Enable periodic `fstrim` (weekly or at boot) rather than continuous `discard` mount option.

---

## Phase 3: Formatting & Tuning MicroSD for Video Streaming / Recording

### 1. Card Selection
Use a **High-Endurance** microSDXC rated **U3 / V30** (30 MB/s minimum sustained sequential write — easily handles dual 1080p/4K H.265 streams at 4–20 Mbps each with huge headroom).

### 2. Partition Alignment (Critical for Flash Longevity & Speed)
Align the first partition to a **4 MiB** boundary so filesystem clusters line up with the card's internal flash erase blocks:

```bash
sudo parted -s /dev/mmcblk0 mklabel gpt
sudo parted -s -a optimal /dev/mmcblk0 mkpart video 4MiB 100%
```

### 3. Choosing & Formatting the Filesystem (Quadcopter Sudden-Power-Loss Safe)

On a quadcopter, battery power can be cut mid-flight while both cameras are actively writing. **Avoid `exFAT` / `FAT32`** for in-flight recording—they have no journal or copy-on-write protection and frequently leave dirty FAT tables or unmountable volumes on sudden power loss.

| Filesystem | Verdict for Quadcopter Video | Format Command | Why |
| :--- | :--- | :--- | :--- |
| **`F2FS`** *(Recommended #1)* | **Best for microSD flash + sudden battery pull** | `sudo mkfs.f2fs -l VIDEO -O extra_attr,inode_checksum,sb_checksum /dev/mmcblk0p1` | Log-structured, append-only NAND flash filesystem. Atomic **checkpoint + roll-forward recovery** mounts cleanly in milliseconds after a hard power cut with zero `fsck` hangs and minimal flash write amplification. Requires `CONFIG_F2FS_FS=y` + `f2fs-tools`. |
| **`Btrfs`** *(Alternative #2)* | **Strongest integrity (CoW + checksums)** | `sudo mkfs.btrfs -L VIDEO -m dup -d single /dev/mmcblk0p1` | Copy-on-write atomic tree updates never corrupt prior video segments on power cut; metadata/data checksums catch silent bit flips. Slightly higher RAM/CPU overhead than F2FS. Requires `CONFIG_BTRFS_FS=y`. |
| **`ext4`** *(Fallback)* | **Safe metadata, higher flash wear** | `sudo mkfs.ext4 -L VIDEO -T largefile4 -m 0 -E lazy_itable_init=0,lazy_journal_init=0 /dev/mmcblk0p1` | Journaled (`data=ordered`) keeps the volume mountable after power loss, but journal double-writes increase microSD wear compared to F2FS. |
| **`exFAT`** *(Not recommended for flight)* | **Desktop pull only (no power-loss safety)** | `sudo mkfs.exfat -L VIDEO -c 128K /dev/mmcblk0p1` | No journal/CoW; only use if you accept risk of card corruption on sudden battery disconnect. |

### 4. Mount Options & Kernel Writeback Tuning
Add to `/etc/fstab` (using `LABEL=VIDEO` so it mounts cleanly regardless of device ordering):

```fstab
# Recommended (#1): F2FS with strict POSIX fsync semantics for sudden battery pull
LABEL=VIDEO  /mnt/video  f2fs   defaults,noatime,nodiratime,nofail,fsync_mode=posix  0  2

# Alternative (#2): Btrfs
# LABEL=VIDEO  /mnt/video  btrfs  defaults,noatime,nodiratime,nofail,flushoncommit  0  0

# Fallback: ext4
# LABEL=VIDEO  /mnt/video  ext4   defaults,noatime,nodiratime,nofail,data=ordered,commit=5  0  2
```

Tune Linux page-cache writeback in `/etc/sysctl.d/99-video-sd.conf` so the kernel flushes video data smoothly in small bursts instead of letting 100+ MB pile up and causing a multi-second write stall:

```ini
vm.dirty_background_bytes = 4194304
vm.dirty_bytes = 16777216
vm.dirty_expire_centisecs = 200
vm.dirty_writeback_centisecs = 100
```

---

## Phase 4: Power-Loss-Safe Video Recording Format

Never record a single giant standard `.mp4` file—if power is lost before the `moov` atom is written at the end, the entire file is unplayable. Instead, use **rolling segments** (1–5 minutes each) in a streamable container:

1. **MPEG-TS (`.ts`)** *(Best power-loss resilience)*: Every 188-byte packet is self-synchronizing; losing power mid-frame loses at most a fraction of a second.
2. **Matroska (`.mkv`)** *(Good balance)*: Cleanly carries H.264/H.265 + metadata/timestamps; readable even if truncated.
3. **Fragmented MP4 (`.mp4`)**: Only use MP4 if fragmented per keyframe (`+frag_keyframe+empty_moov+default_base_moof`).

### Example Segmented Recording Pipelines

**GStreamer (`splitmuxsink` with MPEG-TS, 60-second segments, automatic ring-buffer of last 60 files):**
```bash
gst-launch-1.0 \
  v4l2src device=/dev/video0 io-mode=dmabuf ! \
  video/x-raw,format=NV12,width=1920,height=1080,framerate=30/1 ! \
  v4l2h265enc ! h265parse ! \
  splitmuxsink muxer=mpegtsmux location=/mnt/video/cam0_%05d.ts \
               max-size-time=60000000000 max-files=60
```

**FFmpeg (60-second MPEG-TS segments with wall-clock filenames):**
```bash
ffmpeg -f v4l2 -input_format nv12 -video_size 1920x1080 -framerate 30 -i /dev/video0 \
  -c:v h264_v4l2m2m -b:v 4M -g 30 \
  -f segment -segment_time 60 -segment_format mpegts -strftime 1 \
  /mnt/video/cam0_%Y%m%d_%H%M%S.ts
```

> [!TIP]
> Set GOP / keyframe interval (`-g 30` for 1-second keyframes at 30 fps) so segment splits and power-loss recovery always land cleanly on an IDR frame. Keep a lightweight watchdog/cron check to prune the oldest `.ts` segments whenever `/mnt/video` exceeds 85–90% capacity.
