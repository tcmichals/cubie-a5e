#!/bin/sh
# Puts the "no over-current shutdown" device tree on the Radxa r7 card. Usage: sudo sh install.sh [undo]
P=/dev/disk/by-id/usb-Generic_STORAGE_DEVICE_000000000819-0:0-part3
OLD=14bae915bcb40a939a870f8fa4b5aaf4a8d2cb6583431103a7b808765b74237f
NEW=179fd8972b624a171ea55eb89948b7b616c582e99f89536e738b23d21ac80bd1
SRC=/home/tcmichals/hdisk/projects/cubie/a5e-radxa-r7-nopcie/no-overcurrent/sun55i-a527-cubie-a5e.dtb
die() { echo "STOPPED: $1. Nothing was changed."; exit 1; }
sum() { sha256sum "$1" | cut -c1-64; }
[ "$(id -u)" = 0 ] || die "run it with sudo"
[ "$(blkid -s UUID -o value $P)" = 7cf9f135-82db-4514-af4e-5817cb922fec ] || die "this is not the Radxa card"
M=$(mktemp -d) && mount $P $M || die "cannot mount the card"
trap 'cd /; umount $M && rmdir $M' EXIT
T=$M/usr/lib/linux-image-5.15.147-20-aw2501/allwinner/sun55i-a527-cubie-a5e.dtb
if [ "$1" = undo ]; then
	[ "$(sum $T.orig)" = $OLD ] || die "no good backup on the card"
	cp $T.orig $T; WANT=$OLD
else
	[ "$(sum $SRC)" = $NEW ] || die "the new file is damaged"
	[ "$(sum $T)" = $OLD ] || die "the file on the card is not the expected one"
	cp -p $T $T.orig && cp $SRC $T; WANT=$NEW
fi
sync; echo 3 > /proc/sys/vm/drop_caches
[ "$(sum $T)" = $WANT ] && echo "DONE: file written and checked, wait for the prompt, then remove the card" || echo "FAILED: the file on the card is wrong"
