#!/bin/sh
# Camera preview image: boot script and U-Boot environment come from cubie_a5e.
set -e
BOARD_DIR="$(dirname "$0")"
A5E_DIR="${BOARD_DIR}/../cubie_a5e"
GENIMAGE_TMP="${BUILD_DIR}/genimage.tmp"

"${HOST_DIR}/bin/mkimage" -A arm64 -T script -C none -d "${A5E_DIR}/boot.cmd" "${BINARIES_DIR}/boot.scr"
"${HOST_DIR}/bin/mkenvimage" -s 0x10000 -o "${BINARIES_DIR}/uboot.env" "${A5E_DIR}/uboot-env.txt"
cp -f "${BOARD_DIR}/config.txt" "${BINARIES_DIR}/config.txt"

# The kernel builds the plain DTB as an input of the -ov5647 one. Listing both in
# BR2_LINUX_KERNEL_INTREE_DTS_NAME makes two parallel jobs write the same file.
cp -f "${BUILD_DIR}/linux-custom/arch/arm64/boot/dts/allwinner/sun55i-a527-cubie-a5e.dtb" "${BINARIES_DIR}/"

"${HOST_DIR}/bin/dtc" -q -@ -I dts -O dtb -o "${BINARIES_DIR}/cubie-a5e-wifi.dtbo" "${BOARD_DIR}/../../../dts-overlay/allwinner/cubie-a5e-wifi.dtso"

rm -rf "${GENIMAGE_TMP}"
genimage --config "${BOARD_DIR}/genimage.cfg" --rootpath "${TARGET_DIR}" --tmppath "${GENIMAGE_TMP}" \
	--inputpath "${BINARIES_DIR}" --outputpath "${BINARIES_DIR}"
