#!/usr/bin/env bash
# Clean Cubie A5E build: Linux 7.1 with the camera (branch a5e-camera-7.1).
#
#   tools/build_a5e_clean.sh --check   check and fetch only, delete nothing
#   tools/build_a5e_clean.sh           delete bld.a5e and build it again
#
# Takes hours. Run it in tmux, or: nohup tools/build_a5e_clean.sh >/dev/null 2>&1 &
# Result: the last lines of ~/projects/cubie/build-a5e.log.
set -euo pipefail
A="$(cd "$(dirname "$0")/.." && pwd)"; W="$(cd "$A/.." && pwd)"; cd "$W"
K=linux-a5e-camera-71; KB=a5e-camera-7.1; B=bld.a5e; LOG="$W/build-a5e.log"
CHECK=0; [ "${1:-}" = --check ] && CHECK=1
exec 9>"$W/.build-a5e.lock"; flock -n 9 || { echo "A build is already running."; exit 1; }
exec > >(tee "$LOG") 2>&1
stage="checks"
trap 'rc=$?; [ $rc = 0 ] || echo "BUILD FAILED during: $stage (exit $rc)"' EXIT
die() { echo "STOP: $*"; exit 1; }
echo "Started $(date)"

for t in git make gcc g++ rsync bc cpio unzip patch perl python3 file wget flock; do
	command -v "$t" >/dev/null || die "missing program: $t"
done
[ -d linux-cubie ] || die "linux-cubie is missing: run cubie-a5e/tools/setup_workspace.sh"
[ -d buildroot/.git ] || die "buildroot is missing: run cubie-a5e/tools/setup_workspace.sh"
[ -d mesa-npu ] || die "mesa-npu is missing: run cubie-a5e/tools/setup_workspace.sh"
[ -z "$(git -C "$A" status --porcelain -uno)" ] || die "cubie-a5e has uncommitted changes"
grep -q 'BR2_PACKAGE_MESA3D_TEFLON' buildroot/package/mesa3d/Config.in || die "Buildroot has no Teflon option. Run:
  git -C $W/buildroot apply $A/project-cubie-a5e/patches/buildroot/mesa3d-teflon-option.patch"
[ "$(df --output=avail -BG . | tail -1 | tr -dc 0-9)" -ge 40 ] || die "less than 40 GB of free disk space"

stage="getting the kernel"
git -C linux-cubie fetch origin "$KB"
TIP="$(git -C linux-cubie rev-parse FETCH_HEAD)"
if [ ! -e "$K/.git" ]; then
	git -C linux-cubie worktree add "../$K" "$KB" 2>/dev/null ||
		git -C linux-cubie worktree add -b "$KB" "../$K" "$TIP"
fi
[ "$(git -C "$K" branch --show-current)" = "$KB" ] || die "$K is not on $KB"
[ -z "$(git -C "$K" status --porcelain)" ] || die "$K has uncommitted changes"
git -C "$K" merge --ff-only "$TIP"
[ -f "$K/drivers/phy/allwinner/phy-sun55i-a523-mipi-dphy.c" ] || die "the camera drivers are not in $K"
echo "cubie-a5e $(git -C "$A" rev-parse --short HEAD), kernel $(git -C "$K" rev-parse --short HEAD), mesa $(git -C mesa-npu rev-parse --short HEAD), buildroot $(git -C buildroot rev-parse --short HEAD)"
if [ $CHECK = 1 ]; then echo "CHECK OK: ready to build. Nothing was deleted."; exit 0; fi

stage="deleting the old build"
if [ -f "$B/images/sdcard.img" ]; then
	S="backup-bld-a5e-$(date +%Y%m%d-%H%M%S)"; mkdir "$S"
	cp -p "$B/images/sdcard.img" "$S/"
	for f in .config local.mk; do [ ! -f "$B/$f" ] || cp -p "$B/$f" "$S/"; done
	echo "Previous image saved in $W/$S"
fi
rm -rf --one-file-system "${W:?}/$B"
mkdir "$B"
cat > "$B/local.mk" <<'M'
LINUX_OVERRIDE_SRCDIR = $(TOPDIR)/../linux-a5e-camera-71
MESA3D_OVERRIDE_SRCDIR = $(TOPDIR)/../mesa-npu
M

stage="configuration"
make -C buildroot O="$W/$B" BR2_EXTERNAL="$A/project-cubie-a5e" cubie_a5e_defconfig
stage="build"
make -C "$B"

stage="checking the result"
R="$(cat "$B/build/linux-custom/include/config/kernel.release")"
[ -d "$B/target/lib/modules/$R" ] || die "no modules for kernel $R"
for m in ov5647 phy-sun55i-a523-mipi-dphy sun6i-csi sun6i-mipi-csi2 sun60i-isp aic8800_fdrv; do
	[ -n "$(find "$B/target/lib/modules/$R" -name "$m.ko*" -print -quit)" ] || die "module $m is missing"
done
for f in v4l2-ctl media-ctl; do [ -x "$B/target/usr/bin/$f" ] || die "$f is missing"; done
L="$("$B/host/bin/mdir" -b -i "$B/images/boot.vfat" ::)"
for f in Image config.txt sun55i-a527-cubie-a5e-ov5647.dtb cubie-a5e-wifi.dtbo; do
	grep -qF "$f" <<<"$L" || die "$f is not on the boot partition"
done
[ -s "$B/images/sdcard.img" ] || die "no sdcard.img"
echo "Finished $(date), kernel $R"
ls -l "$W/$B/images/sdcard.img"
echo "BUILD OK"
