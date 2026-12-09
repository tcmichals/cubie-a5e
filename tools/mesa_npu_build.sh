#!/usr/bin/env bash
# Build libteflon.so (Mesa etnaviv + Teflon) for the board from the Mesa dev tree,
# out of tree, with Buildroot's cross toolchain and the same meson options Buildroot uses.
# The Buildroot output tree is only read (toolchain, sysroot, host meson/ninja).
#
#   tools/mesa_npu_build.sh [a7a|a5e]          # default a7a
#   -> ~/projects/cubie/mesa-npu-build-<board>/src/gallium/targets/teflon/libteflon.so
#
# Dev tree: ~/projects/cubie/mesa-npu (git, branch npu). Tag shipped-a7a-0010 = the Mesa that A7A
# patches 0001-0010 produce (with the reduced hwdb 0001); shipped-a7a-20261208 = the older 0001-0004 state.
# Deploy for a bench run (keeps a backup on the board):
#   ssh root@<board> 'cp /usr/lib/libteflon.so /usr/lib/libteflon.so.orig 2>/dev/null; cat > /usr/lib/libteflon.so' < libteflon.so
# Patches for Buildroot are exported with `git format-patch` from the dev tree.
set -euo pipefail

BOARD="${1:-a7a}"
WS="$(cd "$(dirname "$0")/../.." && pwd)"
SRC="$WS/mesa-npu"
OUT="$WS/mesa-npu-build-$BOARD"
HOST="$WS/bld.$BOARD/host"
CROSS="$HOST/etc/meson/cross-compilation.conf"

[ -d "$SRC/.git" ] || { echo "missing $SRC (Mesa dev tree)"; exit 1; }
[ -f "$CROSS" ] || { echo "missing $CROSS (build bld.$BOARD first)"; exit 1; }
export PATH="$HOST/bin:$PATH"

if [ ! -f "$OUT/build.ninja" ]; then
	meson setup "$OUT" "$SRC" --cross-file "$CROSS" \
		--prefix=/usr --libdir=lib --buildtype=release -Doptimization=3 -Db_ndebug=if-release \
		-Dgallium-drivers=etnaviv -Dteflon=true -Dvulkan-drivers= -Dplatforms= \
		-Dgallium-vc4-neon=disabled -Dgallium-va=disabled \
		-Dopengl=true -Dgles1=disabled -Dgles2=disabled -Dglx=disabled -Degl=disabled -Dgbm=disabled \
		-Dllvm=disabled -Dvalgrind=disabled -Dlibunwind=disabled -Dlmsensors=disabled -Dzstd=disabled \
		-Dbuild-tests=false -Dtools= -Dperfetto=false
fi
ninja -C "$OUT" src/gallium/targets/teflon/libteflon.so
ls -la "$OUT/src/gallium/targets/teflon/libteflon.so"
git -C "$SRC" describe --tags --always --dirty
