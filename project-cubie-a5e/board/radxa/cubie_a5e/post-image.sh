#!/bin/sh
BOARD_DIR="$(dirname $0)"
GENIMAGE_CFG="${BOARD_DIR}/genimage.cfg"
GENIMAGE_TMP="${BUILD_DIR}/genimage.tmp"

# Compile boot.cmd into boot.scr using the host tool path guaranteed by host-uboot-tools
${HOST_DIR}/bin/mkimage -A arm64 -T script -C none -d "$(dirname $0)/boot.cmd" "${BINARIES_DIR}/boot.scr"

# Compile uboot-env.txt into uboot.env binary using host mkenvimage
${HOST_DIR}/bin/mkenvimage -s 0x10000 -o "${BINARIES_DIR}/uboot.env" "$(dirname $0)/uboot-env.txt"

# Copy plain-text runtime configuration templates into BINARIES_DIR for genimage FAT packaging
cp -f "${BOARD_DIR}/config.txt" "${BINARIES_DIR}/config.txt"
cp -f "${BOARD_DIR}/uEnv.txt" "${BINARIES_DIR}/uEnv.txt"

# The camera DTB is made from the base one, so only the camera DTB is in
# BR2_LINUX_KERNEL_INTREE_DTS_NAME: two parallel jobs would write the base DTB.
cp -f "${BUILD_DIR}/linux-custom/arch/arm64/boot/dts/allwinner/sun55i-a527-cubie-a5e.dtb" "${BINARIES_DIR}/" || exit 1

# Stop the build if a device tree puts too much voltage on a PMIC rail (devicetree rule, section 5)
for base in sun55i-a527-cubie-a5e sun55i-a527-cubie-a5e-ov5647 sun55i-a527-cubie-a5e-uio; do
	python3 "${BOARD_DIR}/../../../../tools/check_rails.py" "${BINARIES_DIR}/${base}.dtb" "${BINARIES_DIR}"/cubie-a5e-*.dtbo || exit 1
done

# Run genimage packaging pipeline
rm -rf "${GENIMAGE_TMP}"
genimage --config "${GENIMAGE_CFG}" --rootpath "${TARGET_DIR}" --tmppath "${GENIMAGE_TMP}" --inputpath "${BINARIES_DIR}" --outputpath "${BINARIES_DIR}" || exit 1

exit 0

